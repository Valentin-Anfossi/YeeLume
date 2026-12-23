"""Soft-AP provisioning workflows for the desktop application."""

import threading
import time
from typing import Callable

import miio
import provision


class ProvisioningController:
    """Run provisioning workers and publish events on the desktop UI queue."""

    def __init__(
        self,
        notify: Callable[[tuple], None],
        translate: Callable[..., str],
        discover: Callable[[], None],
    ):
        self._notify = notify
        self._translate = translate
        self._discover = discover
        self._setup_ip = None
        self._prev_conn = None

    def _run_async(self, fn):
        def work():
            self._notify(("prov_busy", True))
            try:
                fn()
            except Exception as error:
                self._notify(("prov_log", f"✗ {error}"))
                self._notify(("prov_done", False, str(error)))
            finally:
                self._notify(("prov_busy", False))

        threading.Thread(target=work, daemon=True).start()

    def scan_aps(self):
        def work():
            try:
                aps = provision.scan_aps(log=lambda message: None)
                self._notify(("aps", aps))
            except Exception as error:
                self._notify(("prov_log", f"✗ {error}"))

        self._run_async(work)

    def join_ap(self, ssid):
        def work():
            try:
                self._prev_conn = provision.current_connection()
                self._notify((
                    "prov_log", self._translate("prov_joining", ssid=ssid)
                ))
                provision.join_ap(ssid)
                time.sleep(1.5)
                self._setup_ip = miio.guess_setup_ip()
                self._notify((
                    "prov_log",
                    self._translate("prov_joined", ip=self._setup_ip),
                ))
                self._notify(("prov_join_done", True, self._setup_ip))
                self._notify(("prov_ap_joined", self._setup_ip))
            except Exception as error:
                self._notify(("prov_log", f"✗ {error}"))
                self._notify(("prov_join_done", False, str(error)))

        self._run_async(work)

    def run_onboard(self, ssid, psk):
        def work():
            ok = True
            try:
                ip = self._setup_ip or miio.guess_setup_ip()
                self._notify((
                    "prov_log", self._translate("prov_running", ip=ip)
                ))
                provision.onboard(
                    ip,
                    ssid,
                    psk,
                    lan_control=True,
                    log=lambda message: self._notify(("prov_log", message)),
                )
            except Exception as error:
                ok = False
                self._notify(("prov_log", f"✗ {error}"))
            finally:
                # Always leave the lamp AP and restore the previous WiFi.
                previous = self._prev_conn
                if previous:
                    try:
                        provision.reconnect(previous)
                        self._notify((
                            "prov_log",
                            self._translate("prov_reconnected", name=previous),
                        ))
                    except Exception as error:
                        self._notify(("prov_log", f"✗ reconnect: {error}"))
            self._notify((
                "prov_done",
                ok,
                self._translate("prov_success" if ok else "prov_done_fail"),
            ))
            self._discover()  # rescan after success or failure

        self._run_async(work)

    def lanctl(self, ip, device_id, on):
        try:
            token = provision.load_token(device_id)
            return provision.lan_control(ip, token, on, log=lambda message: None)
        except Exception as error:
            self._notify(("status", f"lanctl: {error}"))
            return False
