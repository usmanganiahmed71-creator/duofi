import winreg
import ctypes
import atexit
import logging

logger = logging.getLogger("SystemProxy")

INTERNET_OPTION_SETTINGS_CHANGED = 39
INTERNET_OPTION_REFRESH = 37

class SystemProxyManager:
    REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"

    def __init__(self, proxy_host="127.0.0.1", proxy_port=8989):
        self.proxy_addr = f"{proxy_host}:{proxy_port}"
        self.bypass_list = "<-loopback>;localhost;127.*;10.*;192.168.*"
        self._is_enabled = False
        self._previous_state = None
        
        # Register atexit to ensure cleanup
        atexit.register(self.restore)

    def _notify_windows(self):
        try:
            wininet = ctypes.windll.wininet
            wininet.InternetSetOptionW(0, INTERNET_OPTION_SETTINGS_CHANGED, 0, 0)
            wininet.InternetSetOptionW(0, INTERNET_OPTION_REFRESH, 0, 0)
        except Exception as e:
            logger.error(f"Failed to notify Windows of proxy change: {e}")

    def is_enabled(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH, 0, winreg.KEY_READ) as key:
                val, _ = winreg.QueryValueEx(key, "ProxyEnable")
                return bool(val)
        except Exception:
            return False

    def enable(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH, 0, winreg.KEY_ALL_ACCESS) as key:
                # Save previous state if not already saved
                if self._previous_state is None:
                    try:
                        prev_enable, _ = winreg.QueryValueEx(key, "ProxyEnable")
                        prev_server, _ = winreg.QueryValueEx(key, "ProxyServer")
                        self._previous_state = (prev_enable, prev_server)
                    except Exception:
                        self._previous_state = (0, "")

                winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(key, "ProxyServer", 0, winreg.REG_SZ, self.proxy_addr)
                winreg.SetValueEx(key, "ProxyOverride", 0, winreg.REG_SZ, self.bypass_list)

            self._notify_windows()
            self._is_enabled = True
            logger.info(f"System proxy enabled -> {self.proxy_addr}")
            return True
        except Exception as e:
            logger.error(f"Failed to enable system proxy: {e}")
            return False

    def disable(self):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.REG_PATH, 0, winreg.KEY_ALL_ACCESS) as key:
                winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 0)

            self._notify_windows()
            self._is_enabled = False
            logger.info("System proxy disabled.")
            return True
        except Exception as e:
            logger.error(f"Failed to disable system proxy: {e}")
            return False

    def restore(self):
        if self._is_enabled:
            logger.info("Restoring system proxy state on shutdown...")
            self.disable()

