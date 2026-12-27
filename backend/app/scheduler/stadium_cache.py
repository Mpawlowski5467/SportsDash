"""Whole-competition stadium cache for the map view: active follow_all fields' stadiums plus upcoming-game venue geocoding.

Split out of the original single-file jobs.py; see jobs.py (the facade).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta


from app.config import get_settings
from app.db import session_scope
from app.models import domain
from app.models.orm import StadiumORM
from app.providers import espn_catalog, espn_history
from app.services import (
    geocode,
    home_grounds,
    repository,
    stadiums,
    venue_coords,
    wc_venues,
)
from app.services.club_countries import club_countries
from app.services.home_grounds import fixtures_name_home
from app.timeutil import ensure_utc, utcnow

from app.scheduler.common import (
    _COMPETITION_ACTIVE_AFTER,
    _COMPETITION_ACTIVE_BEFORE,
    _COMPETITION_RESOLVE_DELAY_SECONDS,
    _COMPETITION_THROTTLED_DELAY_SECONDS,
    _GAME_VENUE_LOOKAHEAD_DAYS,
    _STADIUM_MISS_RETRY,
    _TSDB_MAX_PAUSES,
    _TSDB_RATE_LIMIT_PAUSE_SECONDS,
    _competition_stadiums_lock,
    _league_from_row,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------


def _competition_active_window(now=None) -> tuple[datetime, datetime]:
    """The near window a ``follow_all`` league must have a game in to be active."""
    now = now or utcnow()
    return now - _COMPETITION_ACTIVE_BEFORE, now + _COMPETITION_ACTIVE_AFTER


async def active_follow_all_leagues() -> list[domain.League]:
    """Snapshot the ``follow_all`` leagues that are currently ACTIVE.

    A whole-competition follow is active while it has at least one stored
    game in the near window (so the World Cup plots its nations during the
    tournament and drops them once it ends).  Returned as detached domain
    objects so callers can resolve providers/catalog teams without holding
    the session open.  Never raises — an invalid stored row is skipped.
    """
    start, end = _competition_active_window()
    active: list[domain.League] = []
    async with session_scope() as session:
        rows = await repository.list_follow_all_leagues(session)
        for row in rows:
            try:
                if await repository.league_has_games_in_window(session, row.id, start, end):
                    active.append(_league_from_row(row))
            except Exception:
                logger.exception("active_follow_all_leagues: bad league row %r — skipping", row.id)
    return active


async def all_follow_all_leagues() -> list[domain.League]:
    """Snapshot EVERY ``follow_all`` league, in or out of season.

    The stadium pre-resolve uses this rather than
    :func:`active_follow_all_leagues` so an off-season competition's home
    grounds are resolved and cached too — the map plots a ``follow_all``
    league's whole field whether or not it has a near-window fixture, so the
    cache must be warmed regardless of activity.  Returned as detached domain
    objects; never raises — an invalid stored row is skipped.
    """
    leagues: list[domain.League] = []
    async with session_scope() as session:
        rows = await repository.list_follow_all_leagues(session)
    for row in rows:
        try:
            leagues.append(_league_from_row(row))
        except Exception:
            logger.exception("all_follow_all_leagues: bad league row %r — skipping", row.id)
    return leagues


async def geocode_club_venue(venue: str, country: str | None) -> tuple[float, float] | None:
    """Geocode a club's ground inside its league's country, when that is known."""
    countries = club_countries(country)
    return await geocode.geocode_venue(venue, countries=countries.iso_codes if countries else ())


async def geocode_club_ground(
    venue: str, country: str | None, own_venues: list[str]
) -> tuple[float, float] | None:
    """Geocode ``venue``, then the club's own name for the same ground.

    The map does not know every name a record gives: "Falkirk Community
    Stadium, Falkirk" finds nothing, and the fixtures' "Falkirk Stadium" alone
    finds nothing either, but with the record's town it does.  A name in
    ``own_venues`` that is not the ``same_ground`` is not tried: it is another
    place, not another name.
    """
    coords = await geocode_club_venue(venue, country)
    if coords is not None:
        return coords
    town = venue.partition(",")[2].strip()
    for own_venue in own_venues:
        if not venue_coords.same_ground(own_venue, venue) or (
            venue_coords.ground_name(own_venue) == venue_coords.ground_name(venue)
        ):
            continue
        name = f"{own_venue}, {town}" if town and "," not in own_venue else own_venue
        coords = await geocode_club_venue(name, country)
        if coords is not None:
            return coords
    return None


# Two names located this close are one ground: a sponsor's name and the old one
# land within 0.2 km of each other, a club's second team 0.7 km away.
_SAME_GROUND_KM = 0.5
# A record under the club's own name is right about the town.  When its ground
# and the fixtures' are farther apart than this, the geocoder has found another
# town's ground of that name ("Beira-Rio" is not only in Porto Alegre).
_SAME_TOWN_KM = 25.0


async def lookup_club_ground(
    team_name: str, *, sport: str, country: str | None, own_venues: list[str]
) -> domain.TeamLocation | None:
    """TheSportsDB's record of a club's ground, checked against the club's own.

    ``own_venues`` is where the club is known to play: the provider's venue,
    or the one its stored home fixtures name (each of them, on a tie).  The
    search is loose and returns one result, which can be the club's reserve or
    women's side or a different club, sometimes one of the very same name.  So
    when it names none of them, its ground and the first of them are located,
    and unless they turn out to be one place the record is dropped, capacity
    and photo included, and the club's own venue is used.  A record that
    cannot be judged (nothing known to compare with, or a venue that cannot be
    located) is returned as it is.
    """
    hit = await stadiums.lookup_stadium(team_name, sport=sport, country=country)
    if (
        hit is None
        or hit.venue is None
        or not own_venues
        or any(venue_coords.same_ground(hit.venue, venue) for venue in own_venues)
    ):
        return hit
    own_venue = own_venues[0]
    own = await geocode_club_venue(own_venue, country)
    if own is None:
        return hit
    theirs: tuple[float, float] | None
    if hit.lat is not None and hit.lon is not None:
        theirs = (hit.lat, hit.lon)
    else:
        theirs = await geocode_club_venue(hit.venue, country)
    if theirs is not None:
        apart = venue_coords.km_between(own, theirs)
        by_name = stadiums.matched_by_name(team_name, sport=sport, country=country)
        if apart <= _SAME_GROUND_KM or (by_name and apart > _SAME_TOWN_KM):
            return replace(hit, lat=theirs[0], lon=theirs[1])
    logger.info(
        "stadiums: the record found for %s is at %r, but it plays at %r — using that",
        team_name,
        hit.venue,
        own_venue,
    )
    return domain.TeamLocation(venue=own_venue, lat=own[0], lon=own[1])


async def _resolve_competition_stadium(
    league: domain.League, team: espn_catalog.CatalogTeam
) -> domain.TeamLocation | None:
    """Resolve one competition team's home stadium by name (+ facts + coords).

    This is the name-keyed twin of :func:`_resolve_team_location`:
    TheSportsDB enrichment by team name (``stadiums.lookup_stadium`` —
    venue + capacity + photo and often coordinates), then the side's own
    stored home fixtures when that yields no venue, then a geocode of
    whichever venue name came back, or of the fixtures' name for that same
    ground (:func:`geocode_club_ground`).  Returns ``None`` when nothing usable
    resolves; the caller caches that as a miss, retried only after a
    cool-down, so it isn't re-attempted hot.  Never raises — every step is
    guarded.

    The enrichment yields nothing in two different cases, and this function
    treats them alike: TheSportsDB has no such team, or TheSportsDB could not
    be asked (a 429, a timeout).  Either way the stored fixtures are tried
    next.  The sweep therefore asks first (:func:`_tsdb_answered`) and waits
    before calling this for a team TheSportsDB would not answer for, so
    that the fallback — whose pin is permanent and carries no capacity or
    photo — is not taken at the first refusal of a rate-limited provider.

    A competition team has no ``TeamORM`` row, so the id-keyed
    ``most_common_home_venues`` used by followed teams cannot see it — hence
    the by-name query, which is the whole reason these sides used to drop
    off the map instead of falling back like everyone else.

    A club with no home game stored either, as in a winter break, is asked
    about at ESPN, whose schedule has the whole season: AC Horsens' record
    has no position and names the ground by a former sponsor.  Only when
    nothing else placed it, and only once TheSportsDB has answered, for the
    same reason as above.

    A team TheSportsDB knows only by region ("Kyiv, Ukraine") resolves to no
    venue name at all — the enrichment refuses to pass a coarse area off as a
    venue (see :func:`app.services.stadiums._compose_venue`) — so it lands
    here as a miss and stays off the map rather than pinning at the region's
    centroid.
    """
    # Where its own home fixtures say it plays: the check on the record found,
    # and the fallback without one — the same a followed team gets, reached by
    # name because there is no team id to key on.
    # Not for a nation, whose "home" game at a tournament is at a host's
    # stadium: that is how Portugal came to be saved in Houston.
    own_venues: list[str] = []
    try:
        if fixtures_name_home(league):
            async with session_scope() as session:
                own_venues = await repository.most_common_home_venues_by_name(
                    session, league.id, team.name
                )
    except Exception:
        logger.exception(
            "refresh_competition_stadiums: stored-venue lookup failed for %s — continuing",
            team.name,
        )

    located = await _locate_competition_team(league, team, own_venues)
    if (
        located is not None
        or own_venues
        or league.provider != "espn"
        or not fixtures_name_home(league)
        or not stadiums.lookup_settled(
            team.name,
            sport=league.sport.value,
            country=espn_catalog.league_country_code(league),
        )
    ):
        return located
    try:
        own_venues = await espn_history.fetch_home_venues(
            league,
            domain.Team(
                id=f"espn:{team.provider_key}",
                league_id=league.id,
                name=team.name,
                abbreviation=team.abbreviation,
                provider_key=team.provider_key,
            ),
        )
    except Exception:
        logger.exception(
            "refresh_competition_stadiums: season lookup failed for %s — skipping", team.name
        )
        return None
    return await _locate_competition_team(league, team, own_venues) if own_venues else None


async def _locate_competition_team(
    league: domain.League, team: espn_catalog.CatalogTeam, own_venues: list[str]
) -> domain.TeamLocation | None:
    """The record and the geocoder's part of :func:`_resolve_competition_stadium`."""
    country = espn_catalog.league_country_code(league)
    enrichment: domain.TeamLocation | None = None
    try:
        enrichment = await lookup_club_ground(
            team.name,
            sport=league.sport.value,
            country=country,
            own_venues=own_venues,
        )
    except Exception:
        logger.exception(
            "refresh_competition_stadiums: enrichment failed for %s — continuing",
            team.name,
        )

    if enrichment is not None and enrichment.lat is not None and enrichment.lon is not None:
        return enrichment

    venue = enrichment.venue if enrichment is not None else None
    if not venue and own_venues:
        venue = own_venues[0]
    if not venue:
        return home_grounds.nation_ground(league, team.name)

    try:
        coords = await geocode_club_ground(venue, country, own_venues)
    except Exception:
        logger.exception("refresh_competition_stadiums: geocode failed for %r — skipping", venue)
        return None
    if coords is None:
        return None
    lat, lon = coords
    if enrichment is None:
        return domain.TeamLocation(venue=venue, lat=lat, lon=lon)
    return replace(enrichment, venue=venue, lat=lat, lon=lon)


