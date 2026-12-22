import socket
import select
import threading
import logging
import time

logger = logging.getLogger("WiSolutionProxy")

DEFAULT_BUFFER_SIZE = 262144  # 256 KB

class ProxyEngine:
    def __init__(self, load_balancer, host="127.0.0.1", port=8989, buffer_size=DEFAULT_BUFFER_SIZE):
        self.load_balancer = load_balancer
        self.host = host
        self.port = port
        self.buffer_size = buffer_size
        self.socket_buf_size = buffer_size
        self.tcp_nodelay = True
        self.is_running = False
        self.server_socket = None
        self.server_thread = None

    def _tune_socket(self, sock):
        """Apply low-latency and large-buffer TCP socket options."""
        if not sock:
            return
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, self.socket_buf_size)
        except OSError:
            pass
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, self.socket_buf_size)
        except OSError:
            pass

    def get_info(self):
        return {
            "host": self.host,
            "port": self.port,
            "is_running": self.is_running,
            "buffer_size": self.buffer_size,
            "buffer_size_kb": self.buffer_size // 1024,
            "socket_buf_size": self.socket_buf_size,
            "tcp_nodelay": self.tcp_nodelay,
        }

    def start(self):
        if self.is_running:
            return
        
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind((self.host, self.port))
        self.server_socket.listen(256)
        self.is_running = True
        
        self.server_thread = threading.Thread(target=self._accept_loop, daemon=True)
        self.server_thread.start()
        logger.info(f"WiSolution Proxy Engine running on {self.host}:{self.port}")

    def stop(self):
        self.is_running = False
        if self.server_socket:
            try:
                self.server_socket.close()
            except Exception:
                pass
            self.server_socket = None
        logger.info("WiSolution Proxy Engine stopped.")

    def _accept_loop(self):
        while self.is_running:
            try:
                client_sock, client_addr = self.server_socket.accept()
                self._tune_socket(client_sock)
                t = threading.Thread(target=self._handle_client, args=(client_sock,), daemon=True)
                t.start()
            except Exception:
                if not self.is_running:
                    break

    def _create_bound_socket(self, target_host, target_port, preferred_iface_id=None):
        """
        Creates a socket bound to the chosen interface.
        If binding/connecting on chosen interface fails (e.g. VPN WFP lock or unreachable route),
        seamlessly tries the other interface, and finally falls back to default routing.
        """
        chosen_id, iface = self.load_balancer.select_interface(target_host=target_host)
        if preferred_iface_id:
            chosen_id = preferred_iface_id
            iface = self.load_balancer.iface_a if chosen_id == "a" else self.load_balancer.iface_b

        candidates = []
        if chosen_id and iface:
            candidates.append((chosen_id, iface))
            # Fallback to other interface
            other_id = "b" if chosen_id == "a" else "a"
            other_iface = self.load_balancer.iface_b if chosen_id == "a" else self.load_balancer.iface_a
            if other_iface:
                candidates.append((other_id, other_iface))

        # Try bound sockets first
        for cid, cand_iface in candidates:
            if not cand_iface or not cand_iface.get("ip"):
                continue

            local_ip = cand_iface["ip"]
            remote_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            remote_sock.settimeout(5.0)

            try:
                self._tune_socket(remote_sock)
                remote_sock.bind((local_ip, 0))
                remote_sock.connect((target_host, target_port))
                self._tune_socket(remote_sock)
                remote_sock.settimeout(None)
                return cid, remote_sock
            except Exception as e:
                logger.debug(f"Bound connect failed on {cid} ({cand_iface.get('name')}, IP: {local_ip}): {e}")
                try:
                    remote_sock.close()
                except Exception:
                    pass

        # If bound connections failed (e.g. Cloudflare WARP or firewall blocking direct non-tunnel bind),
        # gracefully fall back to default unbound socket so user's connection never drops!
        try:
            fallback_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            fallback_sock.settimeout(6.0)
            self._tune_socket(fallback_sock)
            fallback_sock.connect((target_host, target_port))
            self._tune_socket(fallback_sock)
            fallback_sock.settimeout(None)
            assigned_id = chosen_id or "a"
            logger.debug(f"Direct bound connection failed; successfully connected via system default route for {target_host}")
            return assigned_id, fallback_sock
        except Exception as e:
            logger.warning(f"All connection attempts to {target_host}:{target_port} failed: {e}")
            self.load_balancer.record_failure()
            return None, None

    def _handle_client(self, client_sock):
        try:
            client_sock.settimeout(10.0)
            initial_data = client_sock.recv(4096)
            if not initial_data:
                client_sock.close()
                return

            # Check if SOCKS5 handshake (first byte 0x05)
            if initial_data[0] == 5:
                self._handle_socks5(client_sock, initial_data)
            else:
                self._handle_http(client_sock, initial_data)
        except Exception as e:
            try:
                client_sock.close()
            except Exception:
                pass

    def _handle_http(self, client_sock, initial_data):
        try:
            lines = initial_data.decode("latin1", errors="replace").split("\r\n")
            first_line = lines[0]
            parts = first_line.split(" ")
            if len(parts) < 2:
                client_sock.close()
                return

            method = parts[0].upper()
            target = parts[1]

            if method == "CONNECT":
                # HTTPS Tunneling
                if ":" in target:
                    host, port_str = target.split(":", 1)
                    port = int(port_str)
                else:
                    host, port = target, 443

                iface_id, remote_sock = self._create_bound_socket(host, port)
                if not remote_sock:
                    client_sock.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    client_sock.close()
                    return

                client_sock.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                self._pipe_data(client_sock, remote_sock, iface_id)

            else:
                # Regular HTTP Request
                host = None
                port = 80
                
                for line in lines[1:]:
                    if line.lower().startswith("host:"):
                        host_header = line.split(":", 1)[1].strip()
                        if ":" in host_header:
                            host, port_str = host_header.split(":", 1)
                            port = int(port_str)
                        else:
                            host = host_header
                        break

                if not host:
                    if target.startswith("http://"):
                        target_noprefix = target[7:]
                        slash_idx = target_noprefix.find("/")
                        host_part = target_noprefix[:slash_idx] if slash_idx != -1 else target_noprefix
                        if ":" in host_part:
                            host, port_str = host_part.split(":", 1)
                            port = int(port_str)
                        else:
                            host = host_part

                if not host:
                    client_sock.close()
                    return

                iface_id, remote_sock = self._create_bound_socket(host, port)
                if not remote_sock:
                    client_sock.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    client_sock.close()
                    return

                remote_sock.sendall(initial_data)
                self.load_balancer.record_bytes(iface_id, tx_bytes=len(initial_data))
                self._pipe_data(client_sock, remote_sock, iface_id)

        except Exception as e:
            try:
                client_sock.close()
            except Exception:
                pass

    def _handle_socks5(self, client_sock, initial_data):
        try:
            client_sock.sendall(b"\x05\x00")
            
            req = client_sock.recv(4096)
            if len(req) < 4:
                client_sock.close()
                return

            cmd = req[1]
            if cmd != 1:
                client_sock.sendall(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
                client_sock.close()
                return

            atyp = req[3]
            target_host = None
            target_port = 0
            
            if atyp == 1:
                target_host = socket.inet_ntoa(req[4:8])
                target_port = int.from_bytes(req[8:10], "big")
            elif atyp == 3:
                domain_len = req[4]
                target_host = req[5:5 + domain_len].decode("utf-8", errors="replace")
                target_port = int.from_bytes(req[5 + domain_len: 5 + domain_len + 2], "big")
            else:
                client_sock.sendall(b"\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00")
                client_sock.close()
                return

            iface_id, remote_sock = self._create_bound_socket(target_host, target_port)
            if not remote_sock:
                client_sock.sendall(b"\x05\x04\x00\x01\x00\x00\x00\x00\x00\x00")
                client_sock.close()
                return

            client_sock.sendall(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            self._pipe_data(client_sock, remote_sock, iface_id)

        except Exception as e:
            try:
                client_sock.close()
            except Exception:
                pass

    def _pipe_data(self, client_sock, remote_sock, iface_id):
        self.load_balancer.record_connection_start(iface_id)
        sockets = [client_sock, remote_sock]
        try:
            while self.is_running:
                readable, _, exceptional = select.select(sockets, [], sockets, 30.0)
                if exceptional or not readable:
                    break

                for s in readable:
                    other = remote_sock if s is client_sock else client_sock
                    data = s.recv(self.buffer_size)
                    if not data:
                        return
                    other.sendall(data)
                    
                    if s is client_sock:
                        self.load_balancer.record_bytes(iface_id, tx_bytes=len(data))
                    else:
                        self.load_balancer.record_bytes(iface_id, rx_bytes=len(data))

        except Exception:
            pass
        finally:
            self.load_balancer.record_connection_end(iface_id)
            try:
                client_sock.close()
            except Exception:
                pass
            try:
                remote_sock.close()
            except Exception:
                pass
