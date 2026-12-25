"""Three clocks meet here.

- The home's (Morocco, TZ): what the page shows and takes, and what the
  files are named after. Always "wall" times without an offset on the API
  ("2026-12-18T14:30:00").
- UTC: what the server works in.
- The DVR's: its searches and addresses say "…Z" but mean its own wall clock,
  which is a fixed offset from UTC (CST-1:00:00 is UTC+1) and doesn't follow
  Morocco's changes by itself: keeper.py sets it. The offsets it had are kept,
  for what was recorded with them.
"""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def hours_text(by: timedelta) -> str:
    """ "1 h ahead", "30 min behind"."""
    hours, minutes = divmod(int(abs(by).total_seconds()) // 60, 60)
    size = " ".join(([f"{hours} h"] if hours else []) + ([f"{minutes} min"] if minutes else []))
    return f"{size} {'ahead' if by > timedelta() else 'behind'}"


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

    def said(self, moment: datetime, offsets: "Offsets") -> str:
        """For a file's own details: its time zone, and whether the time printed on the pictures is right."""
        home = moment.astimezone(self.zone).utcoffset() or timedelta()
        text = f"Recorded {self.wall(moment).replace('T', ' ')} Morocco time ({utc_text(home)})."
        printed = offsets.at(moment)
        if printed != home:
            text += f" The time printed on the picture is {utc_text(printed)}, {hours_text(printed - home)}."
        return text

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


def utc_text(offset: timedelta) -> str:
    minutes = int(offset.total_seconds() // 60)
    hours, rest = divmod(abs(minutes), 60)
    return f"UTC{'+' if minutes >= 0 else '-'}{hours}" + (f":{rest:02d}" if rest else "")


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

    def ahead(self, zone: ZoneInfo, start: float, end: float) -> list[tuple[float, float | None, timedelta]]:
        """When the time printed on the pictures wasn't the home's, from start to end (UTC seconds):
        from, to (None: still) and by how much it is ahead."""
        rows = self.rows()
        if not rows:
            return []
        # Both only change on the hour, or at a row.
        first = int(start) // 3600 * 3600
        times = sorted({start, *range(first + 3600, int(end) + 1, 3600), *(s for s, _o in rows if start < s < end)})
        spans: list[tuple[float, float | None, timedelta]] = []
        n, last = 0, timedelta()
        for stamp in times:
            while n + 1 < len(rows) and rows[n + 1][0] <= stamp:
                n += 1
            by = rows[n][1] - (datetime.fromtimestamp(stamp, zone).utcoffset() or timedelta())
            if by == last:
                continue
            if last:
                spans[-1] = (spans[-1][0], stamp, last)
            if by:
                spans.append((stamp, None, by))
            last = by
        return spans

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
        return self._nearest([moment for moment, _until in self._readings(wall)], near)

    def _readings(self, wall: datetime) -> list[tuple[datetime, float]]:
        """What a wall time can be in UTC, and until when the clock it was read on ran."""
        rows = self.rows() or [(0.0, timedelta())]
        found = []
        for n, (since, offset) in enumerate(rows):
            moment = (wall - offset).replace(tzinfo=timezone.utc)
            until = rows[n + 1][0] if n + 1 < len(rows) else float("inf")
            if (n == 0 or since <= moment.timestamp()) and moment.timestamp() < until:
                found.append((moment, until))
        # None: in the hour a forward change skipped. The offset from before it, then.
        return found or [((wall - offset).replace(tzinfo=timezone.utc), float("inf")) for _since, offset in rows]

    def starts(self, spans: list[tuple[datetime, datetime]], near: tuple[datetime, datetime],
               now: datetime | None = None) -> list[datetime]:
        """When each of a track's recordings (start and end on the DVR's wall clock) began, in UTC.
        In the hour the clock repeated, a wall time alone doesn't say: but a camera makes one recording
        at a time, none is from the future, and the DVR ends the one it is making when its clock changes."""
        slack = timedelta(seconds=5)
        latest = (now or datetime.now(timezone.utc)) + slack
        known: dict[int, datetime] = {}
        open_: dict[int, list[datetime]] = {}
        for n, (first, last) in enumerate(spans):
            readings = self._readings(first)
            can = [m for m, until in readings
                   if m <= latest and (m + (last - first) - slack).timestamp() <= until]
            open_[n] = can or [m for m, _until in readings]
        while True:
            for n in [n for n, can in open_.items() if len(can) == 1]:
                known[n] = open_.pop(n)[0]
            changed = False
            for n, can in open_.items():
                length = spans[n][1] - spans[n][0]
                free = [m for m in can if not any(
                    m + slack < start + (spans[k][1] - spans[k][0]) and start + slack < m + length
                    for k, start in known.items())]
                if free and len(free) < len(can):
                    open_[n], changed = free, True
            if not changed:
                break
        return [known[n] if n in known else self._nearest(open_[n], near) for n in range(len(spans))]

    @staticmethod
    def _nearest(candidates: list[datetime], near: tuple[datetime, datetime]) -> datetime:
        low, high = near

        def distance(moment: datetime) -> float:
            if moment < low:
                return (low - moment).total_seconds()
            if moment > high:
                return (moment - high).total_seconds()
            return 0.0

        return min(candidates, key=distance)
