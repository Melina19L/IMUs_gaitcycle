"""Haptic cueing with bHaptics TactSleeves (Windows only).

``HapticSleeveController`` drives the left and right TactSleeves through the
bHaptics Python SDK (``pip install bhaptics-python``; the bHaptics Player app
must be running on the PC). The SDK is asyncio-based, so the cueing loop runs
in its own thread with its own event loop and talks to the GUI only through Qt
signals.

Two programs:

- ``asynchronous`` -- alternating LEFT -> RIGHT -> LEFT ... one cue every
  ``1 / frequency_hz`` seconds (same timing as ``test_async_vibration.py``).
- ``synchronous``  -- both sleeves together, one cue every ``1 / frequency_hz``
  seconds.

Every cue is logged with ``pylsl.local_clock()``, the same clock as the IMU LSL
timestamps saved in ``<base>.pkl`` (``rom_data[...]["timestamps"]``), plus the
Unix time (same clock as ``experiment_start_unix``). ``save()`` writes them to
a pickle (``<base>_haptic.pkl`` when called at the end of a test).
"""
import asyncio
import pickle
import sys
import threading
import time
from datetime import datetime

import numpy as np
import pylsl
from qt_core import QObject, Signal

# bHaptics app credentials (bHaptics Developer Portal -> Settings).
# Copied from test_async_vibration.py -- replace if you use another app.
BHAPTICS_APP_ID = "6b016c4d1d8644a2bd99b9dd"
BHAPTICS_API_KEY = "6b016c4d1d8644a2bd99b9dd"

# Sleeve configuration (independent of the user)
# Position 1 = TactSleeve (Left), 2 = TactSleeve (Right) in the bHaptics SDK.
LEFT_SLEEVE_POSITION = 1
RIGHT_SLEEVE_POSITION = 2
# Device index as set in bHaptics Player. -1 (Player default) = any sleeve at that
# position. Only set 1 / 2 here if you also set those indices in bHaptics Player,
# otherwise the commands are accepted but no sleeve vibrates.
LEFT_DEVICE_INDEX = -1
RIGHT_DEVICE_INDEX = -1
MOTORS_PER_SLEEVE = 3

MODES = ("asynchronous", "synchronous")
DEFAULT_FREQUENCY_HZ = 1.3
DEFAULT_DURATION_MS = 100

_SIDES = {
    "LEFT": (LEFT_SLEEVE_POSITION, LEFT_DEVICE_INDEX),
    "RIGHT": (RIGHT_SLEEVE_POSITION, RIGHT_DEVICE_INDEX),
}
_EVENT_FIELDS = (
    "session", "cue_number", "side", "mode", "intensity", "duration_ms",
    "lsl_time", "lsl_time_return", "scheduled_lsl_time", "lateness_ms",
    "unix_time", "request_id",
)


