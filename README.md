# WiSolution • Multi-Interface Bandwidth Aggregator & Router

**WiSolution** is a high-performance Windows desktop application designed to bond your laptop's **Wi-Fi** and **Mobile Hotspot** together, aggregating outbound and inbound bandwidth across both connections simultaneously to supercharge your internet speed, reduce latency, and provide automatic link failover.

---

## ⚡ The Challenge & How WiSolution Solves It

### Why Laptops Normally Can't Do This:
1. **Single Wi-Fi Radio**: Standard laptops only have one built-in Wi-Fi adapter, which cannot connect to two different SSIDs at the same time.
2. **Windows Routing Priority**: Even if you plug in your phone via USB Tethering or connect a second Wi-Fi dongle, Windows assigns a route metric prioritizing only one adapter. The adapter with the lower metric handles 100% of the traffic, while the secondary connection sits completely idle!

### The WiSolution Architecture:
WiSolution solves both hurdles:
- **Zero-Cost Dual Connection**: Connect your laptop to Wi-Fi, then plug your phone into your laptop via USB and turn on **USB Tethering** (or use a secondary USB Wi-Fi dongle).
- **Multi-Interface Dispatch Engine**: WiSolution runs a local high-performance proxy on `127.0.0.1:8989`. It dynamically binds outbound TCP sockets to the exact IP addresses of both the Wi-Fi and Hotspot interfaces.
- **Dynamic Load Balancing**: Distributes concurrent web streams, media chunks, cloud syncs, and multi-connection downloads across both pipes using **Smart Adaptive**, **Round-Robin**, or **Weighted Ratio** routing.
- **Domain Session Affinity**: Prevents session dropouts on banking or login sites by automatically keeping requests to the same secure host on a consistent IP for the session duration.
- **1-Click System Rerouting**: Toggles Windows system proxy with one switch so all browsers (Chrome, Edge, Firefox, Brave) and Windows apps route through the bonded pipeline immediately.
- **Turbo Parallel Downloader**: Splits individual large file downloads into multiple chunks, downloading even chunks over Wi-Fi and odd chunks over Mobile Hotspot simultaneously to achieve **true double download speed on a single file**!

---

## 🚀 Quick Start Guide

### 1. Requirements
- Windows 10 or Windows 11
- Python 3.10+
- Dependencies: `pip install -r requirements.txt` (Flask, psutil, requests)

### 2. Connect Your Two Networks
1. Connect to your regular **Wi-Fi** (Home/Office router).
2. Connect your phone's **Hotspot** to your laptop using any of these 3 methods:
   - **Method A (Recommended & Free): USB Tethering**
     - Plug phone into laptop with your USB cable.
     - On **Android**: Go to *Settings ➔ Network & Internet ➔ Hotspot & Tethering ➔ Turn ON USB Tethering*.
     - On **iPhone**: Go to *Settings ➔ Personal Hotspot ➔ Turn ON (select USB Only)*.
   - **Method B: USB Wi-Fi Dongle**
     - Plug a $5 USB Wi-Fi adapter into your laptop.
     - Connect built-in Wi-Fi to Home Wi-Fi, and connect the USB Wi-Fi adapter to your Phone Hotspot.
   - **Method C: Ethernet + Wi-Fi**
     - Plug Ethernet cable into your router, and connect laptop Wi-Fi to your phone hotspot.

### 3. Launch WiSolution
Double-click `run.bat` or run in terminal:
```bash
python3 app.py
```
WiSolution will auto-detect your active network adapters and launch a native desktop app dashboard!

---

## 🖥️ App Features

| Feature | Description |
| :--- | :--- |
| **Live Telemetry & Gauges** | Real-time RX/TX bandwidth meters, gateway IP, link speed, and active stream counters per interface. |
| **Throughput Wave Chart** | Smooth HTML5 Canvas chart displaying Link 1, Link 2, and Combined throughput in real time. |
| **Smart Adaptive Balancing** | Automatically shifts new connections to whichever connection is currently faster and less loaded. |
| **Round-Robin (50/50)** | Alternates connections equally between both links. |
| **Custom Weight Ratio** | Set an allocation slider (e.g. 70% Wi-Fi / 30% Mobile Hotspot) to protect mobile data plans. |
| **Turbo Downloader** | Multi-part parallel chunk downloader that downloads chunks across both interfaces at the same time. |
| **Speed Benchmark** | Live 3-phase test comparing Wi-Fi alone vs. Hotspot alone vs. Bonded aggregation. |
| **Windows Routing Optimizer** | 1-click button to tune Windows `WeakHostSend` & `WeakHostReceive` settings for optimal multi-homing. |

---

## ⚙️ Manual Proxy Usage (Optional)
If you prefer configuring individual apps (e.g. Chrome, Firefox, Telegram, Torrent clients, or command line tools) rather than the whole system:
- **HTTP/HTTPS Proxy**: `127.0.0.1:8989`
- **SOCKS5 Proxy**: `127.0.0.1:8989`

Example with `curl`:
```bash
curl -x http://127.0.0.1:8989 https://api.ipify.org
```

---

## 📁 Project Structure

```
wisolution/
├── app.py                      # Main entrypoint & desktop app launcher
├── run.bat                     # Windows 1-click launcher
├── requirements.txt            # Python dependencies
├── core/
│   ├── network_detector.py     # Network adapter scanning & real-time I/O tracking
│   ├── load_balancer.py        # Adaptive, round-robin & weighted load balancing
│   ├── proxy_engine.py         # Dual SOCKS5 & HTTP CONNECT multi-interface proxy
│   ├── system_proxy.py         # Windows Registry & WinInet 1-click system rerouting
│   ├── turbo_downloader.py     # Multi-interface parallel chunk download accelerator
│   ├── speed_test.py           # Live benchmark comparing single vs combined speeds
│   └── web_server.py           # Flask REST API & telemetry endpoints
└── web/
    ├── static/
    │   ├── css/style.css       # Glassmorphism dark cyberpunk design
    │   └── js/app.js           # Real-time chart rendering & telemetry polling
    └── templates/
        └── index.html          # Interactive desktop dashboard
```

