import os
import time
import socket
import ssl
import threading
import urllib.parse
import logging

logger = logging.getLogger("TurboDownloader")

BROWSER_HEADERS = (
    "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36\r\n"
    "Accept: */*\r\n"
    "Accept-Encoding: identity\r\n"
)

class TurboDownloader:
    def __init__(self, load_balancer):
        self.load_balancer = load_balancer
        self.is_downloading = False
        self.cancel_requested = False
        
        self.current_task = {
            "url": "",
            "filename": "",
            "save_path": "",
            "file_size": 0,
            "downloaded_bytes": 0,
            "status": "idle",  # idle, starting, downloading, completed, failed, cancelled
            "speed_mbps": 0.0,
            "progress_percent": 0.0,
            "chunks": [],
            "error_message": "",
            "bytes_iface_a": 0,
            "bytes_iface_b": 0,
            "start_time": 0,
            "elapsed_time": 0
        }
        self.lock = threading.Lock()

    def get_status(self):
        with self.lock:
            return dict(self.current_task)

    def cancel(self):
        self.cancel_requested = True
        with self.lock:
            if self.current_task["status"] == "downloading":
                self.current_task["status"] = "cancelled"

    def start_download(self, url, save_dir=None, num_chunks=6):
        if self.is_downloading:
            return False, "Another download is already in progress."

        self.cancel_requested = False
        self.is_downloading = True

        thread = threading.Thread(target=self._run_download, args=(url, save_dir, num_chunks), daemon=True)
        thread.start()
        return True, "Download started."

    def _open_connection(self, host, port, is_ssl, local_ip=None):
        raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        raw_sock.settimeout(10.0)
        
        bound = False
        if local_ip:
            try:
                raw_sock.bind((local_ip, 0))
                bound = True
            except Exception as e:
                logger.debug(f"Could not bind chunk socket to {local_ip}: {e}")

        try:
            raw_sock.connect((host, port))
        except Exception as e:
            if bound:
                # Fallback to unbound socket if bound connect failed (e.g. VPN block)
                try:
                    raw_sock.close()
                except Exception:
                    pass
                raw_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                raw_sock.settimeout(10.0)
                raw_sock.connect((host, port))
            else:
                raise e
        
        if is_ssl:
            context = ssl.create_default_context()
            sock = context.wrap_socket(raw_sock, server_hostname=host)
            return sock
        return raw_sock

    def _run_download(self, url, save_dir, num_chunks):
        try:
            parsed = urllib.parse.urlparse(url)
            host = parsed.hostname
            is_ssl = (parsed.scheme == "https")
            port = parsed.port or (443 if is_ssl else 80)
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query

            filename = os.path.basename(parsed.path) or f"download_{int(time.time())}.bin"
            if not save_dir:
                save_dir = os.path.expanduser("~/Downloads")
            os.makedirs(save_dir, exist_ok=True)
            save_path = os.path.join(save_dir, filename)

            with self.lock:
                self.current_task["url"] = url
                self.current_task["filename"] = filename
                self.current_task["save_path"] = save_path
                self.current_task["status"] = "starting"
                self.current_task["downloaded_bytes"] = 0
                self.current_task["bytes_iface_a"] = 0
                self.current_task["bytes_iface_b"] = 0
                self.current_task["progress_percent"] = 0.0
                self.current_task["error_message"] = ""
                self.current_task["chunks"] = []

            # Step 1: Probe server with HEAD request (using browser headers)
            sock = self._open_connection(host, port, is_ssl)
            head_req = (
                f"HEAD {path} HTTP/1.1\r\n"
                f"Host: {host}\r\n"
                f"{BROWSER_HEADERS}"
                f"Connection: close\r\n\r\n"
            )
            sock.sendall(head_req.encode())
            
            resp = b""
            while True:
                part = sock.recv(4096)
                if not part:
                    break
                resp += part
            sock.close()

            headers = resp.decode("latin1", errors="replace").split("\r\n")
            
            content_length = None
            for h in headers[1:]:
                hl = h.lower()
                if hl.startswith("content-length:"):
                    content_length = int(h.split(":", 1)[1].strip())

            # Fallback if HEAD didn't return Content-Length, try GET Range 0-1
            if not content_length or content_length <= 0:
                sock = self._open_connection(host, port, is_ssl)
                probe_req = (
                    f"GET {path} HTTP/1.1\r\n"
                    f"Host: {host}\r\n"
                    f"Range: bytes=0-0\r\n"
                    f"{BROWSER_HEADERS}"
                    f"Connection: close\r\n\r\n"
                )
                sock.sendall(probe_req.encode())
                probe_resp = b""
                while b"\r\n\r\n" not in probe_resp:
                    b = sock.recv(1)
                    if not b:
                        break
                    probe_resp += b
                sock.close()

                for h in probe_resp.decode("latin1", errors="replace").split("\r\n"):
                    hl = h.lower()
                    if hl.startswith("content-range:"):
                        # format: bytes 0-0/123456
                        slash_idx = hl.rfind("/")
                        if slash_idx != -1:
                            try:
                                content_length = int(hl[slash_idx+1:].strip())
                            except Exception:
                                pass

            if not content_length or content_length <= 0:
                with self.lock:
                    self.current_task["status"] = "failed"
                    self.current_task["error_message"] = "Server did not provide file size (Content-Length)."
                self.is_downloading = False
                return

            with self.lock:
                self.current_task["file_size"] = content_length
                self.current_task["status"] = "downloading"
                self.current_task["start_time"] = time.time()

            with open(save_path, "wb") as f:
                f.seek(content_length - 1)
                f.write(b"\0")

            chunk_size = content_length // num_chunks
            chunks_def = []
            for i in range(num_chunks):
                c_start = i * chunk_size
                c_end = (c_start + chunk_size - 1) if (i < num_chunks - 1) else (content_length - 1)
                
                target_iface_id = "a" if (i % 2 == 0) else "b"
                iface_info = self.load_balancer.iface_a if target_iface_id == "a" else self.load_balancer.iface_b
                if not iface_info:
                    target_iface_id = "a" if self.load_balancer.iface_a else "b"
                    iface_info = self.load_balancer.iface_a or self.load_balancer.iface_b

                chunks_def.append({
                    "id": i,
                    "start": c_start,
                    "end": c_end,
                    "total_bytes": c_end - c_start + 1,
                    "downloaded": 0,
                    "iface_id": target_iface_id,
                    "iface_name": iface_info["name"] if iface_info else "Default",
                    "iface_ip": iface_info["ip"] if iface_info else None,
                    "status": "pending"
                })

            with self.lock:
                self.current_task["chunks"] = chunks_def

            threads = []
            for c in chunks_def:
                t = threading.Thread(
                    target=self._download_chunk,
                    args=(host, port, is_ssl, path, save_path, c),
                    daemon=True
                )
                threads.append(t)
                t.start()

            last_bytes = 0
            last_time = time.time()
            
            while any(t.is_alive() for t in threads) and not self.cancel_requested:
                time.sleep(0.5)
                now = time.time()
                dt = now - last_time
                if dt < 0.1:
                    continue

                total_downloaded = sum(c["downloaded"] for c in chunks_def)
                delta_bytes = total_downloaded - last_bytes
                speed_mbps = (delta_bytes * 8) / (dt * 1_000_000)

                with self.lock:
                    self.current_task["downloaded_bytes"] = total_downloaded
                    self.current_task["progress_percent"] = round((total_downloaded / content_length) * 100, 1)
                    self.current_task["speed_mbps"] = round(speed_mbps, 2)
                    self.current_task["elapsed_time"] = round(now - self.current_task["start_time"], 1)
                    
                    self.current_task["bytes_iface_a"] = sum(c["downloaded"] for c in chunks_def if c["iface_id"] == "a")
                    self.current_task["bytes_iface_b"] = sum(c["downloaded"] for c in chunks_def if c["iface_id"] == "b")

                last_bytes = total_downloaded
                last_time = now

            for t in threads:
                t.join(timeout=2.0)

            all_complete = all(c["status"] == "completed" for c in chunks_def)
            with self.lock:
                if self.cancel_requested:
                    self.current_task["status"] = "cancelled"
                elif all_complete:
                    self.current_task["status"] = "completed"
                    self.current_task["progress_percent"] = 100.0
                    self.current_task["downloaded_bytes"] = content_length
                else:
                    self.current_task["status"] = "failed"
                    self.current_task["error_message"] = "One or more chunk workers failed to complete."

        except Exception as e:
            with self.lock:
                self.current_task["status"] = "failed"
                self.current_task["error_message"] = str(e)
            logger.error(f"Download error: {e}", exc_info=True)
        finally:
            self.is_downloading = False

    def _download_chunk(self, host, port, is_ssl, path, save_path, chunk_info):
        try:
            chunk_info["status"] = "downloading"
            sock = self._open_connection(host, port, is_ssl, local_ip=chunk_info["iface_ip"])
            
            c_start = chunk_info["start"]
            c_end = chunk_info["end"]
            
            req = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}\r\n"
                f"Range: bytes={c_start}-{c_end}\r\n"
                f"{BROWSER_HEADERS}"
                f"Connection: close\r\n\r\n"
            )
            sock.sendall(req.encode())

            header_bytes = b""
            while b"\r\n\r\n" not in header_bytes:
                b = sock.recv(1)
                if not b:
                    break
                header_bytes += b

            with open(save_path, "r+b") as f:
                f.seek(c_start)
                remaining = chunk_info["total_bytes"]
                
                while remaining > 0 and not self.cancel_requested:
                    read_len = min(65536, remaining)
                    data = sock.recv(read_len)
                    if not data:
                        break
                    f.write(data)
                    chunk_info["downloaded"] += len(data)
                    remaining -= len(data)

            sock.close()
            
            if chunk_info["downloaded"] >= chunk_info["total_bytes"]:
                chunk_info["status"] = "completed"
            else:
                chunk_info["status"] = "incomplete"

        except Exception as e:
            chunk_info["status"] = "failed"
            logger.error(f"Chunk {chunk_info['id']} error: {e}")
