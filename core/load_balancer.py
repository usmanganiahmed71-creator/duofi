import time
import threading
import hashlib

class LoadBalancer:
    def __init__(self):
        self.lock = threading.Lock()
        
        # Selected interfaces: {'name': ..., 'ip': ..., 'gateway': ...}
        self.iface_a = None
        self.iface_b = None
        
        # Modes: 'adaptive', 'round_robin', 'weighted', 'primary_only', 'secondary_only'
        self.mode = "adaptive"
        
        # Weights for weighted mode (ratio out of 100)
        self.weight_a = 50
        self.weight_b = 50
        
        # Round robin counter
        self._rr_counter = 0
        
        # Domain affinity: host -> (interface_id, timestamp)
        self.domain_affinity_enabled = True
        self.affinity_ttl = 300.0  # seconds
        self._affinity_table = {}
        
        # Connection counters & stats
        self.active_conns = {"a": 0, "b": 0}
        self.total_conns = {"a": 0, "b": 0, "failed": 0}
        self.bytes_transferred = {"a": {"rx": 0, "tx": 0}, "b": {"rx": 0, "tx": 0}}

    def configure(self, iface_a, iface_b, mode="adaptive", weight_a=50, weight_b=50, domain_affinity=True):
        with self.lock:
            self.iface_a = iface_a
            self.iface_b = iface_b
            self.mode = mode
            self.weight_a = int(weight_a)
            self.weight_b = int(weight_b)
            self.domain_affinity_enabled = domain_affinity
            # Clear affinity table on config change
            self._affinity_table.clear()

    def select_interface(self, target_host=None):
        """
        Selects which interface ('a' or 'b') to use for an outbound connection.
        Returns: ('a' or 'b', iface_dict)
        """
        with self.lock:
            # If only one interface configured, return that
            if self.iface_a and not self.iface_b:
                return "a", self.iface_a
            if self.iface_b and not self.iface_a:
                return "b", self.iface_b
            if not self.iface_a and not self.iface_b:
                return None, None

            # Mode overrides
            if self.mode == "primary_only":
                return "a", self.iface_a
            if self.mode == "secondary_only":
                return "b", self.iface_b

            # Domain affinity check
            now = time.time()
            if self.domain_affinity_enabled and target_host:
                clean_host = target_host.split(":")[0].lower()
                if clean_host in self._affinity_table:
                    chosen_id, exp_time = self._affinity_table[clean_host]
                    if now < exp_time:
                        chosen_iface = self.iface_a if chosen_id == "a" else self.iface_b
                        return chosen_id, chosen_iface
                    else:
                        del self._affinity_table[clean_host]

            # Choose interface based on strategy
            chosen_id = "a"
            if self.mode == "round_robin":
                self._rr_counter += 1
                chosen_id = "a" if (self._rr_counter % 2 == 1) else "b"

            elif self.mode == "weighted":
                self._rr_counter = (self._rr_counter + 1) % 100
                total_w = max(1, self.weight_a + self.weight_b)
                threshold = (self.weight_a / total_w) * 100
                chosen_id = "a" if self._rr_counter < threshold else "b"

            elif self.mode == "adaptive":
                # Route to interface with fewer active connections
                active_a = self.active_conns["a"]
                active_b = self.active_conns["b"]
                
                # Weight biased connection balancing
                if active_a * (self.weight_b / 50.0) <= active_b * (self.weight_a / 50.0):
                    chosen_id = "a"
                else:
                    chosen_id = "b"

            # Record affinity if target_host is provided
            if self.domain_affinity_enabled and target_host:
                clean_host = target_host.split(":")[0].lower()
                self._affinity_table[clean_host] = (chosen_id, now + self.affinity_ttl)

            chosen_iface = self.iface_a if chosen_id == "a" else self.iface_b
            return chosen_id, chosen_iface

    def record_connection_start(self, iface_id):
        with self.lock:
            if iface_id in self.active_conns:
                self.active_conns[iface_id] += 1
                self.total_conns[iface_id] += 1

    def record_connection_end(self, iface_id):
        with self.lock:
            if iface_id in self.active_conns and self.active_conns[iface_id] > 0:
                self.active_conns[iface_id] -= 1

    def record_bytes(self, iface_id, rx_bytes=0, tx_bytes=0):
        with self.lock:
            if iface_id in self.bytes_transferred:
                self.bytes_transferred[iface_id]["rx"] += rx_bytes
                self.bytes_transferred[iface_id]["tx"] += tx_bytes

    def record_failure(self):
        with self.lock:
            self.total_conns["failed"] += 1

    def get_stats(self):
        with self.lock:
            return {
                "active_connections": dict(self.active_conns),
                "total_connections": dict(self.total_conns),
                "bytes_transferred": {
                    "a": dict(self.bytes_transferred["a"]),
                    "b": dict(self.bytes_transferred["b"])
                },
                "mode": self.mode,
                "weights": {"a": self.weight_a, "b": self.weight_b},
                "domain_affinity": self.domain_affinity_enabled,
                "cached_domains": len(self._affinity_table),
                "iface_a": self.iface_a,
                "iface_b": self.iface_b
            }