async def _tsdb_answered(league: domain.League, team: espn_catalog.CatalogTeam) -> bool:
    """Ask TheSportsDB about one team's ground and say whether it ANSWERED.

    An answer is a hit or a definitive miss.  ``stadiums`` keeps either for
    the life of the process, so the :func:`_resolve_competition_stadium` that
    follows reads it back without a second request.  ``False`` is the other
    kind of nothing — a rate-limited 429, a timeout.  Nothing was learned
    about the team and nothing was kept, so the resolve that follows sends
    the request again.  Never raises.
    """
    sport = league.sport.value
    country = espn_catalog.league_country_code(league)
    try:
        await stadiums.lookup_stadium(team.name, sport=sport, country=country)
    except Exception:
        logger.exception(
            "refresh_competition_stadiums: enrichment failed for %s — continuing",
            team.name,
        )
    return stadiums.lookup_settled(team.name, sport=sport, country=country)


async def _waited_out(
    league: domain.League, team: espn_catalog.CatalogTeam, stopping: Callable[[], bool]
) -> bool | None:
    """Wait for TheSportsDB to answer for a team it has just refused.

    Its free key shuts for about two minutes at a time, so it is asked again
    after each of up to ``_TSDB_MAX_PAUSES`` pauses.  ``True`` with the answer
    in the lookup cache, ``False`` when it never came, ``None`` when told to
    stop: a pause is the longest wait in the sweep, so it is where a save most
    often lands.  Call it with no session open.
    """
    logger.info(
        "refresh_competition_stadiums: TheSportsDB is rate limiting (no answer for %s) — "
        "asking again every %.0fs, up to %d times",
        team.name,
        _TSDB_RATE_LIMIT_PAUSE_SECONDS,
        _TSDB_MAX_PAUSES,
    )
    for _ in range(_TSDB_MAX_PAUSES):
        await asyncio.sleep(_TSDB_RATE_LIMIT_PAUSE_SECONDS)
        if stopping():
            return None
        if await _tsdb_answered(league, team):
            return True
    return False


