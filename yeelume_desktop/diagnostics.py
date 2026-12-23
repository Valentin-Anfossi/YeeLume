"""Raw JSON-RPC diagnostics with traced exchanges and cancellation."""

from dataclasses import dataclass
import json
import threading
import time
from typing import Any, Callable, ContextManager

from yeelume import call_cancellation


@dataclass(frozen=True)
class DiagnosticDependencies:
    """Services used by the controller, supplied by the desktop backend."""

    model: Any
    pool: Any
    notify: Callable[[tuple], None]
    translate: Callable[..., str]
    stop_scene_for_row: Callable[[int], None]
    invalidate_manual_command: Callable[[str], None]
    begin_manual_command: Callable[[str], int]
    manual_command_current: Callable[[str, int], bool]
    flow_lock: Callable[[str], ContextManager]
    stop_scene_flow_if_needed: Callable[..., None]


class DiagnosticController:
    """Execute one diagnostic at a time and publish events on the UI queue."""

    def __init__(self, dependencies: DiagnosticDependencies):
        self.deps = dependencies
        self._lock = threading.Lock()
        self._busy = False
        self._generation = 0

    def post(self, event):
        item = dict(event)
        item.setdefault("timestamp", time.time())
        self.deps.notify(("diagnostic_log", item))

    def _current(self, generation):
        with self._lock:
            return self._busy and self._generation == generation

    def _emit(self, generation, event):
        # Keep the lock through the queue put so a late event cannot pass done.
        with self._lock:
            if not (self._busy and self._generation == generation):
                return
            item = dict(event)
            item["diagnostic_id"] = generation
            item.setdefault("timestamp", time.time())
            self.deps.notify(("diagnostic_log", item))

    def _finish(self, generation, method, ok, error=None):
        with self._lock:
            if generation != self._generation:
                return
            self._busy = False
            self._generation += 1  # invalidate late traces
            self.deps.notify(("diagnostic_busy", False))
            event = {
                "direction": "done",
                "method": method,
                "ok": bool(ok),
                "diagnostic_id": generation,
            }
            if error:
                event["error"] = error
            event["timestamp"] = time.time()
            self.deps.notify(("diagnostic_log", event))

    def run(self, row, method, params):
        """Execute a raw JSON-RPC request and trace its exchanges.

        Method and params are intentionally unrestricted: the caller confirms
        with the Test button that the real command may modify the lamp.
        """
        method = str(method or "").strip()
        if not method or len(method) > 128 or "\r" in method or "\n" in method:
            self.post({
                "direction": "error",
                "method": method,
                "error": "Méthode JSON-RPC invalide",
            })
            return False
        if not isinstance(params, (list, tuple)):
            self.post({
                "direction": "error",
                "method": method,
                "error": "Les params doivent être un tableau JSON",
            })
            return False
        params = list(params)
        try:
            encoded = json.dumps(params, ensure_ascii=False, allow_nan=False)
            if len(encoded) > 65536:
                raise ValueError("Params trop volumineux")
        except (TypeError, ValueError) as error:
            self.post({
                "direction": "error",
                "method": method,
                "error": f"Params JSON invalides: {error}",
            })
            return False

        rec = self.deps.model.row(row)
        bulb = rec.get("bulb") if rec is not None else None
        if rec is None or bulb is None or not getattr(bulb, "is_connected", False):
            self.post({
                "direction": "error",
                "method": method,
                "host": rec.get("host") if rec else "",
                "error": "Lampe hors ligne ou inconnue",
            })
            return False

        with self._lock:
            if self._busy:
                busy = True
            else:
                busy = False
                self._generation += 1
                generation = self._generation
                self._busy = True
                self.deps.notify(("diagnostic_busy", True))
        if busy:
            self.post({
                "direction": "error",
                "method": method,
                "error": "Un diagnostic est déjà en cours",
            })
            return False

        host = rec["host"]
        try:
            # A diagnostic is a priority manual action: scenes and native flows
            # must not overwrite it.
            self.deps.stop_scene_for_row(row)
            self.deps.invalidate_manual_command(host)
            manual_generation = self.deps.begin_manual_command(host)
            ssdp = getattr(bulb, "ssdp", None)
            ssdp = ssdp if isinstance(ssdp, dict) else {}
            self._emit(generation, {
                "direction": "local",
                "host": host,
                "method": method,
                "params": params,
                "message": self.deps.translate("diagnostic_started"),
                "capabilities": {
                    "model": bulb.props.get("model"),
                    "fw_ver": bulb.props.get("fw_ver"),
                    "support": ssdp.get("support") or bulb.props.get("support"),
                },
            })
            self.deps.pool.submit(
                self._run, bulb, host, manual_generation,
                generation, method, params,
            )
        except Exception as error:
            self._finish(generation, method, False, str(error))
            return False
        return True

    def _run(self, bulb, host, manual_generation, generation, method, params):
        ok = False
        error = None
        trace_state = {"error": False}

        def current():
            return (
                self._current(generation)
                and self.deps.manual_command_current(host, manual_generation)
            )

        def trace(event):
            if event.get("direction") == "error":
                trace_state["error"] = True
            self._emit(generation, event)

        try:
            with self.deps.flow_lock(host):
                self.deps.stop_scene_flow_if_needed(bulb, current=current)
                if current():
                    with call_cancellation(current, self.deps.flow_lock(host)):
                        bulb.call(method, params, trace=trace)
            ok = current()
            if not ok and error is None:
                error = "Commande annulée ou remplacée"
        except Exception as exc:
            error = str(exc)
            if not trace_state["error"]:
                self._emit(generation, {
                    "direction": "error",
                    "host": host,
                    "method": method,
                    "error": error,
                })
        finally:
            self._finish(generation, method, ok, error)
