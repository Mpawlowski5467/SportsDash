"""Venue-name → coordinate resolution for the map's "upcoming games" mode.

Game rows carry only a venue *name*, not coordinates.  The map resolves a
game's venue with no network in the common cases — the World Cup host table
(:mod:`app.services.wc_venues`), a followed team's own resolved coordinates,
or a name index built from already-located ``TeamORM`` / ``StadiumORM`` rows.
A followed team's *away* game, though, can sit at a ground we've never
located; those venue names are geocoded by a background job
(:func:`app.scheduler.jobs.refresh_game_venue_coords`) and cached here, so a
request never geocodes inline (Nominatim is ≤1 req/s).

Best-effort throughout: with no Redis configured every read is a miss and
every write a no-op, so the map still works from the host table + the
in-memory index — it just won't gain the geocoded away grounds.
"""

from __future__ import annotations

import math
import re
import unicodedata

from app.services import cache

# A resolved stadium doesn't move, so hits live a week; a miss is re-checked
# sooner, so a transient Nominatim failure doesn't strand a venue for long.
_HIT_TTL_SECONDS = 7 * 24 * 3600
_MISS_TTL_SECONDS = 6 * 3600


# Letters NFKD leaves whole, as a source without them writes them.
_PLAIN_LETTERS = str.maketrans(
    {"ø": "o", "Ø": "O", "ı": "i", "æ": "ae", "Æ": "AE", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D"}
)
# A source names a ground in its own language or in English: "Brann Stadion"
# and "Brann Stadium", "Eryaman Stadyumu" and "Eryaman Stadium".
_STADIUM_WORDS = re.compile(r"\b(?:stadion|stadyumu|stadio|stade|estadio|estadi)\b")


def normalize(venue: str | None) -> str:
    """Fold accents/case, collapse non-alphanumerics — a forgiving match key.

    The same key is used for the in-memory venue index and the Redis cache,
    so a game's venue string and a stored stadium's venue string join even
    with punctuation/whitespace/diacritic drift (e.g. "St. James' Park" vs
    "St James Park", or "Estádio do Maracanã" vs "Estadio do Maracana").
    The words for "stadium" read as one.
    """
    decomposed = unicodedata.normalize("NFKD", (venue or "").translate(_PLAIN_LETTERS))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    plain = re.sub(r"[^a-z0-9]+", " ", stripped.casefold()).strip()
    return _STADIUM_WORDS.sub("stadium", plain)


def ground_name(venue: str | None) -> str:
    """The match key of the ground alone, without the place written after it.

    A stored venue is composed for the geocoder — "Villa Park, Aston,
    Birmingham" — while a fixture just says "Villa Park".
    """
    return normalize((venue or "").split(",", 1)[0])


def same_ground(one: str | None, other: str | None) -> bool:
    """Whether two venue strings can be read as one ground.

    True when one ground name has every word of the other: "Dens Park" and
    "The Scot Foam Stadium at Dens Park", "Stadium de Toulouse" and "Stadium
    Municipal de Toulouse".  A blank name matches nothing.
    """
    a, b = set(ground_name(one).split()), set(ground_name(other).split())
    return bool(a and b) and (a <= b or b <= a)


def contradicted(saved: str | None, own_venues: list[str]) -> bool:
    """Whether a club's own fixtures cast doubt on the ground saved for it.

    They do when the saved name is none of theirs, and also when it is only a
    part of theirs: older builds saved a bare town ("Sandefjord") as the
    ground of a club that plays at "Sandefjord Arena".
    """
    words = set(ground_name(saved).split())
    return bool(own_venues) and not any(
        words >= set(ground_name(venue).split()) for venue in own_venues
    )


def km_between(one: tuple[float, float], other: tuple[float, float]) -> float:
    """Roughly how far apart two ``(lat, lon)`` points are."""
    lat1, lat2 = math.radians(one[0]), math.radians(other[0])
    dlat, dlon = lat2 - lat1, math.radians(other[1] - one[1])
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


# Rows with one ground name within this are the same ground located twice —
# two clubs sharing it, or a legacy row beside its copy — not two grounds
# with a name in common.
_SAME_NAME_KM = 5.0


def build_index(teams: list, stadiums: list) -> dict[str, tuple[float, float]]:
    """Map venue names → ``(lat, lon)`` from located teams + stadiums.

    Pure: takes the already-fetched ``TeamORM`` rows (with ``home_venue`` +
    ``venue_lat``/``venue_lon``) and ``StadiumORM`` rows (with ``venue`` +
    ``lat``/``lon``) and indexes every one that has both a venue name and
    coordinates.  Teams win ties (listed last) — they're the user's own.

    Each row is filed under its whole venue string and under its ground name
    (:func:`ground_name`), the only part a fixture carries.  A whole string
    always wins, and a ground name that two different places share is left
    out: a game missing from the map is better than one in the wrong town.
    """
    located = [
        (getattr(row, "venue", None), getattr(row, "lat", None), getattr(row, "lon", None))
        for row in stadiums
    ] + [
        (
            getattr(row, "home_venue", None),
            getattr(row, "venue_lat", None),
            getattr(row, "venue_lon", None),
        )
        for row in teams
    ]
    index: dict[str, tuple[float, float]] = {}
    by_ground: dict[str, list[tuple[float, float]]] = {}
    for venue, lat, lon in located:
        key = normalize(venue)
        if not key or lat is None or lon is None:
            continue
        index[key] = (lat, lon)
        by_ground.setdefault(ground_name(venue), []).append((lat, lon))
    for name, places in by_ground.items():
        if not name or name in index:
            continue
        if all(km_between(places[0], place) <= _SAME_NAME_KM for place in places[1:]):
            index[name] = places[-1]
    return index


def _key(venue: str) -> str:
    return f"venuecoords:{normalize(venue)}"


async def get_cached(venue: str | None) -> tuple[float, float] | None:
    """Cached coordinates for a venue name, or ``None`` (miss / not yet resolved)."""
    if not normalize(venue):
        return None
    payload = await cache.cache_get_json(_key(venue))  # type: ignore[arg-type]
    if not isinstance(payload, dict):
        return None
    lat, lon = payload.get("lat"), payload.get("lon")
    if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
        return float(lat), float(lon)
    return None


async def has_entry(venue: str | None) -> bool:
    """Whether a venue has any cached entry — a hit OR a recorded miss.

    Lets the background job skip a venue it has already attempted (so a
    persistent geocode miss isn't re-tried on every pass), while
    :func:`get_cached` still reports a miss as unresolved to the route.
    """
    if not normalize(venue):
        return True  # nothing resolvable; treat as "handled"
    return await cache.cache_get_json(_key(venue)) is not None  # type: ignore[arg-type]


async def set_coords(venue: str | None, coords: tuple[float, float] | None) -> None:
    """Cache resolved coordinates, or a miss marker, for a venue name."""
    if not normalize(venue):
        return
    if coords is None:
        await cache.cache_set_json(_key(venue), {"miss": True}, _MISS_TTL_SECONDS)  # type: ignore[arg-type]
    else:
        await cache.cache_set_json(
            _key(venue),
            {"lat": coords[0], "lon": coords[1]},
            _HIT_TTL_SECONDS,  # type: ignore[arg-type]
        )