@dataclass(frozen=True)
class StadiumPin:
    """A saved ground, as the re-check of either job looks at it."""

    venue: str | None
    lat: float
    lon: float
    capacity: int | None
    location: str | None

    @property
    def found_by_name(self) -> bool:
        return stadiums.found_by_name(self.lat, self.lon)

    @property
    def from_a_fixture(self) -> bool:
        """Whether the venue is a fixture's, and no record of the team's."""
        return self.location is None and self.capacity is None


async def still_found_there(pin: StadiumPin, country: str | None) -> bool:
    """Whether a search for a saved ground's name still ends where its pin is."""
    found = await geocode_club_venue(pin.venue or "", country)
    return (
        found is not None and venue_coords.km_between(found, (pin.lat, pin.lon)) <= _SAME_GROUND_KM
    )


async def pin_stands(
    pin: StadiumPin,
    location: domain.TeamLocation | None,
    hit: domain.TeamLocation | None,
    league: domain.League,
) -> bool:
    """Whether a doubtful pin stays, given what the team resolves to today.

    ``hit`` is TheSportsDB's answer, on which ``location`` rests.  A pin a
    record gave stays where the same ground is found again: its own
    coordinates beat ones geocoded anew.  One found by name gives way to any
    location, and without one has to be found there still.  A nation's pin
    from a fixture never stays: it is at a tournament host's stadium.
    """
    if pin.from_a_fixture and not fixtures_name_home(league):
        return False
    if location is not None and location.lat is not None:
        return not pin.found_by_name and (
            venue_coords.ground_name(location.venue) == venue_coords.ground_name(pin.venue)
        )
    return stadiums.saved_ground_stands(
        hit, venue=pin.venue, location=pin.location, capacity=pin.capacity
    ) and (
        not pin.found_by_name
        or await still_found_there(pin, espn_catalog.league_country_code(league))
    )


