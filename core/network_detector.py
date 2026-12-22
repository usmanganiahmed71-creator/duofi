import time
import socket
import subprocess
import threading
import json
import logging
import psutil

logger = logging.getLogger("NetworkDetector")

class NetworkDetector:
    def __init__(self):
        self.lock = threading.Lock()
        self.last_io_counters = {}
        self.last_check_time = time.time()
        self.interface_rates = {}
        self.cached_gateways = {}
        self.cached_adapters_meta = {}
        self.last_meta_refresh = 0

    def get_warp_status(self):
        """Check if Cloudflare WARP is running on Windows."""
        try:
            p = subprocess.run(["warp-cli", "status"], capture_output=True, text=True, timeout=1.5)
            if p.returncode == 0:
                txt = p.stdout.strip()
                is_connected = "Connected" in txt
                return {
                    "installed": True,
                    "connected": is_connected,
                    "detail": txt
                }
        except Exception:
            pass
        return {"installed": False, "connected": False, "detail": "Not installed or not running"}

    def refresh_adapters_meta(self):
        """Query PowerShell Get-NetAdapter for hardware descriptions, status, and media types."""
        now = time.time()
        if now - self.last_meta_refresh < 3.0 and self.cached_adapters_meta:
            return self.cached_adapters_meta

        cmd = "Get-NetAdapter | Select-Object Name, InterfaceDescription, Status, MediaConnectionState, PhysicalMediaType, MacAddress, ifIndex | ConvertTo-Json"
        meta = {}
        try:
            proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=4)
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and "Name" in item:
                        meta[item["Name"]] = item
        except Exception as e:
            logger.debug(f"Failed to query Get-NetAdapter: {e}")

        self.cached_adapters_meta = meta
        self.last_meta_refresh = now
        return meta

    def get_default_gateways(self):
        """Retrieve default gateways per interface via PowerShell Get-NetRoute."""
        gateways = {}
        try:
            cmd = "Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Select-Object InterfaceAlias, NextHop | ConvertTo-Json"
            proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=3)
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and "InterfaceAlias" in item:
                        gateways[item["InterfaceAlias"]] = item.get("NextHop")
        except Exception:
            pass
        return gateways

    def classify_adapter(self, name, description=""):
        full = f"{name} {description}".lower()

        if "warp" in full or "cloudflare" in full:
            return "Cloudflare WARP (Tunnel)"
        if "virtualbox" in full or "vbox" in full or "vmware" in full or "hyper-v" in full or "vethernet" in full or "host-only" in full or "tap-" in full:
            return "Virtual / Host-Only"
        if "rndis" in full or "remote ndis" in full or "tether" in full or "cellular" in full or "apple mobile" in full or "samsung mobile" in full or "usb ethernet" in full:
            return "Mobile Hotspot / USB Tether"
        if "wi-fi" in full or "wlan" in full or "wireless" in full or "802.11" in full:
            return "Wi-Fi"
        if "ethernet" in full or "pcie gbe" in full or "gigabit" in full or "realtek" in full or "intel" in full:
            return "Wired Ethernet"
        return "Network Adapter"

    def test_reachability(self, ip):
        """Fast non-blocking test if this interface can actually connect to the internet."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.7)
        try:
            s.bind((ip, 0))
            s.connect(("1.1.1.1", 53))
            s.close()
            return True, "Online"
        except PermissionError:
            s.close()
            return False, "Blocked by VPN/Firewall"
        except OSError as e:
            s.close()
            if getattr(e, 'winerror', 0) == 10051:
                return False, "No Gateway / Unreachable"
            return False, f"Offline ({e})"
        except Exception as e:
            s.close()
            return False, f"Offline ({e})"

    def get_interfaces(self, include_virtual=False):
        """
        Get all network interfaces with hardware descriptions, connection status, IP, gateway, and live I/O.
        """
        meta = self.refresh_adapters_meta()
        gateways = self.get_default_gateways()
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        io_counters = psutil.net_io_counters(pernic=True)

        current_time = time.time()
        dt = max(0.1, current_time - self.last_check_time)

        interfaces = []
        with self.lock:
            for name, addr_list in addrs.items():
                if name.startswith("Loopback"):
                    continue

                adapter_meta = meta.get(name, {})
                hw_desc = adapter_meta.get("InterfaceDescription", "")
                adapter_type = self.classify_adapter(name, hw_desc)

                # Filter out pure host-only virtual adapters (VirtualBox/VMware) unless explicitly requested
                if not include_virtual and adapter_type == "Virtual / Host-Only":
                    continue

                stat = stats.get(name)
                is_psutil_up = stat.isup if stat else False
                status_str = adapter_meta.get("Status", "Up" if is_psutil_up else "Disconnected")
                is_connected = (status_str.lower() == "up")
                speed_mbps = stat.speed if stat else 0

                ipv4_info = None
                mac_addr = adapter_meta.get("MacAddress")
                for addr in addr_list:
                    if addr.family == socket.AF_INET and not addr.address.startswith("127."):
                        ipv4_info = {
                            "ip": addr.address,
                            "netmask": addr.netmask,
                            "broadcast": addr.broadcast
                        }
                    elif not mac_addr and (addr.family == psutil.AF_LINK or getattr(addr.family, 'name', '') == 'AF_LINK' or addr.family == -1):
                        mac_addr = addr.address

                # Skip completely unconfigured interfaces without IPv4
                if not ipv4_info:
                    continue

                ip_str = ipv4_info["ip"]
                is_apipa = ip_str.startswith("169.254.")

                # If APIPA link-local and disconnected, skip unless include_virtual
                if is_apipa and not include_virtual:
                    continue

                gateway = gateways.get(name) or self.cached_gateways.get(name) or "Unknown"
                if gateway != "Unknown":
                    self.cached_gateways[name] = gateway

                # Reachability test
                is_online = False
                reachability_status = "Disconnected"
                if not is_apipa and is_connected:
                    is_online, reachability_status = self.test_reachability(ip_str)
                elif is_apipa:
                    reachability_status = "Cable Unplugged (No DHCP)"

                # Traffic rates (bytes/sec)
                rx_bps = 0.0
                tx_bps = 0.0
                if name in io_counters and name in self.last_io_counters:
                    prev = self.last_io_counters[name]
                    curr = io_counters[name]
                    rx_bps = max(0.0, (curr.bytes_recv - prev.bytes_recv) / dt)
                    tx_bps = max(0.0, (curr.bytes_sent - prev.bytes_sent) / dt)

                self.interface_rates[name] = {"rx_bps": rx_bps, "tx_bps": tx_bps}

                tot_recv = io_counters[name].bytes_recv if name in io_counters else 0
                tot_sent = io_counters[name].bytes_sent if name in io_counters else 0

                interfaces.append({
                    "name": name,
                    "description": hw_desc or name,
                    "type": adapter_type,
                    "ip": ip_str,
                    "netmask": ipv4_info["netmask"],
                    "mac": mac_addr or "N/A",
                    "is_up": is_connected,
                    "is_online": is_online,
                    "reachability_status": reachability_status,
                    "speed_mbps": speed_mbps,
                    "gateway": gateway,
                    "rx_bps": rx_bps,
                    "tx_bps": tx_bps,
                    "total_recv_bytes": tot_recv,
                    "total_sent_bytes": tot_sent
                })

            self.last_io_counters = io_counters
            self.last_check_time = current_time

        return interfaces
