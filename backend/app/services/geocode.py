"""Free, keyless forward geocoding of sports grounds via OpenStreetMap Nominatim.

Used by the location-refresh job to turn a stadium's name (and city) into
coordinates for the map view.  Only a place games are played at is an answer:
the search also finds streets, bus stops and the site of a demolished ground,
and a missing pin is better than a wrong one.  Nominatim's usage policy requires a
descriptive ``User-Agent`` identifying the application and caps callers at
**one request per second**, so every call is serialized behind an
``asyncio.Lock`` and spaced out by at least :data:`_MIN_INTERVAL` seconds.

Like every external-HTTP helper in the app this is defensive end to end:
network errors, timeouts, non-200 responses, and unparseable bodies are
logged and turned into ``None`` — it never raises, because the scheduler
relies on the never-raise contract (one un-geocodable venue must not abort
a whole refresh).  Results are cached on the team row by the scheduler, so
a resolved team is never geocoded again.
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from app import useragent
from app.services import http_client
from app.services.venue_coords import ground_name

logger = logging.getLogger(__name__)

_NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
# Nominatim's usage policy *requires* a descriptive User-Agent naming the
# application (a generic one gets blocked).
_HEADERS = useragent.headers("self-hosted")
_TIMEOUT = httpx.Timeout(15.0)

# How many results to look through for a ground (Nominatim's own default).
_RESULTS = 10

# The ``class`` and ``type`` (an OpenStreetMap tag) of places games are played
# at.  An arena is often filed under what else it hosts: Fenway Park is a
# "music_venue" and The O2 a "theatre".
_GROUND_KINDS: dict[str, frozenset[str]] = {
    "leisure": frozenset(
        {"golf_course", "ice_rink", "pitch", "sports_centre", "sports_hall", "stadium", "track"}
    ),
    "building": frozenset({"grandstand", "sports_centre", "sports_hall", "stadium"}),
    "amenity": frozenset(
        {
            "arts_centre",
            "concert_hall",
            "conference_centre",
            "events_venue",
            "exhibition_centre",
            "music_venue",
            "theatre",
        }
    ),
    "highway": frozenset({"raceway"}),
}

# Grounds the map has only under another name -> that name, asked 2026-12-27.
_MAP_NAMES = {
    ground_name(theirs): on_the_map
    for theirs, on_the_map in {
        # IFK Norrköping's, by its sponsor of the season.
        "Östgötaporten": "PlatinumCars Arena",
        # Kalamata's, which the map has in Greek.
        "Dimotiko Stadio Kalamatas": "Δημοτικό Στάδιο Καλαμάτας",
    }.items()
}

# Nominatim allows at most one request per second; serialize calls and
# enforce the minimum spacing so a batch refresh stays a good citizen.
_MIN_INTERVAL = 1.0
_rate_lock = asyncio.Lock()
_last_request_at = 0.0
_unanswered = 0


async def geocode(query: str, *, countries: tuple[str, ...] = ()) -> tuple[float, float] | None:
    """Locate a sports ground by name as ``(lat, lon)``; ``None`` on miss.

    The best result counts when it is a sports ground; failing that, the next
    one that is a ground **and** has the name asked for.  Below the best one
    the kind alone proves nothing: "Falkirk Stadium" also lists the stadium of
    the next town, whose address has "Falkirk" in it.  A building the map
    states no kind for counts as the best result under the very name.

    ``countries`` (ISO 3166-1 alpha-2 codes) limits the search to them: a
    bare "Red Bull Arena" is in Leipzig as well as in New Jersey.

    Serialized and rate-limited to <=1 request/second across the whole
    process.  Never raises: any failure (empty query, network/timeout,
    bad status, unparseable JSON, missing/garbage coordinates) is logged
    and returns ``None``.
    """
    query = (query or "").strip()
    if not query:
        return None

    params: dict[str, str | int] = {"q": query, "format": "json", "limit": _RESULTS}
    if countries:
        params["countrycodes"] = ",".join(countries)
    try:
        async with _rate_lock:
            await _respect_rate_limit()
            client = http_client.get_client("geocode", timeout=_TIMEOUT, headers=_HEADERS)
            response = await client.get(_NOMINATIM_URL, params=params)
            _mark_request()
            response.raise_for_status()
            payload = response.json()
    except Exception:
        global _unanswered
        _unanswered += 1
        logger.exception("geocode: lookup failed for %r — returning None", query)
        return None

    return _ground_coords(payload, query)


def unanswered() -> int:
    """How many requests have failed since the process started.

    ``None`` from a lookup means either "no such ground" or "could not be
    asked".  A caller about to act on the first compares this before and
    after: a change means the second.
    """
    return _unanswered


def _venue_query_variants(venue: str) -> list[str]:
    """Progressively-trimmed geocode queries for a venue string, most-specific first.

    Nominatim often fails on an over-specified
    ``"Stadium, Street, District, City"`` string yet resolves the bare
    ``"Stadium"`` or ``"Stadium, City"``.  Given the comma-separated
    segments we try, in order: the full string, the first segment plus the
    last (stadium + city), then the first segment alone — deduped, preserving
    order.  A single-segment venue yields just itself.
    """
    parts = [segment.strip() for segment in venue.split(",") if segment.strip()]
    if not parts:
        return []
    candidates = [venue.strip()]
    if len(parts) > 2:
        candidates.append(f"{parts[0]}, {parts[-1]}")
    if len(parts) > 1:
        candidates.append(parts[0])
    seen: set[str] = set()
    ordered: list[str] = []
    for candidate in candidates:
        folded = candidate.casefold()
        if candidate and folded not in seen:
            seen.add(folded)
            ordered.append(candidate)
    return ordered


async def geocode_venue(
    venue: str, *, countries: tuple[str, ...] = ()
) -> tuple[float, float] | None:
    """Geocode a stadium/venue string, retrying with trimmed variants.

    Wraps :func:`geocode` with :func:`_venue_query_variants` so an
    over-specified venue string (e.g. TheSportsDB's "Tottenham Hotspur
    Stadium, Bill Nicholson Way, Tottenham, London", which Nominatim can't
    resolve, while the bare stadium name resolves fine) still lands on the
    map.  Returns the first variant that resolves, or ``None``.
    ``countries`` limits every variant, as in :func:`geocode`.  A ground the
    map knows only by another name is asked for by that one
    (:data:`_MAP_NAMES`).  Never raises (``geocode`` is itself never-raise).
    """
    venue = _MAP_NAMES.get(ground_name(venue), venue or "")
    for variant in _venue_query_variants(venue):
        coords = await geocode(variant, countries=countries)
        if coords is not None:
            return coords
    return None


async def _respect_rate_limit() -> None:
    """Sleep just long enough that requests are >=1s apart.

    Called while holding ``_rate_lock`` so the spacing is enforced across
    concurrent callers, not merely within one.
    """
    now = time.monotonic()
    elapsed = now - _last_request_at
    if elapsed < _MIN_INTERVAL:
        await asyncio.sleep(_MIN_INTERVAL - elapsed)


def _mark_request() -> None:
    global _last_request_at
    _last_request_at = time.monotonic()


def _ground_coords(payload: object, query: str) -> tuple[float, float] | None:
    """The coordinates of the result that is the ground asked for, if one is."""
    results = [row for row in payload if isinstance(row, dict)] if isinstance(payload, list) else []
    if not results:
        logger.info("geocode: no results for %r", query)
        return None
    asked = set(ground_name(query).split())
    for rank, result in enumerate(results):
        category, kind = str(result.get("class")), result.get("type")
        best = rank == 0
        # A name in another alphabet leaves no words, which proves nothing.
        named = bool(asked) and asked <= set(ground_name(result.get("name")).split())
        if kind in _GROUND_KINDS.get(category, ()):
            suits = best or named
        else:
            # A building of no stated kind may be one: UFC Apex is.
            suits = (category, kind) == ("building", "yes") and best and named
        if not suits:
            continue
        try:
            # Nominatim returns them as strings.
            return float(result["lat"]), float(result["lon"])
        except (KeyError, TypeError, ValueError):
            logger.warning("geocode: result for %r missing usable coordinates", query)
            return None
    logger.info(
        "geocode: no sports ground for %r (the best result is %s/%s)",
        query,
        results[0].get("class"),
        results[0].get("type"),
    )
    return None