async def _doubtful_ground(
    league: domain.League, team: espn_catalog.CatalogTeam, matched_since: datetime
) -> tuple[StadiumORM, StadiumPin, bool] | None:
    """The team's saved row and pin, if they need asking about again.

    That is a pin saved under older matching rules while the team's own home
    fixtures name another ground — the flag, and a doubt, not a verdict: a
    new sponsor's name looks the same as a namesake's ground — or one that
    came from a search for the ground's name, which older rules let end at a
    street, a town or a demolished ground.  A nation's fixtures say nothing,
    so its flag is a pin taken from one of them: a bare venue, without the
    town or the capacity a record has.
    """
    async with session_scope() as session:
        cached = await repository.find_team_stadium(session, league, team.provider_key, team.name)
        if (
            cached is None
            or cached.lat is None
            or cached.lon is None
            or ensure_utc(cached.fetched_at) >= matched_since
        ):
            return None
        own_venues = (
            await repository.most_common_home_venues_by_name(session, league.id, team.name)
            if fixtures_name_home(league)
            else []
        )
    pin = StadiumPin(
        venue=cached.venue,
        lat=cached.lat,
        lon=cached.lon,
        capacity=cached.capacity,
        location=cached.location,
    )
    contradicted = (
        venue_coords.contradicted(pin.venue, own_venues)
        if fixtures_name_home(league)
        else pin.from_a_fixture
    )
    return (cached, pin, contradicted) if contradicted or pin.found_by_name else None


