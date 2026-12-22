import os
import time
import subprocess
from flask import Flask, jsonify, request, render_template, send_from_directory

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
        ok, msg = speed_tester.start_test()
        return jsonify({"status": "success" if ok else "error", "message": msg})

    @app.route("/api/speedtest/status")
    def speedtest_status():
        return jsonify(speed_tester.get_status())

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

