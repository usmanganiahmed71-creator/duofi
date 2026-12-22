"""
configure_browsers.py — System-wide browser & environment proxy configurator for WiSolution.

Configures Windows Internet Settings (Chrome, Edge, Brave, Opera, Vivaldi, IE/WebView2),
Windows user environment variables (HTTP_PROXY, HTTPS_PROXY, ALL_PROXY, NO_PROXY),
and Firefox profiles (non-destructive managed block in user.js) so all browsers and
proxy-aware apps route through WiSolution's local aggregator.

Usage:
    python3 configure_browsers.py enable [--host 127.0.0.1] [--port 8989] [--no-env] [--no-firefox] [--force]
    python3 configure_browsers.py disable
    python3 configure_browsers.py status
    python3 configure_browsers.py          (interactive menu)
"""

import argparse
import ctypes
import json
import os
import socket
import sys
import winreg

INTERNET_SETTINGS_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
ENV_PATH = r"Environment"

INTERNET_OPTION_SETTINGS_CHANGED = 39
INTERNET_OPTION_REFRESH = 37
HWND_BROADCAST = 0xFFFF
WM_SETTINGCHANGE = 0x001A
SMTO_ABORTIFHUNG = 0x0002

REG_PROXY_KEYS = ("ProxyEnable", "ProxyServer", "ProxyOverride")
ENV_PROXY_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8989

DEFAULT_PROXY_OVERRIDE = ";".join(
    ["<-loopback>", "localhost", "127.*", "10.*", "192.168.*"]
    + [f"172.{i}.*" for i in range(16, 32)]
)
DEFAULT_NO_PROXY = "localhost,127.0.0.1,::1,10.0.0.0/8,192.168.0.0/16,172.16.0.0/12"

FIREFOX_MARKER_START = "// --- WiSolution Proxy Start ---"
FIREFOX_MARKER_END = "// --- WiSolution Proxy End ---"


def get_backup_path():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "WiSolution", "browser_proxy_backup.json")


def _notify_wininet():
    try:
        wininet = ctypes.windll.wininet
        wininet.InternetSetOptionW(0, INTERNET_OPTION_SETTINGS_CHANGED, 0, 0)
        wininet.InternetSetOptionW(0, INTERNET_OPTION_REFRESH, 0, 0)
        return True
    except Exception:
        return False


def _broadcast_env_change():
    try:
        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST,
            WM_SETTINGCHANGE,
            0,
            "Environment",
            SMTO_ABORTIFHUNG,
            3000,
            ctypes.byref(result),
        )
        return True
    except Exception:
        return False


def _read_reg_value(root, path, name):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ) as key:
            val, reg_type = winreg.QueryValueEx(key, name)
            return {"exists": True, "value": val, "type": reg_type}
    except FileNotFoundError:
        return {"exists": False, "value": None, "type": None}
    except OSError:
        return {"exists": False, "value": None, "type": None}


def _write_reg_value(root, path, name, value, reg_type):
    with winreg.CreateKeyEx(root, path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, reg_type, value)


def _delete_reg_value(root, path, name):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def is_proxy_listening(host=DEFAULT_HOST, port=DEFAULT_PORT, timeout=0.6):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((host, int(port)))
        return True
    except OSError:
        return False
    finally:
        s.close()


def find_firefox_profiles():
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return []
    profiles_root = os.path.join(appdata, "Mozilla", "Firefox", "Profiles")
    if not os.path.isdir(profiles_root):
        return []
    profiles = []
    for entry in sorted(os.listdir(profiles_root)):
        full = os.path.join(profiles_root, entry)
        if os.path.isdir(full):
            profiles.append(full)
    return profiles


