"""Keeps lab2 cool: work waits while the CPU package is above pause_at
and goes on once it is back to resume_at."""

import glob
import os
import time


def find_sensor():
    """The CPU package sensor (x86_pkg_temp), else the first readable one."""
    zones = sorted(glob.glob("/sys/class/thermal/thermal_zone*"))
    for zone in zones:
        try:
            with open(os.path.join(zone, "type")) as file:
                if file.read().strip() == "x86_pkg_temp":
                    return os.path.join(zone, "temp")
        except OSError:
            continue
    for zone in zones:
        if read(os.path.join(zone, "temp")) is not None:
            return os.path.join(zone, "temp")
    return None


def read(path):
    try:
        with open(path) as file:
            return int(file.read().strip()) / 1000
    except (OSError, ValueError):
        return None


class Gate:
    def __init__(self, sensor, pause_at, resume_at, sleep=time.sleep, check_every=30, on_pause=None):
        self.sensor = sensor or find_sensor()
        self.pause_at, self.resume_at = pause_at, resume_at
        self._sleep, self._every, self._on_pause = sleep, check_every, on_pause
        self.paused_seconds = 0.0

    def temperature(self):
        return read(self.sensor) if self.sensor else None

    def wait(self, should_stop=None):
        """Return once it is cool enough (at once when there is no sensor)."""
        degrees = self.temperature()
        if degrees is None or degrees <= self.pause_at:
            return
        if self._on_pause:
            self._on_pause(degrees)
        while degrees is not None and degrees > self.resume_at:
            if should_stop and should_stop():
                return
            self._sleep(self._every)
            self.paused_seconds += self._every
            degrees = self.temperature()
        if self._on_pause:
            self._on_pause(None)