def _saved_location(cached: StadiumORM) -> domain.TeamLocation:
    return domain.TeamLocation(
        venue=cached.venue,
        lat=cached.lat,
        lon=cached.lon,
        capacity=cached.capacity,
        opened=cached.opened,
        image_url=cached.image_url,
        location=cached.location,
        surface=cached.surface,
    )


async def _recheck_saved_ground(
    league: domain.League, team: espn_catalog.CatalogTeam, cached: StadiumORM, pin: StadiumPin
) -> domain.TeamLocation | None:
    """What should stand where a doubtful pin is; its own facts when it is right.

    Called once TheSportsDB has answered for the team.  ``None`` takes the
    pin off the map.
    """
    country = espn_catalog.league_country_code(league)
    location = await _resolve_competition_stadium(league, team)
    # Settled, so this reads the lookup cache.
    hit = await stadiums.lookup_stadium(team.name, sport=league.sport.value, country=country)
    if await pin_stands(pin, location, hit, league):
        return _saved_location(cached)
    logger.info(
        "refresh_competition_stadiums: %s was pinned at %r — moved to %r",
        team.name,
        pin.venue,
        location.venue if location else None,
    )
    return location


async def _store_stadium(
    key: str, team: espn_catalog.CatalogTeam, location: domain.TeamLocation | None
) -> None:
    """Cache one team's ground, or a miss."""
    async with session_scope() as session:
        await repository.upsert_stadium(
            session,
            key,
            team.name,
            venue=location.venue if location else None,
            lat=location.lat if location else None,
            lon=location.lon if location else None,
            capacity=location.capacity if location else None,
            opened=location.opened if location else None,
            image_url=location.image_url if location else None,
            location=location.location if location else None,
            surface=location.surface if location else None,
            resolved=True,
        )


async def _recheck_saved_grounds(
    fields: list[tuple[domain.League, list[espn_catalog.CatalogTeam], datetime]],
    stopping: Callable[[], bool],
) -> None:
    """Ask again about pins that older matching rules may have put wrong.

    Each league comes with its teams and with when the rules in force for
    them first ran here.  A resolved coordinate is otherwise permanent, so a
    club once matched to a namesake would stay at the namesake's ground for
    good.  Each doubtful pin is asked about once: whatever is stored, the same
    facts included, carries today's date and is not doubted again.  A pin its
    own fixtures agree with needs no more than the search it came from, if
    that still ends there; TheSportsDB is only asked about the others.

    Nothing here is urgent — every one of these teams is on the map — so it
    runs at the slow pace throughout and waits a refusal out.  A pin
    TheSportsDB still gives no answer about is left alone, with the rest, for
    a later sweep, and so is one the geocoder could not be asked about.
    """
    checked = 0
    for league, teams, matched_since in fields:
        country = espn_catalog.league_country_code(league)
        for team in teams:
            if stopping():
                return
            key = repository.stadium_key(league, team.provider_key)
            try:
                doubtful = await _doubtful_ground(league, team, matched_since)
                if doubtful is None:
                    continue
                cached, pin, contradicted = doubtful
                if not contradicted and await still_found_there(pin, country):
                    await _store_stadium(key, team, _saved_location(cached))
                    checked += 1
                    continue  # the geocoder keeps its own pace
                if not await _tsdb_answered(league, team):
                    answered = await _waited_out(league, team, stopping)
                    if answered is None:
                        return
                    if not answered:
                        logger.info(
                            "refresh_competition_stadiums: TheSportsDB gave no answer for %s — "
                            "leaving the saved grounds still to check to a later sweep",
                            team.name,
                        )
                        return
                unanswered = geocode.unanswered()
                location = await _recheck_saved_ground(league, team, cached, pin)
                if geocode.unanswered() != unanswered:
                    logger.info(
                        "refresh_competition_stadiums: the geocoder gave no answer for %s — "
                        "leaving its pin to a later sweep",
                        team.name,
                    )
                else:
                    await _store_stadium(key, team, location)
                    checked += 1
            except Exception:
                logger.exception(
                    "refresh_competition_stadiums: re-check failed for %s — skipping", team.name
                )
            await asyncio.sleep(_COMPETITION_THROTTLED_DELAY_SECONDS)
    if checked:
        logger.info("refresh_competition_stadiums: re-checked %d saved ground(s)", checked)