def _firefox_block_present(profile_dir):
    user_js = os.path.join(profile_dir, "user.js")
    if not os.path.isfile(user_js):
        return False
    try:
        with open(user_js, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return FIREFOX_MARKER_START in content and FIREFOX_MARKER_END in content
    except OSError:
        return False


def _strip_firefox_block(content):
    start_idx = content.find(FIREFOX_MARKER_START)
    if start_idx == -1:
        return content
    end_idx = content.find(FIREFOX_MARKER_END, start_idx)
    if end_idx == -1:
        return content
    end_idx += len(FIREFOX_MARKER_END)
    before = content[:start_idx].rstrip("\r\n")
    after = content[end_idx:].lstrip("\r\n")
    if before and after:
        return before + "\n\n" + after + "\n"
    if before:
        return before + "\n"
    if after:
        return after
    return ""


def _apply_firefox_profiles(host, port):
    profiles = find_firefox_profiles()
    block = "\n".join([
        FIREFOX_MARKER_START,
        'user_pref("network.proxy.type", 1);',
        f'user_pref("network.proxy.http", "{host}");',
        f'user_pref("network.proxy.http_port", {int(port)});',
        f'user_pref("network.proxy.ssl", "{host}");',
        f'user_pref("network.proxy.ssl_port", {int(port)});',
        f'user_pref("network.proxy.socks", "{host}");',
        f'user_pref("network.proxy.socks_port", {int(port)});',
        'user_pref("network.proxy.socks_version", 5);',
        'user_pref("network.proxy.socks_remote_dns", true);',
        'user_pref("network.proxy.share_proxy_settings", true);',
        f'user_pref("network.proxy.no_proxies_on", "{DEFAULT_NO_PROXY}");',
        FIREFOX_MARKER_END,
        "",
    ])
    updated = []
    errors = []
    for profile_dir in profiles:
        user_js = os.path.join(profile_dir, "user.js")
        try:
            existing = ""
            if os.path.isfile(user_js):
                with open(user_js, "r", encoding="utf-8", errors="replace") as f:
                    existing = f.read()
            cleaned = _strip_firefox_block(existing).rstrip()
            new_content = (cleaned + "\n\n" + block) if cleaned else block
            with open(user_js, "w", encoding="utf-8") as f:
                f.write(new_content)
            updated.append(os.path.basename(profile_dir))
        except OSError as e:
            errors.append(f"{os.path.basename(profile_dir)}: {e}")
    return {"profiles_found": len(profiles), "updated": updated, "errors": errors}


def _remove_firefox_profiles():
    profiles = find_firefox_profiles()
    updated = []
    errors = []
    for profile_dir in profiles:
        user_js = os.path.join(profile_dir, "user.js")
        if not os.path.isfile(user_js):
            continue
        try:
            with open(user_js, "r", encoding="utf-8", errors="replace") as f:
                existing = f.read()
            if FIREFOX_MARKER_START not in existing:
                continue
            cleaned = _strip_firefox_block(existing)
            if cleaned.strip():
                with open(user_js, "w", encoding="utf-8") as f:
                    f.write(cleaned)
            else:
                os.remove(user_js)
            updated.append(os.path.basename(profile_dir))
        except OSError as e:
            errors.append(f"{os.path.basename(profile_dir)}: {e}")
    return {"profiles_found": len(profiles), "updated": updated, "errors": errors}


def _save_backup_if_missing(backup_path):
    """Save current Windows Registry & Env values once before overwriting."""
    if os.path.isfile(backup_path):
        return False
    os.makedirs(os.path.dirname(backup_path), exist_ok=True)
    backup = {
        "internet_settings": {
            name: _read_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, name)
            for name in REG_PROXY_KEYS
        },
        "env": {
            name: _read_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, name)
            for name in ENV_PROXY_KEYS
        },
    }
    with open(backup_path, "w", encoding="utf-8") as f:
        json.dump(backup, f, indent=2)
    return True


def _load_backup(backup_path):
    if not os.path.isfile(backup_path):
        return None
    try:
        with open(backup_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def get_browser_proxy_status(host=DEFAULT_HOST, port=DEFAULT_PORT):
    target_addr = f"{host}:{int(port)}"
    reg_enable = _read_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyEnable")
    reg_server = _read_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyServer")
    reg_override = _read_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyOverride")

    env_values = {}
    for name in ENV_PROXY_KEYS:
        info = _read_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, name)
        env_values[name] = info["value"] if info["exists"] else None

    profiles = find_firefox_profiles()
    firefox_configured = [os.path.basename(p) for p in profiles if _firefox_block_present(p)]

    system_proxy_enabled = bool(reg_enable["value"]) if reg_enable["exists"] else False
    env_configured = bool(
        env_values.get("HTTP_PROXY") == f"http://{target_addr}"
        and env_values.get("HTTPS_PROXY") == f"http://{target_addr}"
    )

    return {
        "proxy_address": target_addr,
        "proxy_listening": is_proxy_listening(host, port),
        "system_proxy": {
            "enabled": system_proxy_enabled,
            "server": reg_server["value"],
            "override": reg_override["value"],
            "matches_wisolution": system_proxy_enabled and reg_server["value"] == target_addr,
        },
        "env_vars": {
            "configured": env_configured,
            "values": env_values,
        },
        "firefox": {
            "profiles_found": len(profiles),
            "configured_profiles": firefox_configured,
            "configured": len(firefox_configured) > 0,
        },
        "backup_exists": os.path.isfile(get_backup_path()),
        "all_enabled": system_proxy_enabled and reg_server["value"] == target_addr and env_configured,
    }


