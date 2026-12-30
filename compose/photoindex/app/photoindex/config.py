"""Settings, from the environment (compose/photoindex/docker-compose.yml)."""

import dataclasses
import os


def _float(name, default):
    return float(os.environ.get(name, default))


@dataclasses.dataclass(frozen=True)
class Settings:
    library: str
    database: str
    backups: str
    lock: str
    run_at: str
    scrub_bytes: int
    scrub_min_age_days: int
    temperature_file: str
    pause_at: float
    resume_at: float
    gone_ratio_limit: float
    port: int
    notify_base: str
    models: str
    threads: int
    accounts: str
    face_cache: str
    thumb_cache: str
    maps: str
    copy_root: str
    static: str
    # Wikipedia's places near a photo, asked with a point rounded to about 1 km (nearby.py); off with 0.
    nearby_online: bool = True
    # Where /config is on the host (lab2), to say where the caches are kept.
    host_config: str = ""


def load():
    config = os.environ.get("PHOTOINDEX_CONFIG_DIR", "/config")
    return Settings(
        library=os.environ.get("PHOTOINDEX_LIBRARY", "/library").rstrip("/"),
        database=os.path.join(config, "index.db"),
        backups=os.path.join(config, "backups"),
        lock=os.path.join(config, "run.lock"),
        run_at=os.environ.get("PHOTOINDEX_RUN_AT", "03:00"),
        scrub_bytes=int(_float("PHOTOINDEX_SCRUB_GB", 15) * 1e9),
        scrub_min_age_days=int(os.environ.get("PHOTOINDEX_SCRUB_MIN_AGE_DAYS", 7)),
        temperature_file=os.environ.get("PHOTOINDEX_TEMPERATURE", ""),
        pause_at=_float("PHOTOINDEX_PAUSE_AT", 80),
        resume_at=_float("PHOTOINDEX_RESUME_AT", 78),
        gone_ratio_limit=_float("PHOTOINDEX_GONE_LIMIT", 0.2),
        port=int(os.environ.get("PHOTOINDEX_PORT", 8080)),
        notify_base=os.environ.get("BATLAB_NOTIFY_BASE", ""),
        models=os.path.join(config, "models"),
        threads=int(os.environ.get("PHOTOINDEX_THREADS", 4)),
        accounts=os.path.join(config, "accounts.db"),
        face_cache=os.path.join(config, "cache", "faces"),
        thumb_cache=os.path.join(config, "cache", "thumbs"),
        maps=os.path.join(config, "maps"),
        # The library as the laptop sees it (the share mounted in Dolphin), for the page's Copy path buttons.
        copy_root=os.environ.get("PHOTOINDEX_COPY_ROOT", "").rstrip("/"),
        host_config=os.environ.get("PHOTOINDEX_HOST_CONFIG", "").rstrip("/"),
        static=os.environ.get("PHOTOINDEX_STATIC", "/opt/photoindex/static"),
        nearby_online=os.environ.get("PHOTOINDEX_NEARBY_ONLINE", "1") not in ("0", "false", "no", ""),
    )