async def refresh_competition_stadiums(should_stop: Callable[[], bool] | None = None) -> None:
    """Pre-resolve every ``follow_all`` competition's teams into the stadium cache.

    For each whole-competition follow — in or out of season — enumerate the
    catalog teams (``espn_catalog.get_league_teams``) and resolve any not
    already cached (under ``repository.stadium_key``) through the Phase 11
    enrichment/geocode pipeline, caching the result — coordinates *or* a
    miss — in ``StadiumORM``.  This keeps ``GET /api/map`` fast:
    the request reads resolved stadiums straight from the cache instead of
    geocoding a 48-nation field inline.  Off-season leagues are resolved too
    so the map can plot their whole field at home grounds the moment it's
    asked — not only while a tournament is running.

    A row an older build cached under the league-blind key is adopted rather
    than looked up again — copied to the team's own key when its name proves
    it is that team's (``repository.find_team_stadium``) — so an upgrade
    spends lookups only on the teams whose old row was really another
    team's.  Each league's summary line says how many were adopted and how
    many went through a fresh lookup.

    A miss row is what stops the map asking: it kicks this sweep only for
    a team with NO row, and a miss is retried only once it is older than
    ``_STADIUM_MISS_RETRY``.  So a miss must not be written lightly.  A team
    TheSportsDB has no record of is a miss at once.  A team TheSportsDB
    would not answer for (a 429, a timeout) is not: the sweep waits the
    refusal out (:func:`_waited_out`), holding no database session, and then
    resolves the team.  If the answer never comes, what the resolve gets is
    recorded as before, a miss included, and the pass stops waiting
    altogether.

    Rate-limited (a short pause between resolves, since each may hit
    TheSportsDB + Nominatim; a longer one for the rest of the pass once
    TheSportsDB has refused a lookup) and never-raises: per-league and
    per-team failures are isolated so one bad source can't abort the rest,
    and the job itself swallows anything unexpected (the daily cron + the
    startup kick both rely on that).

    Single-flight: if a sweep is already running (another caller — startup,
    cron, or the map kick), this returns immediately rather than racing it on
    the shared stadium cache.

    ``should_stop`` lets a caller with something more urgent to do cut the
    sweep short.  ``daily_refresh`` passes its supersede check: a long sweep
    is minutes of pacing sleeps (tens of minutes once throttled), and the
    pass a save in the setup wizard asks for cannot start until this stage
    returns.  It is asked before each league, before each team and after a
    rate-limit pause, so the sweep leaves within one team of being told to.
    The rows already written stay, and the next sweep takes up from the
    first team without one.  The map kick passes nothing and always runs to
    the end.
    """
    if _competition_stadiums_lock.locked():
        logger.debug("refresh_competition_stadiums: a sweep is already running — skipping")
        return
    async with _competition_stadiums_lock:
        await _refresh_competition_stadiums(should_stop)


