"""The one clipseerr: its database, catalog, services, notifications and the
engine following requests, made once at start and shared by the routes."""

import time

from batlab_common.lyrics import Stanzarr

from . import __version__, config, credits, events, libraries, notifications, outbound, services
from .accounts import open_accounts
from .cache import Cache
from .catalog.frames import Frames
from .catalog.hd import Hd
from .catalog.preview import Clips
from .catalog.reader import Reader
from .catalog.service import Catalog
from .catalog.verdicts import Verdicts
from .db import Database
from .hotlist import HotList
from .integrations import Integrations
from .known import Known
from .settings import SettingsStore
from .troubles import Troubles
from .tracker.engine import Engine
from .tracker.store import Requests

started_at = time.time()
conf = config.load()
db = Database(conf.database)
# People and keys (accounts.py), in clipseerr's database.
accounts = open_accounts(db)
settings = SettingsStore(db, conf)
http = outbound.client()
cache = Cache(db)
catalog = Catalog(cache, http, settings)
catalog.feed_key = conf.hot_feeds_key
catalog.stanzarr = Stanzarr(conf.stanzarr_url, conf.stanzarr_api_key, "clipseerr")
# Newly judged videos join Hot: its cached lists are dropped, read again when asked.
catalog.verdicts = Verdicts(cache, on_judged=lambda: cache.forget("hot:"))
# yt-dlp, in a process of its own (catalog/reader.py).
reader = Reader()
# What breaks in clipseerr itself, told on Discord.
troubles = Troubles(db, url=conf.apprise_url if conf.alerts_tag else "", tag=conf.alerts_tag, version=__version__)
reader.on_trouble = troubles.tell
# The videos in HD, handed on from YouTube.
hd = Hd(reader, http)
clips = Clips(conf.state_dir / "previews", reader)
# A video's moments: frames from YouTube's storyboard (catalog/frames.py).
frames = Frames(conf.state_dir / "frames", reader)
hotlist = HotList(db)
catalog.hotlist = hotlist
known = Known(db)
catalog.known = known
service_store = Integrations(db, "service", services.TYPES, describe_extra=services.describe_extra)
notification_store = Integrations(db, "notification", notifications.TYPES, events=events.NAMES)
notifier = notifications.Notifier(notification_store, http)
library_store = Integrations(db, "library", libraries.TYPES)
# Where credits are looked for, in order (Settings, Credits).
credit_store = Integrations(db, "credits", credits.TYPES)
catalog.credit_store = credit_store
library = libraries.LibraryIndex(library_store, http)
requests = Requests(db)
engine = Engine(requests, service_store, notifier.emit, settings, http, f"{conf.internal_url}/api/v1",
                conf.public_url)