def enable_all_browsers(host=DEFAULT_HOST, port=DEFAULT_PORT, configure_env=True, configure_firefox=True):
    """
    Backup current settings (once) and enable WiSolution proxy across Windows
    Internet Settings, user environment variables, and Firefox profiles.
    """
    port = int(port)
    proxy_addr = f"{host}:{port}"
    http_url = f"http://{proxy_addr}"
    socks_url = f"socks5h://{proxy_addr}"
    backup_path = get_backup_path()

    created_backup = _save_backup_if_missing(backup_path)
    actions = []

    # 1. Windows Internet Settings (Chrome, Edge, Brave, Opera, Vivaldi, WebView2)
    try:
        _write_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyEnable", 1, winreg.REG_DWORD)
        _write_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyServer", proxy_addr, winreg.REG_SZ)
        _write_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyOverride", DEFAULT_PROXY_OVERRIDE, winreg.REG_SZ)
        notified = _notify_wininet()
        actions.append({
            "step": "Windows System Proxy (Chrome, Edge, Brave, Opera)",
            "success": True,
            "message": f"Set to {proxy_addr}" + ("" if notified else " (WinInet refresh failed)"),
        })
    except OSError as e:
        actions.append({
            "step": "Windows System Proxy (Chrome, Edge, Brave, Opera)",
            "success": False,
            "message": str(e),
        })

    # 2. Persistent User Environment Variables (HTTP_PROXY, HTTPS_PROXY, ALL_PROXY, NO_PROXY)
    if configure_env:
        try:
            _write_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, "HTTP_PROXY", http_url, winreg.REG_SZ)
            _write_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, "HTTPS_PROXY", http_url, winreg.REG_SZ)
            _write_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, "ALL_PROXY", socks_url, winreg.REG_SZ)
            _write_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, "NO_PROXY", DEFAULT_NO_PROXY, winreg.REG_SZ)
            _broadcast_env_change()
            actions.append({
                "step": "User Environment Variables (HTTP_PROXY, HTTPS_PROXY, ALL_PROXY, NO_PROXY)",
                "success": True,
                "message": f"Set to {http_url} / {socks_url}",
            })
        except OSError as e:
            actions.append({
                "step": "User Environment Variables",
                "success": False,
                "message": str(e),
            })

    # 3. Firefox managed user.js block (optional, non-destructive)
    if configure_firefox:
        ff_res = _apply_firefox_profiles(host, port)
        if ff_res["profiles_found"] == 0:
            actions.append({
                "step": "Firefox Profiles",
                "success": True,
                "message": "No Firefox profiles detected (skipped)",
            })
        elif ff_res["errors"]:
            actions.append({
                "step": "Firefox Profiles",
                "success": False,
                "message": "; ".join(ff_res["errors"]),
            })
        else:
            actions.append({
                "step": "Firefox Profiles",
                "success": True,
                "message": f"Updated {len(ff_res['updated'])} profile(s) (restart Firefox to apply)",
            })

    all_ok = all(a["success"] for a in actions)
    return {
        "status": "success" if all_ok else "partial",
        "backup_created": created_backup,
        "backup_path": backup_path,
        "actions": actions,
        "state": get_browser_proxy_status(host, port),
    }


def disable_all_browsers(host=DEFAULT_HOST, port=DEFAULT_PORT):
    """Restore backed-up Windows Internet Settings, user env vars, and Firefox user.js."""
    backup_path = get_backup_path()
    backup = _load_backup(backup_path)
    actions = []

    # 1. Restore Windows Internet Settings
    try:
        if backup and "internet_settings" in backup:
            for name in REG_PROXY_KEYS:
                entry = backup["internet_settings"].get(name)
                if entry and entry.get("exists"):
                    _write_reg_value(
                        winreg.HKEY_CURRENT_USER,
                        INTERNET_SETTINGS_PATH,
                        name,
                        entry["value"],
                        entry["type"] or (winreg.REG_DWORD if name == "ProxyEnable" else winreg.REG_SZ),
                    )
                elif name == "ProxyEnable":
                    _write_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyEnable", 0, winreg.REG_DWORD)
                else:
                    _delete_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, name)
            msg = "Restored original Windows proxy settings"
        else:
            _write_reg_value(winreg.HKEY_CURRENT_USER, INTERNET_SETTINGS_PATH, "ProxyEnable", 0, winreg.REG_DWORD)
            msg = "Disabled Windows proxy (no backup file found)"
        _notify_wininet()
        actions.append({"step": "Windows System Proxy", "success": True, "message": msg})
    except OSError as e:
        actions.append({"step": "Windows System Proxy", "success": False, "message": str(e)})

    # 2. Restore User Environment Variables
    try:
        if backup and "env" in backup:
            for name in ENV_PROXY_KEYS:
                entry = backup["env"].get(name)
                if entry and entry.get("exists"):
                    _write_reg_value(
                        winreg.HKEY_CURRENT_USER,
                        ENV_PATH,
                        name,
                        entry["value"],
                        entry["type"] or winreg.REG_SZ,
                    )
                else:
                    _delete_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, name)
            msg = "Restored original user environment variables"
        else:
            for name in ENV_PROXY_KEYS:
                current = _read_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, name)
                val = str(current["value"] or "")
                if f"{host}:{int(port)}" in val or name == "NO_PROXY":
                    _delete_reg_value(winreg.HKEY_CURRENT_USER, ENV_PATH, name)
            msg = "Removed WiSolution proxy environment variables"
        _broadcast_env_change()
        actions.append({"step": "User Environment Variables", "success": True, "message": msg})
    except OSError as e:
        actions.append({"step": "User Environment Variables", "success": False, "message": str(e)})

    # 3. Remove Firefox managed block
    ff_res = _remove_firefox_profiles()
    if ff_res["errors"]:
        actions.append({"step": "Firefox Profiles", "success": False, "message": "; ".join(ff_res["errors"])})
    elif ff_res["updated"]:
        actions.append({
            "step": "Firefox Profiles",
            "success": True,
            "message": f"Removed WiSolution proxy block from {len(ff_res['updated'])} profile(s)",
        })
    else:
        actions.append({"step": "Firefox Profiles", "success": True, "message": "No Firefox changes to revert"})

    # Delete backup once restored cleanly
    if all(a["success"] for a in actions) and os.path.isfile(backup_path):
        try:
            os.remove(backup_path)
        except OSError:
            pass

    all_ok = all(a["success"] for a in actions)
    return {
        "status": "success" if all_ok else "partial",
        "actions": actions,
        "state": get_browser_proxy_status(host, port),
    }