async def _refresh_competition_stadiums(should_stop: Callable[[], bool] | None = None) -> None:
    """Body of :func:`refresh_competition_stadiums`, run under its lock."""

    def stopping() -> bool:
        if should_stop is None or not should_stop():
            return False
        # Logged once: every caller returns on True.  The wording is
        # daily_refresh's reason, the only caller that hands a check in.
        logger.info(
            "refresh_competition_stadiums: the followed set changed — leaving the "
            "rest of the sweep to the next pass"
        )
        return True

    try:
        leagues = await all_follow_all_leagues()
        if not leagues:
            return

        # Both last for the whole pass, across leagues: what TheSportsDB limits
        # is this process's requests, whichever competition they are for.
        throttled = False  # it has refused a lookup: resolve at the slow pace
        waiting = True  # it has not kept a team waiting for nothing yet

        async with session_scope() as session:
            clubs_since = await repository.start_matching_rules(
                session, stadiums.MATCH_META_KEY, stadiums.MATCH_VERSION
            )
            nations_since = await repository.start_matching_rules(
                session, stadiums.NATION_MATCH_META_KEY, stadiums.NATION_MATCH_VERSION
            )

        fields: list[tuple[domain.League, list[espn_catalog.CatalogTeam], datetime]] = []
        for league in leagues:
            if stopping():
                return
            try:
                catalog_league = espn_catalog.get_catalog_league(league.id)
                if catalog_league is None:
                    # A follow_all league not in the catalog (e.g. a test or
                    # legacy id) — nothing to enumerate; skip quietly.
                    continue
                teams = await espn_catalog.get_league_teams(catalog_league)
            except Exception:
                logger.exception(
                    "refresh_competition_stadiums: could not list teams for %r — skipping",
                    league.id,
                )
                continue

            since = clubs_since if fixtures_name_home(league) else nations_since
            fields.append((league, teams, since))
            resolved = 0
            adopted = 0
            looked_up = 0
            for team in teams:
                if stopping():
                    return
                key = repository.stadium_key(league, team.provider_key)
                try:
                    async with session_scope() as session:
                        # Read first only so the league's summary line can
                        # tell a legacy row adopted on this pass from one
                        # already cached under the team's own key.
                        was_cached = await repository.get_stadium(session, key) is not None
                        cached = await repository.find_team_stadium(
                            session, league, team.provider_key, team.name, adopt=True
                        )
                    if cached is not None and not was_cached:
                        adopted += 1
                    # A cached row whose "venue" is only its location text was
                    # pinned at the CENTRE of a region rather than at a ground
                    # (a marker tens of km out, drawn as confidently as a
                    # correct one).  It has to be re-resolved despite both
                    # skips below — a real venue then replaces it, or a miss
                    # drops it off the map, which is the honest answer.
                    area_only = cached is not None and stadiums.is_area_only_venue(
                        cached.venue, cached.location
                    )
                    if area_only:
                        logger.info(
                            "refresh_competition_stadiums: %s (%s) was pinned at the "
                            "centroid of %r — re-resolving",
                            team.name,
                            key,
                            cached.location,
                        )
                    if cached is not None and cached.lat is not None and not area_only:
                        # Already located — a resolved coordinate is permanent
                        # (:func:`_recheck_saved_grounds` is the one exception).
                        continue
                    if (
                        cached is not None
                        and cached.resolved
                        and cached.fetched_at is not None
                        and not area_only
                        and utcnow() - ensure_utc(cached.fetched_at) < _STADIUM_MISS_RETRY
                    ):
                        # Missed recently.  Not necessarily a real "no
                        # stadium" — TheSportsDB never answering is recorded
                        # the same way — so it is retried rather than kept
                        # for good, but only after the cool-down.
                        continue

                    looked_up += 1
                    if waiting and not await _tsdb_answered(league, team):
                        # No answer, which is most often the rate limit a
                        # long sweep talks itself into.  Resolving on would
                        # record a miss — or pin the team for good from a
                        # geocoded fixture venue, without capacity or photo —
                        # for a team nothing was learned about.  So slow down
                        # for the rest of the pass and wait the limit out.
                        # Nothing has been written for this team, so the next
                        # sweep asks about it afresh when told to stop here.
                        throttled = True
                        answered = await _waited_out(league, team, stopping)
                        if answered is None:
                            return
                        if not answered:
                            waiting = False
                            logger.info(
                                "refresh_competition_stadiums: TheSportsDB still gave no "
                                "answer for %s — not waiting on it again this pass",
                                team.name,
                            )
                    # Whatever this gets is recorded, a miss included: the row
                    # is what stops the map kicking a sweep on every poll.
                    location = await _resolve_competition_stadium(league, team)
                    await _store_stadium(key, team, location)
                    if location is not None and location.lat is not None:
                        resolved += 1
                except Exception:
                    logger.exception(
                        "refresh_competition_stadiums: failed resolving %s (%s) — skipping",
                        team.name,
                        key,
                    )
                # Pace external calls regardless of outcome.
                await asyncio.sleep(
                    _COMPETITION_THROTTLED_DELAY_SECONDS
                    if throttled
                    else _COMPETITION_RESOLVE_DELAY_SECONDS
                )

            logger.info(
                "refresh_competition_stadiums: %s — %d/%d team stadium(s) located "
                "(%d adopted from legacy rows, %d resolved fresh)",
                league.id,
                resolved,
                len(teams),
                adopted,
                looked_up,
            )

        # Last, so a team missing from the map never waits behind one that is
        # already on it.
        await _recheck_saved_grounds(fields, stopping)
    except Exception:
        logger.exception("refresh_competition_stadiums failed")


