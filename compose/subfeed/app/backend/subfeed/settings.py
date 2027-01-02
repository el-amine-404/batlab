"""The settings (GET and PATCH /api/v1/settings), kept in the database. The
environment gives the first values (config.py); what is saved wins."""

import re
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import Config
from .db import Database

KEY = "settings"
# The Reddit account's private feed key, kept apart: the settings never answer it.
PRIVATE_KEY = "reddit_private"
POLL_MINUTES = (15, 1440)


class Settings(BaseModel):
    default_poll_minutes: int = Field(description="How often a new feed is read, unless it says otherwise.")
    keep_days: int = Field(description="Posts older than this many days are forgotten; 0 keeps them all.")
    failing_after: int = Field(description="Failed reads in a row before a feed is said to be failing "
                                           "(the feed.failing event).")
    backfill_posts: int = Field(description="Posts a new feed takes from the community's history; 0 starts it "
                                            "with what is new.")
    public_url: str = Field(description="The page's address, for links in messages; empty leaves them out.")
    reddit_user: str = Field("", description="The Reddit account subfeed reads as (its private feed link is set), "
                                             "empty when none. The link itself is never answered.")


class SettingsPatch(BaseModel):
    """Only the fields to change; the others keep their value."""

    # strict: a number is a number (false isn't 0).
    model_config = ConfigDict(extra="forbid", strict=True)

    default_poll_minutes: int | None = Field(None, ge=POLL_MINUTES[0], le=POLL_MINUTES[1])
    keep_days: int | None = Field(None, ge=0, le=3650)
    failing_after: int | None = Field(None, ge=1, le=50)
    backfill_posts: int | None = Field(None, ge=0, le=1000)
    public_url: str | None = Field(None, max_length=300)
    reddit_feed_link: str | None = Field(None, max_length=500, description=(
        "A private feed link of a Reddit account (old.reddit.com/prefs/feeds): subfeed then reads Reddit as it, "
        "and sees what only people signed in see. Empty removes it."))

    @field_validator("reddit_feed_link")
    @classmethod
    def _reddit_feed_link(cls, value):
        if value is None or not value.strip():
            return value if value is None else ""
        return "&".join(private_feed(value))

    @field_validator("public_url")
    @classmethod
    def _public_url(cls, value):
        if value is None:
            return value
        value = value.strip().rstrip("/")
        if value and not re.fullmatch(r"https?://[^\s/]+(?:/\S*)?", value):
            raise ValueError("The page's address starts with http:// or https://.")
        return value


def private_feed(link: str) -> tuple[str, str]:
    """(feed, user) from a private feed link: https://old.reddit.com/.rss?feed=<key>&user=<name>."""
    parts = urlsplit(link.strip())
    query = parse_qs(parts.query)
    feed, user = (query.get("feed") or [""])[0], (query.get("user") or [""])[0]
    if not (parts.hostname or "").endswith("reddit.com") or not re.fullmatch(r"[0-9a-f]{16,64}", feed) \
            or not re.fullmatch(r"[A-Za-z0-9_-]{3,20}", user):
        raise ValueError("Paste one of the links of old.reddit.com/prefs/feeds: it has feed=… and user=….")
    return f"feed={feed}", f"user={user}"


class SettingsStore:
    def __init__(self, db: Database, config: Config):
        self._db = db
        # Posts are kept, as clipfeed kept them: a few thousand a year are a few MB.
        self._defaults = Settings(default_poll_minutes=30, keep_days=0, failing_after=3, backfill_posts=500,
                                  public_url=config.public_url)
        self._value = self._load()

    def _load(self) -> Settings:
        saved = self._db.get(KEY, {}) or {}
        value = self._defaults.model_copy(update={k: v for k, v in saved.items() if k in Settings.model_fields})
        private = self.reddit_private()
        return value.model_copy(update={"reddit_user": private["user"] if private else ""})

    def reddit_private(self) -> dict | None:
        """{"feed", "user"} of the Reddit account subfeed reads as, or None."""
        saved = self._db.get(PRIVATE_KEY) or ""
        return dict(part.split("=", 1) for part in saved.split("&")) if saved else None

    def __call__(self) -> Settings:
        return self._value

    def update(self, patch: SettingsPatch) -> Settings:
        changes = patch.model_dump(exclude_none=True)
        if "reddit_feed_link" in changes:
            self._db.put(PRIVATE_KEY, changes.pop("reddit_feed_link"))
        saved = self._db.get(KEY, {}) or {}
        saved.update(changes)
        self._db.put(KEY, saved)
        self._value = self._load()
        return self._value