def _windows_timer_resolution(enable: bool) -> None:
    """Ask Windows for 1 ms timer resolution (default ~15.6 ms makes cues late)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        winmm = ctypes.windll.winmm
        (winmm.timeBeginPeriod if enable else winmm.timeEndPeriod)(1)
    except Exception:
        pass


class HapticSleeveController(QObject):
    """Runs the TactSleeve cueing loop in a background thread and logs every cue."""

    status = Signal(str)             # human-readable messages for the log box
    running_changed = Signal(bool)   # True once connected and cueing, False when stopped
    cue_count_changed = Signal(int)  # number of cues delivered in the current run

    def __init__(self):
        super().__init__()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._events = {k: [] for k in _EVENT_FIELDS}
        self._sessions: list[dict] = []

    # ------------------------------------------------------------------
    # Public API (call from the GUI thread)
    # ------------------------------------------------------------------
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, mode: str, intensity: int,
              frequency_hz: float = DEFAULT_FREQUENCY_HZ,
              duration_ms: int = DEFAULT_DURATION_MS) -> None:
        if self.is_running():
            raise RuntimeError("Haptic stimulation is already running")
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if not 0 <= intensity <= 100:
            raise ValueError("Amplitude must be between 0 and 100")
        if frequency_hz <= 0:
            raise ValueError("Frequency must be greater than 0 Hz")
        if duration_ms <= 0:
            raise ValueError("Duration must be greater than 0 ms")

        params = {"mode": mode, "intensity": int(intensity),
                  "frequency_hz": float(frequency_hz), "duration_ms": int(duration_ms)}
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._thread_main, args=(params,),
                                        name="HapticSleeves", daemon=True)
        self._thread.start()

    def stop(self, wait: bool = False, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if wait and self._thread is not None:
            self._thread.join(timeout)

    def has_events(self) -> bool:
        with self._lock:
            return bool(self._sessions)

    def clear(self) -> None:
        with self._lock:
            self._events = {k: [] for k in _EVENT_FIELDS}
            self._sessions = []

    def save(self, path: str) -> bool:
        """Pickle all sessions/cues recorded since the last ``clear()``."""
        with self._lock:
            events = {k: np.array(v) for k, v in self._events.items()}
            sessions = [dict(s) for s in self._sessions]
        data = {
            "clock": ("lsl_time / scheduled_lsl_time / lsl_time_return = pylsl.local_clock(), "
                      "same clock as the IMU LSL timestamps in <base>.pkl; "
                      "unix_time = time.time(), same clock as experiment_start_unix"),
            "unix_minus_lsl_offset_s": time.time() - pylsl.local_clock(),
            "sleeve_config": {
                "left_position": LEFT_SLEEVE_POSITION, "right_position": RIGHT_SLEEVE_POSITION,
                "left_device_index": LEFT_DEVICE_INDEX, "right_device_index": RIGHT_DEVICE_INDEX,
                "motors_per_sleeve": MOTORS_PER_SLEEVE,
            },
            "sessions": sessions,
            "events": events,
        }
        try:
            with open(path, "wb") as f:
                pickle.dump(data, f)
            return True
        except Exception as e:
            self.status.emit(f"Haptic data NOT saved: {e}")
            return False

    # ------------------------------------------------------------------
    # Worker thread
    # ------------------------------------------------------------------
    def _thread_main(self, params: dict) -> None:
        _windows_timer_resolution(True)
        try:
            asyncio.run(self._run(params))
        except Exception as e:
            self.status.emit(f"Haptic error: {e}")
        finally:
            _windows_timer_resolution(False)
            self.running_changed.emit(False)

    async def _wait_until(self, target: float) -> None:
        """Sleep until ``target`` (perf_counter), staying responsive to stop()."""
        while not self._stop_event.is_set():
            remaining = target - time.perf_counter()
            if remaining <= 0:
                return
            # coarse sleep, then yield in the last ~2 ms for precise onset
            await asyncio.sleep(min(remaining - 0.002, 0.05) if remaining > 0.003 else 0)

    async def _log_devices(self, bh) -> None:
        """Log which sleeves bHaptics Player reports, to diagnose silent cues."""
        try:
            for side, (pos, _idx) in _SIDES.items():
                ok = await bh.is_bhaptics_device_connected(pos)
                self.status.emit(f"Haptic: {side} sleeve (position {pos}) connected: {ok}")
        except Exception as e:
            self.status.emit(f"Haptic: could not check sleeve connection ({e})")
        try:
            info = bh.get_device_info_json()
            if asyncio.iscoroutine(info):
                info = await info
            self.status.emit(f"Haptic: devices seen by bHaptics Player: {info}")
        except Exception as e:
            self.status.emit(f"Haptic: could not read device info ({e})")

    async def _run(self, p: dict) -> None:
        try:
            import bhaptics_python as bh
        except ImportError:
            raise RuntimeError("bhaptics_python not installed (pip install bhaptics-python)")

        self.status.emit("Haptic: connecting to bHaptics Player...")
        if not await bh.registry_and_initialize(BHAPTICS_APP_ID, BHAPTICS_API_KEY, ""):
            raise RuntimeError("bHaptics initialization failed (is bHaptics Player running?)")
        await asyncio.sleep(0.5)  # give the Player a moment after registration
        await self._log_devices(bh)

        session = {**p, "start_lsl": pylsl.local_clock(), "start_unix": time.time(),
                   "stop_lsl": None, "stop_unix": None}
        with self._lock:
            session_idx = len(self._sessions)
            self._sessions.append(session)
        self.running_changed.emit(True)
        self.status.emit(f"Haptic started: {p['mode']}, amplitude {p['intensity']}, "
                         f"{p['frequency_hz']:g} Hz, {p['duration_ms']} ms")

        values = [p["intensity"]] * MOTORS_PER_SLEEVE
        period = 1.0 / p["frequency_hz"]
        cue = 0
        t0 = time.perf_counter()
        try:
            while not self._stop_event.is_set():
                scheduled = t0 + cue * period
                await self._wait_until(scheduled)
                if self._stop_event.is_set():
                    break

                if p["mode"] == "synchronous":
                    sides = ["LEFT", "RIGHT"]
                else:
                    sides = ["LEFT"] if cue % 2 == 0 else ["RIGHT"]

                start_pc = time.perf_counter()
                start_lsl = pylsl.local_clock()
                start_unix = time.time()
                request_ids = await asyncio.gather(*(
                    bh.play_dot(_SIDES[s][0], p["duration_ms"], values, _SIDES[s][1]) for s in sides
                ))
                return_lsl = pylsl.local_clock()
                lateness_s = start_pc - scheduled

                with self._lock:
                    for side, req in zip(sides, request_ids):
                        row = {
                            "session": session_idx, "cue_number": cue + 1, "side": side,
                            "mode": p["mode"], "intensity": p["intensity"],
                            "duration_ms": p["duration_ms"], "lsl_time": start_lsl,
                            "lsl_time_return": return_lsl,
                            "scheduled_lsl_time": start_lsl - lateness_s,
                            "lateness_ms": lateness_s * 1000.0, "unix_time": start_unix,
                            "request_id": req,
                        }
                        for k in _EVENT_FIELDS:
                            self._events[k].append(row[k])

                cue += 1
                self.cue_count_changed.emit(cue)
                if any(r == -1 for r in request_ids):
                    self.status.emit(f"Haptic cue {cue} failed (request_id -1) - stopping")
                    break
        finally:
            with self._lock:
                session["stop_lsl"] = pylsl.local_clock()
                session["stop_unix"] = time.time()
            try:
                await bh.stop_all()
                await bh.close()
            except Exception:
                pass
            self.status.emit(f"Haptic stopped after {cue} cues "
                             f"({datetime.now().strftime('%H:%M:%S')})")
