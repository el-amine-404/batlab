"""Three clocks meet here.

- The home's (Morocco, TZ): what the page shows and takes, and what the
  files are named after. Always "wall" times without an offset on the API
  ("2026-12-18T14:30:00").
- UTC: what the server works in.
- The DVR's: its searches and addresses say "…Z" but mean its own wall clock,
  which is a fixed offset from UTC (CST-1:00:00 is UTC+1) and doesn't follow
  Morocco's changes. Since 2026-09-20 Morocco is UTC+0, so the DVR's clock
  reads an hour ahead. The offset is read from the DVR (/ISAPI/System/time),
  so a DVR set right later is followed: only footage recorded before such a
  change would then be found an hour off.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


class Clock:
    def __init__(self, zone: str):
        self.zone = ZoneInfo(zone)

    # ---- the home's wall clock ----------------------------------------------------------

    def parse_wall(self, text: str) -> datetime:
        """ "2026-12-18T14:30:00" (seconds optional) in the home's zone, as UTC.
        ValueError when it isn't one."""
        value = datetime.fromisoformat(text.strip())
        if value.tzinfo is not None:
            raise ValueError("a wall time has no offset")
        return value.replace(tzinfo=self.zone).astimezone(timezone.utc)

    def wall(self, moment: datetime) -> str:
        return moment.astimezone(self.zone).replace(tzinfo=None).isoformat(timespec="seconds")

    def day_bounds(self, day: date) -> tuple[datetime, datetime]:
        """The home's day, from its midnight to the next, in UTC (23 or 25 h on a change of offset)."""
        start = datetime.combine(day, time(), self.zone)
        end = datetime.combine(day + timedelta(days=1), time(), self.zone)
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc)

    def today(self) -> date:
        return datetime.now(self.zone).date()

    def wall_seconds(self, stamp: float) -> int:
        """UTC seconds → the home's wall clock counted as if it were UTC, as the page does (lib/time.ts)."""
        return int(stamp + datetime.fromtimestamp(stamp, self.zone).utcoffset().total_seconds())

    def file_stamp(self, moment: datetime) -> str:
        """For a file's name, in the home's time. Dots, not colons: Android and Windows refuse a colon."""
        return moment.astimezone(self.zone).strftime("%Y-%m-%d-%H.%M.%S")


# ---- the DVR's clock --------------------------------------------------------------------

def dvr_offset(local_time: str) -> timedelta:
    """The DVR's offset from its /ISAPI/System/time localTime
    ("2026-12-18T01:50:34+01:00"). ValueError when it has none."""
    value = datetime.fromisoformat(local_time.strip().replace("Z", "+00:00"))
    if value.utcoffset() is None:
        raise ValueError("no offset")
    return value.utcoffset()


def hik_zone(offset: timedelta) -> str:
    """The DVR's name for an offset: POSIX's, east negative (UTC+1 is
    "CST-1:00:00")."""
    minutes = int(offset.total_seconds() // 60)
    sign = "-" if minutes > 0 else "+"
    minutes = abs(minutes)
    return f"CST{sign}{minutes // 60}:{minutes % 60:02d}:00"


def parse_dvr_wall(text: str) -> datetime:
    """The DVR's "2026-12-17T09:29:09Z" (its wall clock, whatever the Z says), naive."""
    return datetime.fromisoformat(text.strip().rstrip("Z")).replace(tzinfo=None)


def search_time(wall: datetime) -> str:
    return wall.strftime("%Y-%m-%dT%H:%M:%SZ")


def address_time(wall: datetime) -> str:
    return wall.strftime("%Y%m%dT%H%M%SZ")


class Offsets:
    """The DVR's offset from UTC through time (db.py, dvr_offsets): each row
    holds from its moment until the next."""

    def __init__(self, db):
        self._db = db

    def rows(self) -> list[tuple[float, timedelta]]:
        return [(r["since"], timedelta(seconds=r["offset_seconds"]))
                for r in self._db.all("SELECT since, offset_seconds FROM dvr_offsets ORDER BY since")]

    def seeded(self) -> bool:
        return self._db.one("SELECT 1 FROM dvr_offsets") is not None

    def add(self, since: float, offset: timedelta) -> None:
        self._db.run("INSERT OR REPLACE INTO dvr_offsets (since, offset_seconds) VALUES (?, ?)",
                     (since, int(offset.total_seconds())))

    def current(self) -> timedelta | None:
        rows = self.rows()
        return rows[-1][1] if rows else None

    def at(self, moment: datetime) -> timedelta:
        rows = self.rows()
        if not rows:
            raise RuntimeError("the DVR's offset isn't known yet")
        stamp = moment.timestamp()
        found = rows[0][1]
        for since, offset in rows:
            if since <= stamp:
                found = offset
        return found

    def to_wall(self, moment: datetime) -> datetime:
        """UTC → the DVR's wall clock then, naive."""
        return (moment.astimezone(timezone.utc) + self.at(moment)).replace(tzinfo=None)

    def spread(self) -> timedelta:
        """How far apart the DVR's offsets have been: 0 until its clock changes."""
        offsets = [o for _s, o in self.rows()]
        return (max(offsets) - min(offsets)) if offsets else timedelta()

    def wall_span(self, start: datetime, end: datetime) -> tuple[datetime, datetime]:
        """The DVR's wall times a UTC window went through: after its clock went
        back, the window's last wall time can be earlier than readings inside it."""
        moments = [start, end]
        for since, _offset in self.rows():
            if start.timestamp() < since < end.timestamp():
                moment = datetime.fromtimestamp(since, timezone.utc)
                moments += [moment - timedelta(seconds=1), moment]
        walls = [self.to_wall(m) for m in moments]
        return min(walls), max(walls)

    def from_wall(self, wall: datetime, near: tuple[datetime, datetime]) -> datetime:
        """The DVR's wall time → UTC. After the DVR's clock went back an hour
        a wall time happened twice, and after it went forward one never did:
        of the readings each period allows, the one nearest `near` (the UTC
        window being asked about) wins."""
        rows = self.rows() or [(0.0, timedelta())]
        candidates = []
        for n, (since, offset) in enumerate(rows):
            moment = (wall - offset).replace(tzinfo=timezone.utc)
            until = rows[n + 1][0] if n + 1 < len(rows) else float("inf")
            if (n == 0 or since <= moment.timestamp()) and moment.timestamp() < until:
                candidates.append(moment)
        if not candidates:
            # In the hour a forward change skipped: the offset from before it.
            candidates = [(wall - offset).replace(tzinfo=timezone.utc) for _since, offset in rows]
        low, high = near

        def distance(moment: datetime) -> float:
            if moment < low:
                return (low - moment).total_seconds()
            if moment > high:
                return (moment - high).total_seconds()
            return 0.0

        return min(candidates, key=distance)