def _print_status(state):
    print("\n=== WiSolution System Browser Proxy Status ===")
    print(f"Proxy endpoint : {state['proxy_address']} ({'LISTENING' if state['proxy_listening'] else 'NOT RUNNING'})")
    sp = state["system_proxy"]
    print(f"Windows proxy  : {'ENABLED' if sp['enabled'] else 'DISABLED'} (server={sp['server'] or 'unset'})")
    ev = state["env_vars"]
    print(f"User env vars  : {'CONFIGURED' if ev['configured'] else 'NOT SET'}")
    for k, v in ev["values"].items():
        if v is not None:
            print(f"  {k} = {v}")
    ff = state["firefox"]
    print(f"Firefox        : {ff['profiles_found']} profile(s), {len(ff['configured_profiles'])} configured")
    print(f"Backup saved   : {'YES' if state['backup_exists'] else 'NO'}")
    print()


def _print_result(result):
    for a in result["actions"]:
        mark = "OK" if a["success"] else "FAIL"
        print(f"[{mark}] {a['step']}: {a['message']}")
    _print_status(result["state"])


def main():
    parser = argparse.ArgumentParser(
        description="Configure all browsers and system proxy env vars to route through WiSolution."
    )
    parser.add_argument(
        "action",
        nargs="?",
        choices=["enable", "disable", "status"],
        help="Action to perform (omit for interactive prompt).",
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"Proxy host (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Proxy port (default: {DEFAULT_PORT})")
    parser.add_argument("--no-env", action="store_true", help="Do not modify user environment variables")
    parser.add_argument("--no-firefox", action="store_true", help="Do not modify Firefox profile user.js")
    parser.add_argument("--force", action="store_true", help="Enable even if WiSolution proxy is not running yet")
    args = parser.parse_args()

    action = args.action
    if action is None:
        _print_status(get_browser_proxy_status(args.host, args.port))
        print("Choose an option:")
        print("  1) Enable WiSolution proxy for ALL browsers & user env vars")
        print("  2) Restore default settings (disable)")
        print("  3) Exit")
        choice = input("Enter 1, 2, or 3: ").strip()
        if choice == "1":
            action = "enable"
        elif choice == "2":
            action = "disable"
        else:
            return

    if action == "status":
        _print_status(get_browser_proxy_status(args.host, args.port))
        return

    if action == "enable":
        if not args.force and not is_proxy_listening(args.host, args.port):
            print(f"\n[!] Warning: WiSolution proxy does not appear to be running at {args.host}:{args.port}.")
            print("    Enabling system proxy before starting WiSolution will block browser traffic until you start app.py.")
            ans = input("    Continue anyway? (y/N): ").strip().lower()
            if ans != "y":
                print("Aborted. Start WiSolution first (`python3 app.py`), then re-run this script.")
                sys.exit(1)

        res = enable_all_browsers(
            host=args.host,
            port=args.port,
            configure_env=not args.no_env,
            configure_firefox=not args.no_firefox,
        )
        print("\nEnabled WiSolution system browser access:")
        _print_result(res)
        print("Note: Restart already-open terminals or Firefox for environment/user.js changes to take effect.")
        return

    if action == "disable":
        res = disable_all_browsers(host=args.host, port=args.port)
        print("\nRestored default browser & environment settings:")
        _print_result(res)


if __name__ == "__main__":
    main()

