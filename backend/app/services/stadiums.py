"""Stadium enrichment via TheSportsDB's keyless ``searchteams.php``.

ESPN ships no venue for soccer clubs, and an off-season team has no stored
fixture to borrow a venue from — so a freshly-followed club (e.g. Chelsea)
never lands on the map.  This service fills that gap by looking a team up
*by name* on TheSportsDB (already an integrated provider) and returning a
:class:`~app.models.domain.TeamLocation` carrying the stadium name, the
free-text location, seating capacity, the year opened, a stadium photo,
and — when the matched team has a venue record — coordinates parsed from
the venue's DMS map reference.

Two endpoints are used, both on the public ``"123"`` test key:

* ``searchteams.php?t={name}`` — the stadium NAME (``strStadium``), a
  free-text ``strLocation``, ``intStadiumCapacity`` and an ``idVenue``;
* ``lookupvenue.php?id={idVenue}`` — the stadium PHOTO (``strThumb``),
  the year opened (``intFormedYear``) and a ``strMap`` coordinate string
  the geocoder would otherwise have to resolve.

Like every external-HTTP helper in the app this is defensive end to end:
the free tier returns several name matches (a club, its U21/women's/youth
sides, unrelated same-named clubs), is aggressively rate-limited (a 429
comes back as an HTML body, not JSON), and routinely omits fields.  Every
network call and every parse is guarded so any failure (HTTP error,
non-JSON body, timeout, missing/garbage field) is logged and degrades to
``None`` — it never raises, because the scheduler's location-refresh job
relies on the never-raise contract.  Successful lookups are cached
in-process (keyed by the normalized name + sport) so the same team is
never re-fetched within a process lifetime.

``None`` from :func:`lookup_stadium` therefore has two meanings — the
provider has no such team, or the provider could not be asked — and
:func:`lookup_settled` is how a caller tells them apart.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.models.domain import TeamLocation
from app.providers.http_util import TransientProviderError
from app.services import tsdb_client
from app.services.club_countries import club_countries
from app.services.venue_coords import normalize, same_ground

logger = logging.getLogger(__name__)

# Base URL, sport-label map, coercion helpers, the shared HTTP client and
# the process-wide pacing gate all live in services.tsdb_client.
_SPORT_LABEL = tsdb_client.SPORT_LABEL

# Teams the search does not find under ESPN's name -> the name that does find
# them, asked 2026-12-26 and 27: four nations, then clubs.  (Jordan finds a
# Formula 1 team and the United States a team without a stadium, under any
# name tried: ``home_grounds.nation_ground`` has their homes.)
_SEARCH_NAMES = {
    "bosnia-herzegovina": "Bosnia",
    "congo dr": "DR Congo",
    "czechia": "Czech Republic",
    "türkiye": "Turkey",
    "sønderjyske fodbold": "Sonderjyske",
    "athletico-pr": "Athletico Paranaense",
    "kvc westerlo": "Westerlo",
    "waasland-beveren": "SK Beveren",
}

# Bump whenever the rule for accepting a search result changes.  The refresh
# jobs compare it with the version the saved grounds were matched under and
# ask again about the ones that look wrong (see :func:`saved_ground_stands`).
MATCH_VERSION = 2
# ``app_meta`` key: the version in force for the stadium cache and when it
# first ran here (``repository.matching_rules_since``).
MATCH_META_KEY = "stadium_match_version"
# The same pair for national teams, whose saved grounds were first checked
# later.  Kept apart so that checking them does not ask about every club again.
NATION_MATCH_VERSION = 1
NATION_MATCH_META_KEY = "nation_match_version"

# In-process cache: a resolved (or definitively-missed) lookup is reused for
# the life of the process.  A definitive miss (the search succeeded, nothing
# matched) is cached as ``None`` so a known-missing team is not re-fetched on
# every refresh pass — but a TRANSIENT failure (a rate-limited 429, a timeout)
# is deliberately NOT cached, so one bad refresh can't permanently strand a
# real club (the off-season map bug).
_cache: dict[str, TeamLocation | None] = {}
# Keys of the hits whose record carries the very name that was searched for.
_exact: set[str] = set()
# Separate cache for the club "About" lookup (description + founded year),
# which reads the same ``searchteams.php`` hit but returns different facts.
_info_cache: dict[str, "TeamInfo | None"] = {}


@dataclass(frozen=True)
class TeamInfo:
    """Club background facts for the team page's "About" section."""

    description: str | None = None  # history paragraph (``strDescriptionEN``)
    founded: int | None = None  # founding year (``intFormedYear``)
    # The stadium's own prose (``strStadiumDescription`` from the venue
    # record), for the "About" section's stadium sub-section.
    venue_description: str | None = None


