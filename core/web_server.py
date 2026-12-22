import os
import time
import subprocess
from flask import Flask, jsonify, request, render_template, send_from_directory
import configure_browsers

def create_app(detector, load_balancer, proxy_engine, proxy_manager, turbo_downloader, speed_tester):
    # Set templates and static folder relative to wisolution root
    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    template_dir = os.path.join(base_dir, "web", "templates")
    static_dir = os.path.join(base_dir, "web", "static")

    app = Flask(__name__, template_folder=template_dir, static_folder=static_dir)

    @app.route("/")
    def index():
        return render_template("index.html")

    @app.route("/api/interfaces")
    def get_interfaces():
        ifaces = detector.get_interfaces(include_virtual=True)
        warp = detector.get_warp_status()
        return jsonify({
            "interfaces": ifaces,
            "configured_a": load_balancer.iface_a,
            "configured_b": load_balancer.iface_b,
            "warp_status": warp
        })

    @app.route("/api/config", methods=["POST"])
    def update_config():
        data = request.json or {}
        name_a = data.get("iface_a")
        name_b = data.get("iface_b")
        mode = data.get("mode", "adaptive")
        weight_a = int(data.get("weight_a", 50))
        weight_b = int(data.get("weight_b", 50))
        domain_affinity = bool(data.get("domain_affinity", True))

        all_ifaces = {iface["name"]: iface for iface in detector.get_interfaces(include_virtual=True)}
        
        target_a = all_ifaces.get(name_a) if name_a else None
        target_b = all_ifaces.get(name_b) if name_b else None

        load_balancer.configure(
            iface_a=target_a,
            iface_b=target_b,
            mode=mode,
            weight_a=weight_a,
            weight_b=weight_b,
            domain_affinity=domain_affinity
        )

        return jsonify({
            "status": "success",
            "message": "Configuration updated successfully",
            "config": load_balancer.get_stats()
        })

    @app.route("/api/telemetry")
    def get_telemetry():
        ifaces = {i["name"]: i for i in detector.get_interfaces(include_virtual=True)}
        lb_stats = load_balancer.get_stats()

        iface_a_name = lb_stats["iface_a"]["name"] if lb_stats["iface_a"] else None
        iface_b_name = lb_stats["iface_b"]["name"] if lb_stats["iface_b"] else None

        live_a = ifaces.get(iface_a_name, {})
        live_b = ifaces.get(iface_b_name, {})

        rx_a = live_a.get("rx_bps", 0.0)
        tx_a = live_a.get("tx_bps", 0.0)
        rx_b = live_b.get("rx_bps", 0.0)
        tx_b = live_b.get("tx_bps", 0.0)

        total_rx = rx_a + rx_b
        total_tx = tx_a + tx_b

        return jsonify({
            "timestamp": time.time(),
            "proxy_running": proxy_engine.is_running,
            "proxy_tuning": proxy_engine.get_info() if hasattr(proxy_engine, "get_info") else {},
            "system_proxy_enabled": proxy_manager.is_enabled(),
            "proxy_port": proxy_engine.port,
            "load_balancer": lb_stats,
            "interface_a": {
                "configured": bool(lb_stats["iface_a"]),
                "name": iface_a_name or "Not Selected",
                "description": live_a.get("description", iface_a_name or "Not Selected"),
                "type": live_a.get("type", "Network Adapter"),
                "status": live_a.get("reachability_status", "Offline"),
                "is_online": live_a.get("is_online", False),
                "ip": live_a.get("ip", "N/A"),
                "gateway": live_a.get("gateway", "N/A"),
                "rx_bps": rx_a,
                "tx_bps": tx_a,
                "rx_mbps": round((rx_a * 8) / 1_000_000, 2),
                "tx_mbps": round((tx_a * 8) / 1_000_000, 2),
                "active_conns": lb_stats["active_connections"]["a"],
                "total_conns": lb_stats["total_connections"]["a"],
                "transferred_rx": lb_stats["bytes_transferred"]["a"]["rx"],
                "transferred_tx": lb_stats["bytes_transferred"]["a"]["tx"]
            },
            "interface_b": {
                "configured": bool(lb_stats["iface_b"]),
                "name": iface_b_name or "Not Selected",
                "description": live_b.get("description", iface_b_name or "Not Selected"),
                "type": live_b.get("type", "Network Adapter"),
                "status": live_b.get("reachability_status", "Offline"),
                "is_online": live_b.get("is_online", False),
                "ip": live_b.get("ip", "N/A"),
                "gateway": live_b.get("gateway", "N/A"),
                "rx_bps": rx_b,
                "tx_bps": tx_b,
                "rx_mbps": round((rx_b * 8) / 1_000_000, 2),
                "tx_mbps": round((tx_b * 8) / 1_000_000, 2),
                "active_conns": lb_stats["active_connections"]["b"],
                "total_conns": lb_stats["total_connections"]["b"],
                "transferred_rx": lb_stats["bytes_transferred"]["b"]["rx"],
                "transferred_tx": lb_stats["bytes_transferred"]["b"]["tx"]
            },
            "combined": {
                "rx_bps": total_rx,
                "tx_bps": total_tx,
                "rx_mbps": round((total_rx * 8) / 1_000_000, 2),
                "tx_mbps": round((total_tx * 8) / 1_000_000, 2),
                "total_active_conns": lb_stats["active_connections"]["a"] + lb_stats["active_connections"]["b"]
            }
        })

    @app.route("/api/proxy/toggle", methods=["POST"])
    def toggle_proxy():
        enable = request.json.get("enable", False)
        if enable:
            success = proxy_manager.enable()
        else:
            success = proxy_manager.disable()
        return jsonify({"status": "success" if success else "error", "enabled": proxy_manager.is_enabled()})

    @app.route("/api/turbo/start", methods=["POST"])
    def start_turbo():
        data = request.json or {}
        url = data.get("url")
        if not url:
            return jsonify({"status": "error", "message": "URL is required"}), 400
        save_dir = data.get("save_dir")
        chunks = int(data.get("chunks", 6))
        ok, msg = turbo_downloader.start_download(url, save_dir=save_dir, num_chunks=chunks)
        return jsonify({"status": "success" if ok else "error", "message": msg})

    @app.route("/api/turbo/status")
    def turbo_status():
        return jsonify(turbo_downloader.get_status())

    @app.route("/api/turbo/cancel", methods=["POST"])
    def cancel_turbo():
        turbo_downloader.cancel()
        return jsonify({"status": "success", "message": "Cancel requested"})

    @app.route("/api/speedtest/start", methods=["POST"])
    def start_speedtest():
        data = request.json or {}
        streams_per_link = data.get("streams_per_link", 4)
        ok, msg = speed_tester.start_test(streams_per_link=streams_per_link)
        return jsonify({"status": "success" if ok else "error", "message": msg})

    @app.route("/api/speedtest/status")
    def speedtest_status():
        return jsonify(speed_tester.get_status())

    def _get_tcp_autotuning_level():
        try:
            proc = subprocess.run(
                ["netsh", "int", "tcp", "show", "global"],
                capture_output=True, text=True, timeout=4
            )
            if proc.returncode == 0:
                for line in proc.stdout.splitlines():
                    if "receive window auto-tuning level" in line.lower():
                        parts = line.split(":", 1)
                        if len(parts) == 2:
                            return parts[1].strip()
        except Exception:
            pass
        return "unknown"

    @app.route("/api/speed_boost/status")
    def speed_boost_status():
        autotuning = _get_tcp_autotuning_level()
        proxy_info = proxy_engine.get_info() if hasattr(proxy_engine, "get_info") else {}
        return jsonify({
            "tcp_autotuning": autotuning,
            "tcp_autotuning_optimal": autotuning.lower() == "normal",
            "proxy_tuning": proxy_info,
            "browser_flags": {
                "chrome": "chrome://flags/#enable-parallel-downloading",
                "edge": "edge://flags/#enable-parallel-downloading"
            }
        })

    @app.route("/api/speed_boost", methods=["POST"])
    def apply_speed_boost():
        """
        Applies Windows TCP receive-window auto-tuning (normal) and WeakHost multi-homing
        if running with sufficient privileges, returning exact per-step outcomes.
        """
        actions = []

        # 1. Windows TCP Auto-Tuning
        current_autotuning = _get_tcp_autotuning_level()
        if current_autotuning.lower() == "normal":
            actions.append({
                "name": "Windows TCP Auto-Tuning (normal)",
                "success": True,
                "requires_admin": False,
                "message": "Already set to normal"
            })
        else:
            try:
                proc = subprocess.run(
                    ["netsh", "int", "tcp", "set", "global", "autotuninglevel=normal"],
                    capture_output=True, text=True, timeout=5
                )
                out_txt = (proc.stdout or proc.stderr or "").strip()
                requires_admin = "elevation" in out_txt.lower() or "administrator" in out_txt.lower() or "access is denied" in out_txt.lower()
                actions.append({
                    "name": "Windows TCP Auto-Tuning (normal)",
                    "success": proc.returncode == 0,
                    "requires_admin": requires_admin,
                    "message": "Enabled" if proc.returncode == 0 else (out_txt or "Failed")
                })
            except Exception as e:
                actions.append({
                    "name": "Windows TCP Auto-Tuning (normal)",
                    "success": False,
                    "requires_admin": False,
                    "message": str(e)
                })

        # 2. WeakHost multi-homing on configured interfaces
        lb_stats = load_balancer.get_stats()
        names = []
        if lb_stats["iface_a"]:
            names.append(lb_stats["iface_a"]["name"])
        if lb_stats["iface_b"]:
            names.append(lb_stats["iface_b"]["name"])

        for name in names:
            cmd = f'Set-NetIPInterface -InterfaceAlias "{name}" -WeakHostSend Enabled -WeakHostReceive Enabled'
            try:
                proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=5)
                err_txt = (proc.stderr or proc.stdout or "").strip()
                requires_admin = "access is denied" in err_txt.lower() or "permissiondenied" in err_txt.lower() or "elevation" in err_txt.lower()
                actions.append({
                    "name": f"WeakHost routing ({name})",
                    "success": proc.returncode == 0,
                    "requires_admin": requires_admin,
                    "message": "Enabled" if proc.returncode == 0 else (err_txt or "Failed")
                })
            except Exception as e:
                actions.append({
                    "name": f"WeakHost routing ({name})",
                    "success": False,
                    "requires_admin": False,
                    "message": str(e)
                })

        autotuning = _get_tcp_autotuning_level()
        all_ok = all(a["success"] for a in actions) if actions else False
        any_admin = any(a["requires_admin"] for a in actions)

        return jsonify({
            "status": "success" if all_ok else "partial",
            "requires_admin": any_admin,
            "tcp_autotuning": autotuning,
            "tcp_autotuning_optimal": autotuning.lower() == "normal",
            "proxy_tuning": proxy_engine.get_info() if hasattr(proxy_engine, "get_info") else {},
            "actions": actions
        })

    @app.route("/api/browsers/status")
    def browsers_status():
        state = configure_browsers.get_browser_proxy_status(
            host=proxy_engine.host,
            port=proxy_engine.port
        )
        return jsonify(state)

    @app.route("/api/browsers/configure", methods=["POST"])
    def browsers_configure():
        data = request.json or {}
        action = data.get("action", "enable")
        configure_env = bool(data.get("configure_env", True))
        configure_firefox = bool(data.get("configure_firefox", True))

        if action == "disable":
            result = configure_browsers.disable_all_browsers(
                host=proxy_engine.host,
                port=proxy_engine.port
            )
            return jsonify(result)
        elif action == "enable":
            result = configure_browsers.enable_all_browsers(
                host=proxy_engine.host,
                port=proxy_engine.port,
                configure_env=configure_env,
                configure_firefox=configure_firefox
            )
            return jsonify(result)
        else:
            return jsonify({"status": "error", "message": "Invalid action. Use 'enable' or 'disable'."}), 400

    @app.route("/api/optimize_routes", methods=["POST"])
    def optimize_routes():
        """
        Executes PowerShell to enable WeakHostSend/WeakHostReceive for multi-homing.
        """
        lb_stats = load_balancer.get_stats()
        names = []
        if lb_stats["iface_a"]:
            names.append(lb_stats["iface_a"]["name"])
        if lb_stats["iface_b"]:
            names.append(lb_stats["iface_b"]["name"])

        results = []
        for name in names:
            cmd = f'Set-NetIPInterface -InterfaceAlias "{name}" -WeakHostSend Enabled -WeakHostReceive Enabled'
            try:
                proc = subprocess.run(["powershell", "-Command", cmd], capture_output=True, text=True, timeout=5)
                results.append({"interface": name, "success": proc.returncode == 0, "error": proc.stderr})
            except Exception as e:
                results.append({"interface": name, "success": False, "error": str(e)})

        return jsonify({"status": "completed", "results": results})

    return app

