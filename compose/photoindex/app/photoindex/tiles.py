"""Map tiles read on lab2 from the PMTiles files in /config/maps, one address per tile.

The page used to read the files itself, in byte ranges: a browser keeps those
badly, so every move fetched the same tiles again over Tailscale. Here each
tile is /api/v1/tiles/<map>/<z>/<x>/<y>.mvt, cached by the browser for a week
(the address carries the file's date, so a new download is fetched again).

PMTiles version 3, as https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md
describes it: a 127-byte header, a root directory, leaf directories, tiles."""

import functools
import gzip
import json
import os
import struct
import threading

HEADER = struct.Struct("<7sB11Q4B2B4iB2i")
COMPRESSION = {1: None, 2: "gzip", 3: "br", 4: "zstd"}


class Bad(ValueError):
    pass


def tile_id(z, x, y):
    """The tile's number on the Hilbert curve, counted over every zoom before it."""
    if z > 31 or not (0 <= x < 1 << z and 0 <= y < 1 << z):
        raise Bad("no such tile")
    acc = ((1 << (2 * z)) - 1) // 3
    d, s = 0, (1 << z) >> 1
    while s > 0:
        rx = 1 if x & s else 0
        ry = 1 if y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        if ry == 0:
            if rx == 1:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        s >>= 1
    return acc + d


def _varints(data):
    pos, n = 0, len(data)
    while pos < n:
        value, shift = 0, 0
        while True:
            byte = data[pos]
            pos += 1
            value |= (byte & 0x7F) << shift
            if byte < 0x80:
                break
            shift += 7
        yield value


def _directory(data):
    numbers = _varints(data)
    count = next(numbers)
    ids, run_lengths, lengths, offsets = [], [], [], []
    last = 0
    for _ in range(count):
        last += next(numbers)
        ids.append(last)
    run_lengths = [next(numbers) for _ in range(count)]
    lengths = [next(numbers) for _ in range(count)]
    for i in range(count):
        raw = next(numbers)
        offsets.append(offsets[i - 1] + lengths[i - 1] if raw == 0 and i > 0 else raw - 1)
    return ids, run_lengths, lengths, offsets


class Archive:
    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDONLY)
        self.stamp = int(os.stat(self.fd).st_mtime)
        head = HEADER.unpack(os.pread(self.fd, HEADER.size, 0))
        if head[0] != b"PMTiles" or head[1] != 3:
            raise Bad(f"{path} isn't a PMTiles version 3 file")
        (self.root_offset, self.root_length, self.meta_offset, self.meta_length, self.leaf_offset, _,
         self.data_offset, _, _, _, _) = head[2:13]
        self.internal = COMPRESSION.get(head[14])
        self.tile_compression = COMPRESSION.get(head[15])
        self.tile_type, self.min_zoom, self.max_zoom = head[16], head[17], head[18]
        self.bounds = [v / 1e7 for v in head[19:23]]
        self.center = [head[24] / 1e7, head[25] / 1e7, head[23]]
        if self.internal not in (None, "gzip"):
            raise Bad("only gzip directories are read")
        self._lock = threading.Lock()
        self.directory = functools.lru_cache(maxsize=4096)(self._read_directory)

    def _read(self, offset, length):
        return os.pread(self.fd, length, offset)

    def _unpack(self, data):
        return gzip.decompress(data) if self.internal == "gzip" else data

    def _read_directory(self, offset, length):
        return _directory(self._unpack(self._read(offset, length)))

    def metadata(self):
        return json.loads(self._unpack(self._read(self.meta_offset, self.meta_length)) or b"{}")

    def tile(self, z, x, y):
        """The tile's bytes as stored (still compressed), or None where the map has none."""
        if z < self.min_zoom or z > self.max_zoom:
            return None
        wanted = tile_id(z, x, y)
        offset, length = self.root_offset, self.root_length
        for _ in range(4):
            ids, runs, lengths, offsets = self.directory(offset, length)
            lo, hi = 0, len(ids) - 1
            found = None
            while lo <= hi:
                mid = (lo + hi) >> 1
                if ids[mid] < wanted:
                    lo = mid + 1
                elif ids[mid] > wanted:
                    hi = mid - 1
                else:
                    found = mid
                    break
            if found is None:
                if hi < 0:
                    return None
                found = hi
                if runs[found] and wanted - ids[found] >= runs[found]:
                    return None
            if runs[found]:
                return self._read(self.data_offset + offsets[found], lengths[found])
            offset, length = self.leaf_offset + offsets[found], lengths[found]
        return None

    def close(self):
        os.close(self.fd)


class Maps:
    """The map files of /config/maps, opened once."""

    NAMES = ("world", "detail")

    def __init__(self, folder):
        self.folder = folder
        self.open = {}
        self._lock = threading.Lock()

    def get(self, name):
        if name not in self.NAMES:
            return None
        with self._lock:
            if name not in self.open:
                path = os.path.join(self.folder, f"{name}.pmtiles")
                if not os.path.isfile(path):
                    return None
                self.open[name] = Archive(path)
            return self.open[name]

    def tilejson(self, name, base):
        archive = self.get(name)
        if archive is None:
            return None
        meta = archive.metadata()
        return {"tilejson": "3.0.0", "scheme": "xyz", "tiles": [f"{base}/{name}/{{z}}/{{x}}/{{y}}.mvt?v={archive.stamp}"],
                "minzoom": archive.min_zoom, "maxzoom": archive.max_zoom, "bounds": archive.bounds,
                "center": archive.center, "vector_layers": meta.get("vector_layers", []),
                "attribution": meta.get("attribution", "")}

    def close(self):
        for archive in self.open.values():
            archive.close()