def _cache_key(name: str, sport: str | None, country: str | None) -> str:
    """The key both lookup caches file a (trimmed) name + sport + country under."""
    key = f"{name.casefold()}|{(sport or '').casefold()}"
    return f"{key}|{country.casefold()}" if country else key


async def lookup_stadium(
    team_name: str, *, sport: str | None = None, country: str | None = None
) -> TeamLocation | None:
    """Resolve a team's home stadium (+ facts) by name; ``None`` on miss.

    Searches TheSportsDB for ``team_name``, rejects a club of another
    ``sport`` or one from outside the league's ``country`` (each when given)
    as a miss, and enriches the best match with the venue record's photo and
    coordinates.  ``country`` is ESPN's league-code prefix, as
    ``espn_catalog.league_country_code`` returns it.  Cached per ``(name,
    sport, country)`` and never raises: any failure is logged and returns
    ``None``.  Returns a partial
    :class:`TeamLocation` (e.g. venue + capacity, no coords) when only some
    facts are available — the caller geocodes a coord-less venue.
    """
    name = (team_name or "").strip()
    if not name:
        return None

    cache_key = _cache_key(name, sport, country)
    if cache_key in _cache:
        return _cache[cache_key]

    _exact.discard(cache_key)  # it describes the cached hit, and there is none
    ok, team = await _search_team(name, sport, country)
    if not ok:
        # Transient fetch failure — leave it UNcached so the next refresh
        # retries instead of permanently returning None for a real club.
        return None
    if team is None:
        # Definitive miss (the search succeeded, nothing matched) — cache it.
        _cache[cache_key] = None
        return None

    location, complete = await _build_location(team)
    if complete:  # else the ground's own record was refused: ask again later
        _cache[cache_key] = location
    if _carries_name(team, name):
        _exact.add(cache_key)
    return location


def matched_by_name(
    team_name: str, *, sport: str | None = None, country: str | None = None
) -> bool:
    """Whether the hit :func:`lookup_stadium` returned is under this very name.

    The search is loose: "Seattle Sounders FC" finds the club's reserve side
    in Tacoma, "St. Louis CITY SC" finds Louisville City.  Such a hit has the
    right sport and country and is still another team, so a caller that knows
    where the team really plays should check it.  Reads the cache only.
    """
    return _cache_key((team_name or "").strip(), sport, country) in _exact


def lookup_settled(team_name: str, *, sport: str | None = None, country: str | None = None) -> bool:
    """Whether :func:`lookup_stadium` has a final answer for this team.

    ``None`` from a lookup means either "TheSportsDB has no such team" or
    "TheSportsDB could not be asked" (a rate-limited 429, a timeout).  Only
    the first is an answer, and only answers — a hit or a definitive miss —
    are kept in the lookup cache, so membership there is the difference (a hit
    whose ground's own record was refused is only half an answer).  A
    caller that got ``None`` and finds the lookup unsettled knows nothing
    about the team yet and should ask again later rather than record a miss.

    A blank name is settled: there is nothing to ask, and the ``None`` it
    gets will never change.  Reads the cache only; never makes a request.
    """
    name = (team_name or "").strip()
    if not name:
        return True
    return _cache_key(name, sport, country) in _cache


async def lookup_team_info(
    team_name: str, *, sport: str | None = None, country: str | None = None
) -> TeamInfo | None:
    """Resolve a club's "About" facts (description + founded + venue prose).

    Reads the same ``searchteams.php`` hit as :func:`lookup_stadium` —
    ``strDescriptionEN`` and ``intFormedYear`` — and, when the hit carries an
    ``idVenue``, the venue record's ``strStadiumDescription`` (one extra
    paced ``lookupvenue.php`` call).  Cached per ``(name, sport, country)``
    and never raises: any failure or a hit with none of the three facts returns
    ``None`` so the caller can fall back to another source (e.g. Wikipedia).
    A failed venue lookup degrades to a missing ``venue_description`` only —
    the club facts that did resolve are still returned (and cached), exactly
    like :func:`_build_location` keeps partial venue facts.
    """
    name = (team_name or "").strip()
    if not name:
        return None

    cache_key = _cache_key(name, sport, country)
    if cache_key in _info_cache:
        return _info_cache[cache_key]

    ok, team = await _search_team(name, sport, country)
    if not ok:
        # Transient fetch failure — don't cache, so the next refresh retries.
        return None
    info: TeamInfo | None = None
    if team is not None:
        description = _clean(team.get("strDescriptionEN"))
        founded = _coerce_int(team.get("intFormedYear"))
        _, venue = await _lookup_venue(team.get("idVenue"))
        venue_description = _clean(venue.get("strStadiumDescription")) if venue else None
        if description is not None or founded is not None or venue_description is not None:
            info = TeamInfo(
                description=description,
                founded=founded,
                venue_description=venue_description,
            )
    _info_cache[cache_key] = info
    return info


