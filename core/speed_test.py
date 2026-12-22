import time
import socket
import ssl
import threading
import urllib.parse
import logging

logger = logging.getLogger("SpeedTest")

SPEED_TEST_ENDPOINTS = [
    "https://speed.cloudflare.com/__down?bytes=25000000",
    "https://speed.cloudflare.com/__down?bytes=15000000",
    "https://speed.cloudflare.com/__down?bytes=10000000"
]

SOCKET_BUFFER_SIZE = 262144  # 256 KB

BROWSER_HEADERS = (
    "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36\r\n"
    "Referer: https://speed.cloudflare.com/\r\n"
    "Accept: */*\r\n"
    "Accept-Encoding: identity\r\n"
    "Connection: close\r\n\r\n"
)

def _tune_socket(sock):
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, SOCKET_BUFFER_SIZE)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SOCKET_BUFFER_SIZE)
    except OSError:
        pass

class SpeedTester:
    def __init__(self, load_balancer):
        self.load_balancer = load_balancer
        self.is_running = False
        self.lock = threading.Lock()
        
        self.results = {
            "status": "idle",  # idle, running_a, running_b, running_both, completed, error
            "speed_a_mbps": 0.0,
            "speed_b_mbps": 0.0,
            "speed_combined_mbps": 0.0,
            "combined_a_mbps": 0.0,
            "combined_b_mbps": 0.0,
            "boost_percentage": 0.0,
            "streams_per_link": 4,
            "combined_streams": 8,
            "current_phase": "",
            "current_speed_mbps": 0.0,
            "mode_note": "",
            "progress": 0,
            "error": "",
            "note_a": "",
            "note_b": ""
        }

    def get_status(self):
        with self.lock:
            return dict(self.results)

    def start_test(self, custom_url=None, streams_per_link=4):
        if self.is_running:
            return False, "Speed test already running"
        
        try:
            streams_per_link = max(1, min(8, int(streams_per_link)))
        except (TypeError, ValueError):
            streams_per_link = 4

        self.is_running = True
        url = custom_url or SPEED_TEST_ENDPOINTS[0]
        t = threading.Thread(target=self._run_benchmark, args=(url, streams_per_link), daemon=True)
        t.start()
        return True, f"Multi-stream speed test started ({streams_per_link} streams/link)"

    def _stream_worker(self, url, local_ip, duration, shared, key, stop_event):
        """
        Opens a single TCP/TLS download stream bound to local_ip and adds received bytes
        into shared[key] until duration elapses or EOF.
        """
        sock = None
        try:
            parsed = urllib.parse.urlparse(url)
            host = parsed.hostname
            is_ssl = (parsed.scheme == "https")
            port = parsed.port or (443 if is_ssl else 80)
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query

            raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            raw_sock.settimeout(5.0)
            _tune_socket(raw_sock)

            if local_ip:
                try:
                    raw_sock.bind((local_ip, 0))
                except Exception as e:
                    logger.debug(f"Failed to bind speed test socket to {local_ip}: {e}")
                    with shared["lock"]:
                        shared["errors"][key].append(f"Bind error: {e}")
                    return

            raw_sock.connect((host, port))

            if is_ssl:
                context = ssl.create_default_context()
                sock = context.wrap_socket(raw_sock, server_hostname=host)
            else:
                sock = raw_sock

            req = f"GET {path} HTTP/1.1\r\nHost: {host}\r\n{BROWSER_HEADERS}"
            sock.sendall(req.encode())

            header_bytes = b""
            sock.settimeout(4.0)
            while b"\r\n\r\n" not in header_bytes:
                chunk = sock.recv(1024)
                if not chunk:
                    break
                header_bytes += chunk

            first_line = header_bytes.split(b"\r\n")[0].decode("latin1", errors="replace")
            if "200" not in first_line:
                with shared["lock"]:
                    shared["errors"][key].append(f"Server returned {first_line}")
                return

            sock.settimeout(2.5)
            local_deadline = time.time() + duration

            while not stop_event.is_set() and time.time() < local_deadline:
                data = sock.recv(SOCKET_BUFFER_SIZE)
                if not data:
                    break
                now = time.time()
                with shared["lock"]:
                    if shared["first_byte"] is None:
                        shared["first_byte"] = now
                    shared["last_byte"] = now
                    shared["bytes"][key] += len(data)
                    shared["ok"][key] = True
                    # Once transfer begins, clamp global deadline relative to first byte
                    if shared["global_deadline"] is None:
                        shared["global_deadline"] = now + duration
                    local_deadline = min(local_deadline, shared["global_deadline"])

        except PermissionError:
            with shared["lock"]:
                shared["errors"][key].append("Blocked by VPN / Firewall")
        except OSError as e:
            err_code = getattr(e, "winerror", 0)
            if err_code == 10051:
                msg = "Unreachable / No Gateway"
            elif err_code == 10013:
                msg = "Blocked by VPN / Firewall"
            else:
                msg = f"OS error: {e}"
            with shared["lock"]:
                shared["errors"][key].append(msg)
        except Exception as e:
            with shared["lock"]:
                shared["errors"][key].append(str(e))
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    def _run_parallel_phase(self, url, links, streams_per_link, duration=5.0, live_field=None):
        """
        Runs parallel streams across one or two links simultaneously.
        links: list of (key, local_ip) tuples, e.g. [('a', '192.168.1.5')] or [('a', ip_a), ('b', ip_b)].
        Returns dict of {key: (speed_mbps, note)} plus 'total_mbps'.
        """
        keys = [k for k, _ in links]
        shared = {
            "lock": threading.Lock(),
            "bytes": {k: 0 for k in keys},
            "ok": {k: False for k in keys},
            "errors": {k: [] for k in keys},
            "first_byte": None,
            "last_byte": None,
            "global_deadline": None,
        }
        stop_event = threading.Event()
        threads = []

        for key, local_ip in links:
            for _ in range(streams_per_link):
                t = threading.Thread(
                    target=self._stream_worker,
                    args=(url, local_ip, duration, shared, key, stop_event),
                    daemon=True
                )
                threads.append(t)
                t.start()

        # Monitor live throughput every 0.25s while workers are active
        max_wait_deadline = time.time() + duration + 5.0
        while any(t.is_alive() for t in threads) and time.time() < max_wait_deadline:
            time.sleep(0.25)
            with shared["lock"]:
                fb = shared["first_byte"]
                lb = shared["last_byte"]
                total_bytes = sum(shared["bytes"].values())
            if fb is not None and lb is not None and lb > fb:
                elapsed = max(0.1, lb - fb)
                live_mbps = round((total_bytes * 8) / (elapsed * 1_000_000), 2)
                with self.lock:
                    self.results["current_speed_mbps"] = live_mbps
                    if live_field:
                        self.results[live_field] = live_mbps

        stop_event.set()
        for t in threads:
            t.join(timeout=2.0)

        with shared["lock"]:
            fb = shared["first_byte"]
            lb = shared["last_byte"]
            elapsed = max(0.1, (lb - fb)) if (fb is not None and lb is not None) else 0.1
            total_bytes = sum(shared["bytes"].values())
            total_mbps = round((total_bytes * 8) / (elapsed * 1_000_000), 2) if total_bytes > 0 else 0.0

            per_link = {}
            for k in keys:
                b = shared["bytes"][k]
                if shared["ok"][k] and b > 0:
                    mbps = round((b * 8) / (elapsed * 1_000_000), 2)
                    per_link[k] = (mbps, f"OK ({streams_per_link} streams)")
                else:
                    errs = shared["errors"][k]
                    note = errs[0] if errs else "No data received"
                    per_link[k] = (0.0, note)

        return per_link, total_mbps

    def _run_benchmark(self, url, streams_per_link=4):
        try:
            iface_a = self.load_balancer.iface_a
            iface_b = self.load_balancer.iface_b

            ip_a = iface_a["ip"] if iface_a else None
            ip_b = iface_b["ip"] if iface_b else None
            name_a = iface_a["name"] if iface_a else "Link 1"
            name_b = iface_b["name"] if iface_b else "Link 2"

            with self.lock:
                self.results["status"] = "running_a"
                self.results["streams_per_link"] = streams_per_link
                self.results["combined_streams"] = streams_per_link
                self.results["current_phase"] = f"Testing Link 1 ({name_a}) with {streams_per_link} parallel streams..."
                self.results["progress"] = 15
                self.results["error"] = ""
                self.results["boost_percentage"] = 0.0
                self.results["speed_a_mbps"] = 0.0
                self.results["speed_b_mbps"] = 0.0
                self.results["speed_combined_mbps"] = 0.0
                self.results["combined_a_mbps"] = 0.0
                self.results["combined_b_mbps"] = 0.0
                self.results["current_speed_mbps"] = 0.0
                self.results["note_a"] = ""
                self.results["note_b"] = ""
                self.results["mode_note"] = ""

            # --- Phase 1: Test Interface A (Multi-stream) ---
            res_a, total_a = self._run_parallel_phase(
                url, [("a", ip_a)], streams_per_link, duration=4.5, live_field="speed_a_mbps"
            )
            speed_a, note_a = res_a["a"]
            ok_a = note_a.startswith("OK")

            with self.lock:
                self.results["speed_a_mbps"] = speed_a
                self.results["note_a"] = note_a
                self.results["current_speed_mbps"] = 0.0
                self.results["status"] = "running_b"
                self.results["current_phase"] = f"Testing Link 2 ({name_b}) with {streams_per_link} parallel streams..."
                self.results["progress"] = 48

            # --- Phase 2: Test Interface B (Multi-stream) ---
            speed_b = 0.0
            note_b = "Not configured"
            ok_b = False
            if ip_b:
                res_b, _ = self._run_parallel_phase(
                    url, [("b", ip_b)], streams_per_link, duration=4.5, live_field="speed_b_mbps"
                )
                speed_b, note_b = res_b["b"]
                ok_b = note_b.startswith("OK")

            active_links = []
            if ip_a and ok_a:
                active_links.append(("a", ip_a))
            if ip_b and ok_b:
                active_links.append(("b", ip_b))

            combined_streams = streams_per_link * max(1, len(active_links))

            with self.lock:
                self.results["speed_b_mbps"] = speed_b
                self.results["note_b"] = note_b
                self.results["current_speed_mbps"] = 0.0
                self.results["combined_streams"] = combined_streams
                self.results["status"] = "running_both"
                if len(active_links) == 2:
                    self.results["current_phase"] = f"Testing Bonded Aggregation ({streams_per_link} + {streams_per_link} parallel streams)..."
                else:
                    self.results["current_phase"] = f"Testing peak throughput ({streams_per_link} parallel streams)..."
                self.results["progress"] = 78

            # --- Phase 3: Test Active Links Simultaneously ---
            combined_a = 0.0
            combined_b = 0.0
            if len(active_links) == 2:
                res_both, combined_speed = self._run_parallel_phase(
                    url, active_links, streams_per_link, duration=5.0, live_field="speed_combined_mbps"
                )
                combined_a = res_both["a"][0]
                combined_b = res_both["b"][0]
                mode_note = f"Dual-link bonded: {streams_per_link} streams on {name_a} ({combined_a} Mbps) + {streams_per_link} streams on {name_b} ({combined_b} Mbps)"
            elif len(active_links) == 1:
                only_key, only_ip = active_links[0]
                only_name = name_a if only_key == "a" else name_b
                combined_speed = speed_a if only_key == "a" else speed_b
                combined_a = combined_speed if only_key == "a" else 0.0
                combined_b = combined_speed if only_key == "b" else 0.0
                mode_note = f"Single online link ({only_name}) tested with {streams_per_link} parallel streams. Connect a second online link to measure bonding boost."
            else:
                combined_speed = 0.0
                mode_note = "No online links were reachable during benchmark."

            baseline = max(speed_a, speed_b, 0.1)
            boost = round(((combined_speed - baseline) / baseline) * 100, 1) if (len(active_links) == 2 and combined_speed > baseline) else 0.0

            with self.lock:
                self.results["speed_combined_mbps"] = combined_speed
                self.results["combined_a_mbps"] = combined_a
                self.results["combined_b_mbps"] = combined_b
                self.results["boost_percentage"] = boost
                self.results["mode_note"] = mode_note
                self.results["status"] = "completed"
                self.results["current_phase"] = "Multi-stream benchmark completed!"
                self.results["progress"] = 100

        except Exception as e:
            logger.error(f"Benchmark error: {e}", exc_info=True)
            with self.lock:
                self.results["status"] = "error"
                self.results["error"] = str(e)
        finally:
            self.is_running = False
