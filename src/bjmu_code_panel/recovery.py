"""Wake sleeping collectors without starting new connections in request threads."""

import threading
import time


class Retries:
    def __init__(self):
        self.condition = threading.Condition()
        self.waiting = {}
        self.last_wake = {}
        self.route_changed = -1.0

    def _wake(self, host, now):
        # Coalesce double clicks and bursts of route changes while a VPN comes up.
        if now - self.last_wake.get(host, -10) < 5:
            return False
        self.last_wake[host] = now
        self.waiting.pop(host, None)
        return True

    def request(self, hosts, *, network=False):
        with self.condition:
            now = time.monotonic()
            if network:
                self.route_changed = now
            count = 0
            for host in hosts:
                stop = self.waiting.get(host)
                if stop is None or stop.is_set() or (network and host == "local"):
                    continue
                count += self._wake(host, now)
            if count:
                self.condition.notify_all()
            return count

    def wait(self, host, stop, delay, started):
        """Return true only for an early retry. A cancellation always wins."""
        with self.condition:
            if stop.is_set():
                return False
            # An old connection can take seconds to fail after a route change.
            if host != "local" and started < self.route_changed:
                if self._wake(host, time.monotonic()):
                    return True
            self.waiting[host] = stop
            try:
                self.condition.wait_for(
                    lambda: stop.is_set() or host not in self.waiting, timeout=delay
                )
                return host not in self.waiting and not stop.is_set()
            finally:
                self.waiting.pop(host, None)

    def cancel(self, host, stop):
        with self.condition:
            stop.set()
            self.last_wake.pop(host, None)
            self.condition.notify_all()