async def _search_team(
    name: str, sport: str | None, country: str | None
) -> tuple[bool, dict | None]:
    """Fetch ``searchteams.php`` and pick the best match for name + sport + country.

    Returns ``(ok, team)``:

    * ``ok`` is ``False`` ONLY when the HTTP call itself failed
      (network/timeout/429/non-JSON) — a *transient* miss the caller must
      NOT cache, or one rate-limited refresh would poison a real club's
      lookup with ``None`` for the rest of the process (the off-season map
      bug: a club that TheSportsDB knows perfectly well never re-resolves).
    * ``team`` is the chosen dict on a hit, or ``None`` on a *definitive*
      miss (the search succeeded but no candidate had a usable record) —
      which the caller is free to cache.
    """
    name = _SEARCH_NAMES.get(name.casefold(), name)
    payload = await _get_json("searchteams.php", {"t": name})
    if payload is None or payload is _NO_ANSWER:
        # The call failed — distinct from "no such team".  Signal transient.
        return False, None
    teams = payload.get("teams") if isinstance(payload, dict) else None
    if not isinstance(teams, list) or not teams:
        return True, None

    candidates = [team for team in teams if isinstance(team, dict)]
    # A club of another sport, or from outside the league's country, is a
    # miss, never a fallback: the free key returns ONE search result, so an
    # ambiguous name (Rangers, Deportivo) can hand back only a namesake — and
    # its stadium.
    label = _SPORT_LABEL.get((sport or "").casefold())
    if label is not None:
        candidates = _of_kind(candidates, "strSport", (label,))
    countries = club_countries(country)
    if countries is not None:
        candidates = _of_kind(candidates, "strCountry", countries.names)

    return True, _best_match(candidates, name)


def _carries_name(team: dict, name: str) -> bool:
    """Whether a record's name, or one of its listed alternatives, is ``name``."""
    known = [_clean(team.get("strTeam"))]
    known += (_clean(team.get("strTeamAlternate")) or "").split(",")
    return normalize(name) in {normalize(value) for value in known}


def _of_kind(candidates: list[dict], field: str, accepted: tuple[str, ...]) -> list[dict]:
    """The candidates whose ``field`` is one of ``accepted``.

    Without any, the ones that leave the field blank: a hit that does not say
    isn't a mismatch, so it can still serve.
    """
    wanted = {normalize(value) for value in accepted}
    matches = [team for team in candidates if normalize(_clean(team.get(field))) in wanted]
    return matches or [team for team in candidates if not _clean(team.get(field))]


def _best_match(candidates: list[dict], name: str) -> dict | None:
    """Pick the candidate that best matches ``name`` and has a stadium.

    Prefers an exact (case-insensitive) name match, then the first
    candidate that actually carries a stadium name; falls back to the
    first candidate so a partial record (location only) can still be used.
    """
    folded = name.casefold()
    with_stadium = [team for team in candidates if _clean(team.get("strStadium"))]

    exact = [
        team
        for team in with_stadium
        if _clean(team.get("strTeam")) and _clean(team["strTeam"]).casefold() == folded
    ]
    if exact:
        return exact[0]
    if with_stadium:
        return with_stadium[0]
    return candidates[0] if candidates else None


