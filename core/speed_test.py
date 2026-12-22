import time
import socket
import ssl
import threading
import urllib.parse
import logging

logger = logging.getLogger("SpeedTest")

SPEED_TEST_ENDPOINTS = [
    "https://speed.cloudflare.com/__down?bytes=15000000",
    "https://speed.cloudflare.com/__down?bytes=10000000"
]

BROWSER_HEADERS = (
    "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36\r\n"
    "Referer: https://speed.cloudflare.com/\r\n"
    "Accept: */*\r\n"
    "Accept-Encoding: identity\r\n"
    "Connection: close\r\n\r\n"
)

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
            "boost_percentage": 0.0,
            "current_phase": "",
            "current_speed_mbps": 0.0,
            "progress": 0,
            "error": "",
            "note_a": "",
            "note_b": ""
        }

    def get_status(self):
        with self.lock:
            return dict(self.results)

    def start_test(self, custom_url=None):
        if self.is_running:
            return False, "Speed test already running"
        
        self.is_running = True
        url = custom_url or SPEED_TEST_ENDPOINTS[0]
        t = threading.Thread(target=self._run_benchmark, args=(url,), daemon=True)
        t.start()
        return True, "Speed test started"

    def _download_stream(self, url, local_ip=None, max_seconds=5.0):
        """
        Connects via local_ip binding (if specified) and measures throughput with browser headers.
        Returns: (speed_mbps, error_note)
        """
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

            if local_ip:
                try:
                    raw_sock.bind((local_ip, 0))
                except Exception as e:
                    logger.debug(f"Failed to bind speed test socket to {local_ip}: {e}")
                    return 0.0, f"Bind error: {e}"

            raw_sock.connect((host, port))

            if is_ssl:
                context = ssl.create_default_context()
                sock = context.wrap_socket(raw_sock, server_hostname=host)
            else:
                sock = raw_sock

            req = f"GET {path} HTTP/1.1\r\nHost: {host}\r\n{BROWSER_HEADERS}"
            sock.sendall(req.encode())

            # Read HTTP headers
            header_bytes = b""
            sock.settimeout(4.0)
            while b"\r\n\r\n" not in header_bytes:
                chunk = sock.recv(1024)
                if not chunk:
                    break
                header_bytes += chunk

            # Check HTTP status
            first_line = header_bytes.split(b"\r\n")[0].decode("latin1", errors="replace")
            if "200" not in first_line:
                sock.close()
                return 0.0, f"Server returned {first_line}"

            total_bytes = 0
            start_time = time.time()
            sock.settimeout(3.0)

            while time.time() - start_time < max_seconds:
                data = sock.recv(65536)
                if not data:
                    break
                total_bytes += len(data)
                
                # Update live speed periodically
                elapsed = max(0.05, time.time() - start_time)
                instant_mbps = round((total_bytes * 8) / (elapsed * 1_000_000), 2)
                with self.lock:
                    self.results["current_speed_mbps"] = instant_mbps

            elapsed = max(0.1, time.time() - start_time)
            sock.close()
            speed_mbps = round((total_bytes * 8) / (elapsed * 1_000_000), 2)
            return speed_mbps, "OK"

        except PermissionError:
            return 0.0, "Blocked by VPN / Firewall"
        except OSError as e:
            if getattr(e, 'winerror', 0) == 10051:
                return 0.0, "Unreachable / No Gateway"
            if getattr(e, 'winerror', 0) == 10013:
                return 0.0, "Blocked by VPN / Firewall"
            return 0.0, f"OS error: {e}"
        except Exception as e:
            return 0.0, str(e)

    def _run_benchmark(self, url):
        try:
            iface_a = self.load_balancer.iface_a
            iface_b = self.load_balancer.iface_b

            ip_a = iface_a["ip"] if iface_a else None
            ip_b = iface_b["ip"] if iface_b else None
            name_a = iface_a["name"] if iface_a else "Link 1"
            name_b = iface_b["name"] if iface_b else "Link 2"

            with self.lock:
                self.results["status"] = "running_a"
                self.results["current_phase"] = f"Testing Link 1 ({name_a})..."
                self.results["progress"] = 15
                self.results["error"] = ""
                self.results["boost_percentage"] = 0.0
                self.results["speed_a_mbps"] = 0.0
                self.results["speed_b_mbps"] = 0.0
                self.results["speed_combined_mbps"] = 0.0

            # --- Phase 1: Test Interface A ---
            speed_a, note_a = self._download_stream(url, local_ip=ip_a)
            with self.lock:
                self.results["speed_a_mbps"] = speed_a
                self.results["note_a"] = note_a
                self.results["status"] = "running_b"
                self.results["current_phase"] = f"Testing Link 2 ({name_b})..."
                self.results["progress"] = 50

            # --- Phase 2: Test Interface B ---
            speed_b = 0.0
            note_b = "Not configured"
            if ip_b:
                speed_b, note_b = self._download_stream(url, local_ip=ip_b)

            with self.lock:
                self.results["speed_b_mbps"] = speed_b
                self.results["note_b"] = note_b
                self.results["status"] = "running_both"
                self.results["current_phase"] = "Testing Aggregated Bonding (Both simultaneously)..."
                self.results["progress"] = 80

            # --- Phase 3: Test Both Simultaneously ---
            res = [0.0, 0.0]
            
            def worker_a():
                s, _ = self._download_stream(url, local_ip=ip_a, max_seconds=4.0)
                res[0] = s

            def worker_b():
                s, _ = self._download_stream(url, local_ip=ip_b, max_seconds=4.0)
                res[1] = s

            threads = []
            if ip_a and note_a == "OK":
                threads.append(threading.Thread(target=worker_a))
            if ip_b and note_b == "OK":
                threads.append(threading.Thread(target=worker_b))

            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=8.0)

            # Combined throughput calculation
            if len(threads) == 2:
                combined_speed = round(res[0] + res[1], 2)
            else:
                # If only 1 interface was capable of egress, test via aggregated proxy or take max
                combined_speed = max(speed_a, speed_b)

            baseline = max(speed_a, speed_b, 0.1)
            boost = round(((combined_speed - baseline) / baseline) * 100, 1) if combined_speed > baseline else 0.0

            with self.lock:
                self.results["speed_combined_mbps"] = combined_speed
                self.results["boost_percentage"] = boost
                self.results["status"] = "completed"
                self.results["current_phase"] = "Benchmark completed!"
                self.results["progress"] = 100

        except Exception as e:
            logger.error(f"Benchmark error: {e}", exc_info=True)
            with self.lock:
                self.results["status"] = "error"
                self.results["error"] = str(e)
        finally:
            self.is_running = False
