import os
import sys
import time
import signal
import argparse
import subprocess
import webbrowser
import threading
import logging

from core.network_detector import NetworkDetector
from core.load_balancer import LoadBalancer
from core.proxy_engine import ProxyEngine
from core.system_proxy import SystemProxyManager
from core.turbo_downloader import TurboDownloader
from core.speed_test import SpeedTester
from core.web_server import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("WiSolution")

def launch_native_window(url):
    """
    Attempts to launch Microsoft Edge in standalone desktop app window mode.
    Falls back to system default web browser.
    """
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe")
    ]
    
    for path in edge_paths:
        if os.path.exists(path):
            try:
                subprocess.Popen([path, f"--app={url}", "--window-size=1200,820"])
                logger.info("Launched WiSolution in native desktop app window via Edge.")
                return
            except Exception as e:
                logger.warning(f"Could not launch Edge app window: {e}")

    chrome_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")
    ]
    for path in chrome_paths:
        if os.path.exists(path):
            try:
                subprocess.Popen([path, f"--app={url}", "--window-size=1200,820"])
                logger.info("Launched WiSolution in native desktop app window via Chrome.")
                return
            except Exception:
                pass

    # Fallback to default browser
    webbrowser.open(url)
    logger.info("Launched WiSolution in default browser.")

def main():
    parser = argparse.ArgumentParser(description="WiSolution: Multi-Interface Bandwidth Aggregator & Router")
    parser.add_argument("--port", type=int, default=5050, help="Web dashboard port (default: 5050)")
    parser.add_argument("--proxy-port", type=int, default=8989, help="Load-balancing proxy port (default: 8989)")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically launch desktop browser window")
    args = parser.parse_args()

    print("=" * 65)
    print("           WiSolution • Dual-Link Aggregator for Windows")
    print("=" * 65)

    # 1. Initialize subsystems
    detector = NetworkDetector()
    load_balancer = LoadBalancer()
    proxy_engine = ProxyEngine(load_balancer, host="127.0.0.1", port=args.proxy_port)
    proxy_manager = SystemProxyManager(proxy_host="127.0.0.1", proxy_port=args.proxy_port)
    turbo_downloader = TurboDownloader(load_balancer)
    speed_tester = SpeedTester(load_balancer)

    # 2. Auto-detect default interfaces
    ifaces = detector.get_interfaces(include_virtual=True)
    online_ifaces = [i for i in ifaces if i.get("is_online")]
    
    iface_a = None
    iface_b = None

    if online_ifaces:
        iface_a = online_ifaces[0]
        if len(online_ifaces) > 1:
            iface_b = online_ifaces[1]

    if not iface_a:
        for iface in ifaces:
            if iface.get("type") in ("Wi-Fi", "Cloudflare WARP (Tunnel)", "Wired Ethernet"):
                iface_a = iface
                break

    if not iface_b:
        for iface in ifaces:
            if iface != iface_a and iface.get("type") in ("Mobile Hotspot / USB Tether", "Wi-Fi", "Wired Ethernet", "Cloudflare WARP (Tunnel)"):
                iface_b = iface
                break

    if not iface_a and ifaces:
        iface_a = ifaces[0]
    if not iface_b and len(ifaces) > 1:
        iface_b = ifaces[1]

    load_balancer.configure(iface_a=iface_a, iface_b=iface_b, mode="adaptive")
    
    logger.info(f"Link 1 (Primary): {iface_a['name'] if iface_a else 'Not connected'}")
    logger.info(f"Link 2 (Secondary): {iface_b['name'] if iface_b else 'Not connected'}")

    # 3. Start Proxy Engine
    proxy_engine.start()

    # 4. Start Flask Web Dashboard
    flask_app = create_app(detector, load_balancer, proxy_engine, proxy_manager, turbo_downloader, speed_tester)
    
    web_url = f"http://127.0.0.1:{args.port}"
    
    def run_web():
        # Run Flask server (Werkzeug)
        import werkzeug.serving
        werkzeug.serving.run_simple("127.0.0.1", args.port, flask_app, threaded=True, use_reloader=False)

    web_thread = threading.Thread(target=run_web, daemon=True)
    web_thread.start()

    logger.info(f"WiSolution Web Dashboard live at: {web_url}")

    # 5. Open native app window
    if not args.no_browser:
        time.sleep(0.8)
        launch_native_window(web_url)

    # 6. Graceful shutdown handler
    def cleanup(signum=None, frame=None):
        print("\nShutting down WiSolution...")
        proxy_manager.restore()
        proxy_engine.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    print("\n[+] WiSolution is actively running.")
    print(f"[+] Proxy Engine:   127.0.0.1:{args.proxy_port}")
    print(f"[+] Web Dashboard:  {web_url}")
    print("[*] Press Ctrl+C in this terminal to exit.\n")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        cleanup()

if __name__ == "__main__":
    main()