async def _build_location(team: dict) -> tuple[TeamLocation | None, bool]:
    """Assemble a :class:`TeamLocation` from a search hit (+ venue lookup).

    The flag is ``False`` when the venue lookup got no answer (a rate-limited
    429, a timeout), so what it would have added is unknown rather than
    absent.  Its position is the one worth having: kept without it for the
    life of the process, a ground was searched for by name instead.

    The search result supplies the stadium name, location text and
    capacity; a follow-up ``lookupvenue.php`` (when the hit carries an
    ``idVenue``) adds the photo, the year opened and coordinates.  Returns
    ``None`` only when the team has no stadium name *and* no location text
    at all.

    ``venue`` is left ``None`` when neither the search hit nor the venue
    record names a stadium: the location text alone is an administrative
    area, not a venue (see :func:`_compose_venue`).  The facts that DID
    resolve — the area text, capacity, photo, and any coordinates the venue
    record carried — are still returned.
    """
    stadium = _clean(team.get("strStadium"))
    location = _clean(team.get("strLocation"))
    if stadium is None and location is None:
        return None, True

    capacity = _coerce_int(team.get("intStadiumCapacity"))
    image_url = _clean(team.get("strStadiumThumb"))
    opened: int | None = None
    lat: float | None = None
    lon: float | None = None

    answered, venue = await _lookup_venue(team.get("idVenue"))
    if venue is not None:
        capacity = capacity or _coerce_int(venue.get("intCapacity"))
        image_url = image_url or _clean(venue.get("strThumb")) or _clean(venue.get("strFanart1"))
        opened = _coerce_int(venue.get("intFormedYear"))
        location = location or _clean(venue.get("strLocation"))
        coords = _parse_map(_clean(venue.get("strMap")))
        if coords is not None:
            lat, lon = coords
        # A venue's name can be richer/more correct than the team's field.
        stadium = stadium or _clean(venue.get("strVenue"))

    venue_name = _compose_venue(stadium, location)
    built = TeamLocation(
        venue=venue_name,
        lat=lat,
        lon=lon,
        capacity=capacity,
        opened=opened,
        image_url=image_url,
        location=location,
        surface=None,
    )
    return built, answered


async def _lookup_venue(id_venue: object) -> tuple[bool, dict | None]:
    """Fetch ``lookupvenue.php`` for an ``idVenue``: ``(answered, venue)``.

    ``answered`` is ``False`` only when the request was refused or timed out;
    a record that does not exist, or cannot be read, is an answer.

    TheSportsDB encodes ``idVenue`` as a string and uses ``"0"``/``""`` for
    "no venue record", so those are treated as absent (no call made).
    """
    venue_id = _clean(str(id_venue)) if id_venue is not None else None
    if venue_id is None or venue_id == "0":
        return True, None
    payload = await _get_json("lookupvenue.php", {"id": venue_id})
    if payload is _NO_ANSWER:
        return False, None
    venues = payload.get("venues") if isinstance(payload, dict) else None
    if not isinstance(venues, list) or not venues or not isinstance(venues[0], dict):
        return True, None
    return True, venues[0]


def _compose_venue(stadium: str | None, location: str | None) -> str | None:
    """Build one geocodable venue string from the stadium + location text.

    "Stamford Bridge" + "Fulham, London" -> "Stamford Bridge, Fulham,
    London".  When the location adds nothing (absent, or the same string)
    the stadium name is used alone, mirroring the provider's
    ``_parse_team_location``.

    A record with NO stadium name yields ``None``, never the bare location.
    ``strLocation`` is free text and is often a county/region/city rather
    than an address ("Dorset, England", "Kyiv, Ukraine"); geocoding one of
    those returns the AREA'S CENTROID, which the pipeline then caches and
    plots as though it were a precise venue fix — a marker tens of km from
    the real ground that the map flies to just as confidently as a correct
    one.  The area text is still returned as
    :attr:`~app.models.domain.TeamLocation.location` (a true fact, shown in
    the panel as "Location"); it just never gets promoted to a venue, so
    the caller falls through to a venue name it can trust — the team's
    most-common stored home-game venue — or leaves the team unplotted,
    which is the honest answer.
    """
    if not stadium:
        return None
    if location and stadium.casefold() != location.casefold():
        return f"{stadium}, {location}"
    return stadium


def is_area_only_venue(venue: str | None, location: str | None) -> bool:
    """Whether a STORED venue name is really just its location text.

    The fingerprint of the pre-fix :func:`_compose_venue` fallback: with no
    stadium name it returned ``strLocation`` verbatim, so the cached row's
    venue and location are one and the same string and its coordinates are
    an area centroid dressed up as a venue fix.  The refresh jobs use this
    to spot such rows and re-resolve them, since they would otherwise be
    treated as permanently located and never revisited.

    Deliberately conservative: a row whose stadium name genuinely equals
    its location text also matches, and simply re-resolves to the very same
    venue on the next pass — one wasted lookup, no wrong pin.
    """
    if not venue or not location:
        return False
    return venue.strip().casefold() == location.strip().casefold()


def found_by_name(lat: float, lon: float) -> bool:
    """Whether saved coordinates came from a search for the ground's name.

    Nothing records it, but the numbers tell: the public map gives seven
    decimals, a record's own position is kept to five (:func:`_parse_map`).
    A record's position can be trusted; until :data:`MATCH_VERSION` 2 the
    search took any place with the name for the ground.
    """
    return (round(lat, 5), round(lon, 5)) != (lat, lon)


