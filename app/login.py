"""Lecturer login. On a public address anyone can try PINs, so guessing is limited (D-27)."""
import secrets
import threading
import time


class LoginGuard:
    """After MAX_WRONG wrong PINs, nobody can log in until WAIT_S seconds have passed since the last one.

    The limit is for everyone together and not per address, because addresses are easy to fake behind a proxy.
    A lecturer who is already logged in is not affected.
    """
    MAX_WRONG = 5
    WAIT_S = 60

    def __init__(self, pin: str, clock=time.time):
        self.pin, self.clock = pin, clock
        self._wrong, self._last = 0, 0.0
        self._lock = threading.Lock()

    def try_pin(self, pin: str) -> str:
        """Returns "ok", "wrong" or "wait"."""
        with self._lock:
            if self._wrong >= self.MAX_WRONG:
                if self.clock() - self._last < self.WAIT_S:
                    return "wait"
                self._wrong = 0
            if secrets.compare_digest(pin.encode(), self.pin.encode()):
                self._wrong = 0
                return "ok"
            self._wrong, self._last = self._wrong + 1, self.clock()
            return "wrong"