async def refresh_game_venue_coords() -> None:
    """Geocode + cache upcoming-game venue names the map can't resolve in-memory.

    The map's "upcoming games" mode resolves most venues for free — the World
    Cup host table, a followed team's own coordinates, or the name index built
    from located teams/stadiums.  A followed team's *away* game can still sit
    at a ground we've never located; this pre-geocodes those venue names
    (paced by the geocoder's own ≤1 req/s limit) and caches the coordinates —
    or a miss — in Redis (:mod:`app.services.venue_coords`) so the request
    never geocodes inline.

    No-op without Redis (this cache is Redis-only, so every write to it is a
    no-op and there's nothing to warm).  Never raises: the daily cron and the
    on-demand kick rely on it.
    """
    if not get_settings().redis_url:
        # The venue-coords cache is Redis-backed, so without Redis every write
        # below is discarded — geocoding here would spend Nominatim budget
        # (≤1 req/s) warming a cache nothing can read back.
        return
    try:
        now = utcnow()
        end = now + timedelta(days=_GAME_VENUE_LOOKAHEAD_DAYS)
        async with session_scope() as session:
            league_ids = await repository.map_relevant_league_ids(session)
            if not league_ids:
                return
            games = await repository.upcoming_games_for_leagues(session, league_ids, now, end)
            index = venue_coords.build_index(
                await repository.list_teams_with_location(session),
                await repository.list_located_stadiums(session),
            )
            grounds = await home_grounds.load(session)

        # Distinct venue names not already resolvable in-memory or cached.
        pending: list[str] = []
        seen: set[str] = set()
        for game in games:
            venue = game.venue
            norm = venue_coords.normalize(venue)
            if not norm or norm in seen or home_grounds.locate(grounds, game) is not None:
                continue
            seen.add(norm)
            if wc_venues.resolve(venue) is not None or norm in index:
                continue
            if await venue_coords.has_entry(venue):
                continue
            pending.append(venue)

        for venue in pending:
            coords = await geocode.geocode_venue(venue)
            await venue_coords.set_coords(venue, coords)
        if pending:
            logger.info("refresh_game_venue_coords: geocoded %d game venue(s)", len(pending))
    except Exception:
        logger.exception("refresh_game_venue_coords failed")
