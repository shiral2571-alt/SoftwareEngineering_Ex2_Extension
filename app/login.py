"""Limits on guessing passwords and PINs. On a public address anyone can try (D-27, D-29)."""
import secrets
import threading
import time


class AttemptLimiter:
    """After `limit` attempts for the same key, the next one must wait until `wait_s` seconds passed since the last.

    The key is the account and not the network address, because addresses are easy to fake behind a proxy.
    A lecturer who is already signed in is not affected.
    """
    KEEP = 1000

    def __init__(self, limit: int = 5, wait_s: float = 60, clock=time.time):
        self.limit, self.wait_s, self.clock = limit, wait_s, clock
        self._attempts: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Call before checking; it counts the attempt, so many tries at the same moment can't slip through."""
        now = self.clock()
        with self._lock:
            if len(self._attempts) > self.KEEP:
                self._attempts = {k: v for k, v in self._attempts.items() if now - v[1] < self.wait_s}
            count, last = self._attempts.get(key, (0, now))
            if count >= self.limit:
                if now - last < self.wait_s:
                    return False
                count = 0
            self._attempts[key] = (count + 1, now)
            return True

    def blocked(self, key: str) -> bool:
        """For places that count only mistakes, with `failed`: many correct tries at the same moment are fine there."""
        with self._lock:
            count, last = self._attempts.get(key, (0, 0.0))
            return count >= self.limit and self.clock() - last < self.wait_s

    def failed(self, key: str) -> None:
        now = self.clock()
        with self._lock:
            count, last = self._attempts.get(key, (0, now))
            self._attempts[key] = (count + 1 if now - last < self.wait_s else 1, now)

    def succeeded(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


class LoginGuard:
    """The server PIN: proves that you run the server. Needed only to take over courses from before accounts."""
    WAIT_S = 60

    def __init__(self, pin: str, clock=time.time):
        self.pin, self._limiter = pin, AttemptLimiter(5, self.WAIT_S, clock)

    def try_pin(self, pin: str) -> str:
        """Returns "ok", "wrong" or "wait"."""
        if not self._limiter.allow("pin"):
            return "wait"
        if not secrets.compare_digest(pin.encode(), self.pin.encode()):
            return "wrong"
        self._limiter.succeeded("pin")
        return "ok"