def saved_ground_stands(
    hit: TeamLocation | None, *, venue: str | None, location: str | None, capacity: int | None
) -> bool:
    """Whether a saved pin may stay when nothing better could be located.

    ``hit`` is today's settled answer for the team; ``venue``, ``location``
    and ``capacity`` are what was saved.  The pin stays when the answer is
    the same ground or at least the same place, or when it never came from
    TheSportsDB at all (a bare venue name, geocoded from the team's own
    fixtures, has neither a location nor a capacity).  Otherwise it was saved
    from a record the rules no longer accept: another club's.
    """
    if hit is None:
        return location is None and capacity is None
    if same_ground(hit.venue, venue):
        return True
    return location is not None and hit.location == location


# ---------------------------------------------------------------------------
# Coercion / parsing helpers (pure)
# ---------------------------------------------------------------------------

_clean = tsdb_client.clean_str


def _coerce_int(value: object) -> int | None:
    """Best-effort positive int from TheSportsDB's string-encoded numbers.

    A zero/negative (the free tier's "unknown" sentinel for capacity/year)
    is treated as missing.
    """
    if isinstance(value, bool):
        return None
    number: int | None = None
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        number = int(value)
    elif isinstance(value, str):
        text = value.strip().replace(",", "")
        if text:
            try:
                number = int(float(text))
            except ValueError:
                number = None
    if number is None or number <= 0:
        return None
    return number


# DMS map references look like ``51°28′54″N 0°11′28″W`` (TheSportsDB uses a
# variety of degree/minute/second glyphs and ASCII fallbacks).  Capture the
# numbers and the hemisphere letter for each of the two coordinates.
_DMS_RE = re.compile(
    r"(\d+(?:\.\d+)?)[°\s]+"  # degrees
    r"(?:(\d+(?:\.\d+)?)[′'`\s]+)?"  # minutes (optional)
    r"(?:(\d+(?:\.\d+)?)[″\"\s]*)?"  # seconds (optional)
    r"([NSEW])",
    re.IGNORECASE,
)


# The other way records write it: ``52.055, 1.144722``.
_DECIMAL_RE = re.compile(r"\s*(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)\s*")


def _parse_map(text: str | None) -> tuple[float, float] | None:
    """Parse a ``strMap`` string into ``(lat, lon)`` decimal degrees.

    Returns ``None`` when the string is absent or does not contain a
    latitude *and* a longitude as degrees/minutes/seconds or as two decimal
    numbers (some records carry an embeddable map URL instead, which the
    geocoder handles via the venue name).
    """
    if not text:
        return None
    decimal = _DECIMAL_RE.fullmatch(text)
    if decimal is not None:
        north, east = float(decimal[1]), float(decimal[2])
        if abs(north) > 90 or abs(east) > 180:
            return None
        return round(north, 5), round(east, 5)
    matches = _DMS_RE.findall(text)
    lat: float | None = None
    lon: float | None = None
    for degrees, minutes, seconds, hemi in matches:
        try:
            value = float(degrees)
            value += float(minutes) / 60.0 if minutes else 0.0
            value += float(seconds) / 3600.0 if seconds else 0.0
        except ValueError:
            continue
        hemi = hemi.upper()
        if hemi in ("S", "W"):
            value = -value
        if hemi in ("N", "S") and lat is None and -90.0 <= value <= 90.0:
            lat = value
        elif hemi in ("E", "W") and lon is None and -180.0 <= value <= 180.0:
            lon = value
    if lat is None or lon is None:
        return None
    return round(lat, 5), round(lon, 5)


# What ``_get_json`` returns when the request was refused or timed out, for a
# caller that has to tell that from an empty answer.
_NO_ANSWER = object()


async def _get_json(endpoint: str, params: dict[str, str]) -> object | None:
    """Fetch + JSON-decode one endpoint; ``None`` or ``_NO_ANSWER`` on failure.

    The free tier answers a rate-limited request with an HTML body (HTTP
    429) and an empty body for some misses, so JSON decoding is guarded;
    every failure is logged and returns ``None`` so the never-raise
    contract holds.
    """
    try:
        # max_retries=0 → FAIL-FAST like the photo lookup: stadium resolves
        # run inside batch refresh jobs, so a 429 skips the team (retried
        # next refresh, uncached) instead of sleeping out its Retry-After.
        response = await tsdb_client.paced_get(
            endpoint, params, max_retries=0, label="tsdb-stadiums"
        )
        response.raise_for_status()
        if not response.content or not response.text.strip():
            return None
        return response.json()
    except Exception as exc:
        logger.warning(
            "stadiums: lookup failed (%s params=%s) — returning None",
            endpoint,
            params,
            exc_info=True,
        )
        return _NO_ANSWER if isinstance(exc, TransientProviderError) else None
