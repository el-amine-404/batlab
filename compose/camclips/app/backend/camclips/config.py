"""What the environment says (compose/camclips/docker-compose.yml)."""

import os
import re
import urllib.parse
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Camera:
    id: str
    # The DVR's channel: its recordings are track <channel>01.
    channel: int
    name: str

    @property
    def track(self) -> int:
        return self.channel * 100 + 1


@dataclass(frozen=True)
class Config:
    port: int
    state_dir: Path
    # The big, slow disk: the timeline's photos and the videos made.
    data_dir: Path
    static_dir: Path
    # The home's time zone: what the page's times and the files' names are in.
    zone: str
    dvr_host: str
    dvr_user: str
    dvr_password: str
    cameras: tuple[Camera, ...]
    # The account made on the first start, when nobody exists.
    admin_user: str
    admin_password: str
    max_minutes: int
    keep_days: int
    # What the finished videos, and the DVR's blocks kept for the next video, may take on disk.
    clips_bytes: int
    cache_bytes: int
    # The iGPU's render node; empty or missing: the CPU encodes.
    vaapi_device: str
    # Above this many °C no photos are made for the past.
    hot: int

    @property
    def database(self) -> Path:
        return self.state_dir / "camclips.db"

    @property
    def clips_dir(self) -> Path:
        return self.data_dir / "clips"

    @property
    def pictures_dir(self) -> Path:
        return self.data_dir / "photos"

    @property
    def work_dir(self) -> Path:
        return self.state_dir / "work"


def _cameras(raw: str) -> tuple[Camera, ...]:
    """ "rooftop=1:Rooftop,street=2:Street"."""
    cameras = []
    for part in filter(None, (p.strip() for p in raw.split(","))):
        found = re.fullmatch(r"([a-z0-9-]{1,30})=([1-9][0-9]?):(.{1,40})", part)
        if not found:
            raise SystemExit(f"CAMCLIPS_CAMERAS: {part!r} isn't id=channel:Name")
        cameras.append(Camera(found[1], int(found[2]), found[3].strip()))
    if not cameras:
        raise SystemExit("CAMCLIPS_CAMERAS names no camera")
    return tuple(cameras)


def _int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    raw = env.get(name, "").strip() or str(default)
    if not raw.isdigit() or not low <= int(raw) <= high:
        raise SystemExit(f"{name} must be a whole number from {low} to {high}, not {raw!r}")
    return int(raw)


def load(env: Mapping[str, str] = os.environ) -> Config:
    host = env.get("CAMCLIPS_DVR_HOST", "").strip()
    if not host:
        raise SystemExit("CAMCLIPS_DVR_HOST is empty")
    return Config(
        port=_int(env, "CAMCLIPS_PORT", 8860, 1, 65535),
        state_dir=Path(env.get("CAMCLIPS_STATE", "/state")),
        data_dir=Path(env.get("CAMCLIPS_DATA", "").strip() or env.get("CAMCLIPS_STATE", "/state")),
        static_dir=Path(env.get("CAMCLIPS_STATIC", "/opt/camclips/static")),
        zone=env.get("TZ", "").strip() or "Africa/Casablanca",
        dvr_host=host,
        # compose/.env has them URL-encoded, as Frigate's RTSP addresses need them.
        dvr_user=urllib.parse.unquote(env.get("CAMCLIPS_DVR_USER", "")),
        dvr_password=urllib.parse.unquote(env.get("CAMCLIPS_DVR_PASSWORD", "")),
        cameras=_cameras(env.get("CAMCLIPS_CAMERAS", "rooftop=1:Rooftop,street=2:Street")),
        admin_user=env.get("CAMCLIPS_ADMIN_USER", "").strip(),
        admin_password=env.get("CAMCLIPS_ADMIN_PASSWORD", ""),
        max_minutes=_int(env, "CAMCLIPS_MAX_MINUTES", 240, 1, 240),
        keep_days=_int(env, "CAMCLIPS_KEEP_DAYS", 30, 1, 365),
        clips_bytes=_int(env, "CAMCLIPS_CLIPS_GB", 20, 1, 2000) * 1024**3,
        cache_bytes=_int(env, "CAMCLIPS_CACHE_GB", 6, 0, 2000) * 1024**3,
        vaapi_device=env.get("CAMCLIPS_VAAPI_DEVICE", "/dev/dri/renderD128").strip(),
        hot=_int(env, "CAMCLIPS_HOT", 80, 40, 100),
    )
