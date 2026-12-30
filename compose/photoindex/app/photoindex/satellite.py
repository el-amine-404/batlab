"""Satellite pictures for the maps (Esri World Imagery), fetched by lab2 when a map is switched to Satellite.

The page asks lab2 only (its rules let it load nothing from elsewhere); lab2 asks Esri for the square of the
picture by its number (zoom, column, row): no cookie, no page address, no name, the same plain user agent
each time. Esri learns which squares were looked at, from lab2's address, nothing else. Squares are kept a
week on lab2 (at most MAX_BYTES, the least recently seen go first), so a place looked at again comes at once
and isn't asked again. Nothing is fetched while the maps show lab2's own map.
"""

import os
import threading
import time
import urllib.error
import urllib.request

URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
ATTRIBUTION = "Imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community"
MAX_ZOOM = 19
KEEP = 7 * 86400
MAX_BYTES = 300 * 1024 * 1024
TIMEOUT = 8
AGENT = "photoindex (a home photo library)"


class Unreachable(Exception):
    """Esri couldn't be reached (no internet on lab2), or answered with an error."""


class Satellite:
    def __init__(self, folder, fetch=None, max_bytes=MAX_BYTES):
        self.folder = folder
        self.fetch = fetch or self._fetch
        self.max_bytes = max_bytes
        self.gate = threading.BoundedSemaphore(6)  # at most 6 asked of Esri at once
        self.lock = threading.Lock()
        self.written = 0

    @staticmethod
    def valid(z, x, y):
        return 0 <= z <= MAX_ZOOM and 0 <= x < 2 ** z and 0 <= y < 2 ** z

    def _path(self, z, x, y):
        return os.path.join(self.folder, str(z), str(x), f"{y}.jpg")

    @staticmethod
    def _fetch(z, x, y):
        request = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={"User-Agent": AGENT, "Accept": "image/*"})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 (a fixed https address)
                if not str(response.headers.get("Content-Type", "")).startswith("image/"):
                    raise Unreachable("Esri answered something that isn't a picture.")
                return response.read(2_000_000)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise Unreachable(f"Esri answered {error.code}.") from None
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise Unreachable(f"Couldn't reach Esri (is the internet down on lab2?): {getattr(error, 'reason', error)}") from None

    def tile(self, z, x, y):
        """The square's JPEG (bytes), from the week's keep or asked of Esri; None where Esri has none."""
        path = self._path(z, x, y)
        try:
            if time.time() - os.path.getmtime(path) < KEEP:
                with open(path, "rb") as f:
                    data = f.read()
                os.utime(path, (time.time(), os.path.getmtime(path)))  # seen: kept longer when trimming
                return data
        except OSError:
            pass
        with self.gate:
            data = self.fetch(z, x, y)
        if data:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            part = f"{path}.{threading.get_ident()}.part"
            with open(part, "wb") as f:
                f.write(data)
            os.replace(part, path)
            with self.lock:
                self.written += 1
                trim = self.written % 200 == 0
            if trim:
                self.trim()
        return data

    def trim(self):
        """Down to max_bytes: the squares seen longest ago go first, and those older than a week."""
        files = []
        for root, _, names in os.walk(self.folder):
            for name in names:
                path = os.path.join(root, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                files.append((st.st_atime, st.st_size, st.st_mtime, path))
        total = sum(f[1] for f in files)
        now = time.time()
        for seen, size, made, path in sorted(files):
            if total <= self.max_bytes and now - made < KEEP:
                continue
            try:
                os.remove(path)
                total -= size
            except OSError:
                pass
