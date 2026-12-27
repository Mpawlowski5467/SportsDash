"""Where a club's home games are played, by the name its fixtures use.

A fixture can call a ground something the stored venue does not hint at (a new
sponsor's "Ghelamco Arena" for "Planet Group Arena, Ghent"), or share its name
with a ground in another town ("AFAS Stadion" is in Alkmaar and in Mechelen).
The venue name alone cannot place such a game.  Who is at home can: a club's
own home fixtures say what they call its ground.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import domain
from app.models.orm import GameORM, LeagueORM, StadiumORM
from app.providers import espn_catalog
from app.services import repository, stadiums, venue_coords
from app.timeutil import ensure_utc


@dataclass(frozen=True)
class HomeGround:
    venue: str  # what the club's fixtures call it, as ``venue_coords.normalize`` has it
    coords: tuple[float, float]


# (league id, club name) -> its ground.
HomeGrounds = dict[tuple[str, str], HomeGround]


def fixtures_name_home(league: domain.League | LeagueORM) -> bool:
    """Whether a team's home fixtures are played at its own ground.

    Not in a national-team competition: a tournament's "home" side is at
    whichever host stadium the draw gave it.
    """
    catalog_league = espn_catalog.get_catalog_league(league.id)
    return catalog_league is None or not catalog_league.national


# Nations TheSportsDB has no stadium for.  Jordan's name finds a Formula 1 team
# there.  The United States have no home stadium at all (130 different ones up
# to 2026), so they stand at their national training centre, which is also why
# the positions are written down: the map still has that as a building site.
# Both are OpenStreetMap's, read 2026-12-27.
_NATION_GROUNDS = {
    "jordan": domain.TeamLocation(
        venue="Amman International Stadium, Amman, Jordan", lat=31.98515, lon=35.90275
    ),
    "united states": domain.TeamLocation(
        venue="Arthur M. Blank U.S. Soccer National Training Center, Fayetteville, Georgia",
        lat=33.50041,
        lon=-84.51397,
    ),
}


def nation_ground(league: domain.League | LeagueORM, team_name: str) -> domain.TeamLocation | None:
    """The home of a nation no source has a ground for; ``None`` for a club."""
    return None if fixtures_name_home(league) else _NATION_GROUNDS.get(team_name.casefold())


async def load(session: AsyncSession) -> HomeGrounds:
    """The ground of every located club of the leagues followed in whole.

    A club is in it when one venue name is on more of its stored home fixtures
    than any other, and on at least two.  That leaves out the one-off home
    game somewhere else (an outdoor game, a neutral ground), which must not be
    placed at the club's own.  A pin the fixtures contradict counts only once
    the stadium sweep has asked about it under the current matching rules:
    until then it may be a namesake's ground.
    """
    leagues = [
        league
        for league in await repository.list_follow_all_leagues(session)
        if fixtures_name_home(league)
    ]
    if not leagues:
        return {}
    checked_since = await repository.matching_rules_since(
        session, stadiums.MATCH_META_KEY, stadiums.MATCH_VERSION
    )
    pins: defaultdict[tuple[str, str], list[StadiumORM]] = defaultdict(list)
    for row in await repository.list_located_stadiums(session):
        pins[row.key.rpartition(":")[0], _name_key(row.team_name)].append(row)
    tallies: defaultdict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for league_id, name, venue, count in await repository.home_venue_tallies(
        session, [league.id for league in leagues]
    ):
        tallies[league_id, _name_key(name)][venue] += count

    grounds: HomeGrounds = {}
    id_space = {
        league.id: repository.stadium_key(league, "").rpartition(":")[0] for league in leagues
    }
    for (league_id, name), counts in tallies.items():
        found = pins.get((id_space[league_id], name), [])
        usual = _usual(counts)
        if len(found) != 1 or usual is None:
            continue  # two clubs of one name: the fixture does not say which
        pin = found[0]
        if venue_coords.contradicted(pin.venue, [usual]) and (
            checked_since is None or ensure_utc(pin.fetched_at) < checked_since
        ):
            continue
        grounds[league_id, name] = HomeGround(venue_coords.normalize(usual), (pin.lat, pin.lon))
    return grounds


def locate(grounds: HomeGrounds, game: GameORM) -> tuple[float, float] | None:
    """The home club's ground, when that is where the game is; else ``None``."""
    ground = grounds.get((game.league_id, _name_key(game.home_name)))
    if ground is None or ground.venue != venue_coords.normalize(game.venue):
        return None
    return ground.coords


def _usual(counts: Counter[str]) -> str | None:
    """The venue named more often than any other, and at least twice."""
    (venue, top), *others = counts.most_common(2)
    return venue if top >= 2 and all(count < top for _, count in others) else None


def _name_key(name: str | None) -> str:
    return (name or "").strip().casefold()
