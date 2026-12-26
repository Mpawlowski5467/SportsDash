"""Placing a game at its home club's ground, whatever the fixture calls it.

The Mac app has no Redis, so a game whose venue name matches no stored ground
is simply missing from the map.  These run against a real database, because
the rule is about what the stored fixtures say.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.orm import GameORM, LeagueORM, StadiumORM
from app.services import home_grounds, repository, stadiums
from app.timeutil import utcnow
from tests.db_engine import create_test_schema, make_test_engine

ROVERS = "Harbour Rovers"
PIN = (56.4747, -2.9736)
ELSEWHERE = (51.0371, 4.4864)
BEFORE_THE_RULES = datetime(2026, 6, 21, tzinfo=timezone.utc)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = make_test_engine()
    await create_test_schema(engine)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _follow(session: AsyncSession, *league_ids: str) -> None:
    for league_id in league_ids:
        session.add(
            LeagueORM(
                id=league_id,
                sport="hockey" if league_id == "nhl" else "soccer",
                name=league_id,
                provider="espn",
                provider_key=league_id,
                follow_all=True,
            )
        )
    await session.flush()


def _pin(
    session: AsyncSession,
    key: str,
    team: str,
    venue: str,
    coords: tuple[float, float] = PIN,
    fetched_at: datetime | None = None,
) -> None:
    session.add(
        StadiumORM(
            key=key,
            team_name=team,
            venue=venue,
            lat=coords[0],
            lon=coords[1],
            resolved=True,
            fetched_at=fetched_at or utcnow() + timedelta(minutes=1),
        )
    )


def _game(league_id: str, home: str, venue: str | None, number: int = 0) -> GameORM:
    return GameORM(
        id=f"espn:{league_id}-{home}-{venue}-{number}",
        league_id=league_id,
        home_team_id=None,
        away_team_id=None,
        home_name=home,
        away_name="Visitors",
        start_time=utcnow() + timedelta(days=1 + number),
        venue=venue,
        phase="scheduled",
    )


async def _placed(session: AsyncSession, *games: GameORM) -> list[tuple[float, float] | None]:
    await repository.start_matching_rules(session, stadiums.MATCH_META_KEY, stadiums.MATCH_VERSION)
    await session.flush()
    grounds = await home_grounds.load(session)
    return [home_grounds.locate(grounds, game) for game in games]


def _home_games(
    session: AsyncSession, league_id: str, home: str, venue: str, count: int
) -> list[GameORM]:
    games = [_game(league_id, home, venue, number) for number in range(count)]
    session.add_all(games)
    return games


async def test_a_new_sponsors_name_is_the_clubs_own_ground(session: AsyncSession) -> None:
    """The live fault: Gent's "Ghelamco Arena" is stored as "Planet Group Arena"."""
    await _follow(session, "epl")
    _pin(session, "espn:soccer:1", ROVERS, "Harbour Park, Port Ember")
    games = _home_games(session, "epl", ROVERS, "Sponsor Arena", 2)
    away = _game("epl", "Somebody Else", "Sponsor Arena")

    assert await _placed(session, *games, away) == [PIN, PIN, None]


async def test_two_clubs_with_one_ground_name_each_play_at_their_own(
    session: AsyncSession,
) -> None:
    """The live fault: "AFAS Stadion" is in Alkmaar and in Mechelen: the home side tells."""
    await _follow(session, "eredivisie", "belgian-pro")
    _pin(session, "espn:soccer:1", "Alkmaar", "AFAS Stadion Alkmaar, Alkmaar")
    _pin(session, "espn:soccer:2", "Mechelen", "AFAS Stadion Mechelen, Mechelen", ELSEWHERE)
    one = _home_games(session, "eredivisie", "Alkmaar", "AFAS Stadion", 2)[0]
    other = _home_games(session, "belgian-pro", "Mechelen", "AFAS Stadion", 2)[0]

    assert await _placed(session, one, other) == [PIN, ELSEWHERE]


async def test_a_one_off_home_game_somewhere_else_is_not_at_home(session: AsyncSession) -> None:
    """An outdoor game or a neutral ground: missing beats the wrong place."""
    await _follow(session, "nhl")
    _pin(session, "espn:nhl:1", ROVERS, "Harbour Center, Port Ember")
    usual = _home_games(session, "nhl", ROVERS, "Harbour Center", 3)[0]
    outdoors = _home_games(session, "nhl", ROVERS, "Ember Bowl", 1)[0]

    assert await _placed(session, usual, outdoors) == [PIN, None]


@pytest.mark.parametrize("venues", [("Ember Bowl",), ("Ember Bowl", "Ember Bowl", "Dock", "Dock")])
async def test_an_unclear_home_ground_places_nothing(
    session: AsyncSession, venues: tuple[str, ...]
) -> None:
    """One game proves nothing, and neither does a tie."""
    await _follow(session, "epl")
    _pin(session, "espn:soccer:1", ROVERS, "Harbour Park, Port Ember")
    games = [_game("epl", ROVERS, venue, number) for number, venue in enumerate(venues)]
    session.add_all(games)

    assert await _placed(session, *games) == [None] * len(venues)


async def test_a_pin_the_fixtures_contradict_waits_for_its_check(session: AsyncSession) -> None:
    """Saved under older rules it may be a namesake's ground, so a game must
    not follow it there.  One the fixtures agree with needs no check."""
    await _follow(session, "epl")
    _pin(session, "espn:soccer:1", ROVERS, "Rajono, Jonava", fetched_at=BEFORE_THE_RULES)
    _pin(
        session,
        "espn:soccer:2",
        "Harbour City",
        "City Ground Harbour, Port Ember",
        ELSEWHERE,
        fetched_at=BEFORE_THE_RULES,
    )
    doubtful = _home_games(session, "epl", ROVERS, "Harbour Park", 2)[0]
    agreed = _home_games(session, "epl", "Harbour City", "City Ground", 2)[0]

    assert await _placed(session, doubtful, agreed) == [None, ELSEWHERE]


async def test_a_contradicted_pin_is_not_used_before_the_first_sweep(
    session: AsyncSession,
) -> None:
    """No version recorded: nothing has been checked under these rules, and
    reading the map must not record one."""
    await _follow(session, "epl")
    _pin(session, "espn:soccer:1", ROVERS, "Harbour Park, Port Ember")
    game = _home_games(session, "epl", ROVERS, "Sponsor Arena", 2)[0]
    await session.flush()

    assert home_grounds.locate(await home_grounds.load(session), game) is None
    assert await repository.get_meta(session, stadiums.MATCH_META_KEY) is None


async def test_a_nations_tournament_games_are_not_at_home(session: AsyncSession) -> None:
    await _follow(session, "worldcup")
    _pin(session, "espn:soccer:478", "Emberland", "National Stadium, Port Ember")
    game = _home_games(session, "worldcup", "Emberland", "Host Bowl", 2)[0]

    assert await _placed(session, game) == [None]


async def test_a_namesake_in_another_id_space_or_an_old_row_is_not_used(
    session: AsyncSession,
) -> None:
    """The pin must be the club's: same name, same id space, scoped key."""
    await _follow(session, "epl", "nhl")
    _pin(session, "espn:nhl:1", ROVERS, "Harbour Center, Port Ember")
    _pin(session, "espn:7", ROVERS, "Harbour Park, Port Ember", ELSEWHERE)
    game = _home_games(session, "epl", ROVERS, "Sponsor Arena", 2)[0]

    assert await _placed(session, game) == [None]


async def test_two_clubs_of_one_name_place_nothing(session: AsyncSession) -> None:
    """Soccer is one id space, and a fixture names its home side, not its id."""
    await _follow(session, "epl", "belgian-pro")
    _pin(session, "espn:soccer:1", ROVERS, "Harbour Park, Port Ember")
    _pin(session, "espn:soccer:2", ROVERS, "Dock Ground, Elmshire", ELSEWHERE)
    game = _home_games(session, "epl", ROVERS, "Sponsor Arena", 2)[0]

    assert await _placed(session, game) == [None]


async def test_a_game_without_a_venue_is_not_placed(session: AsyncSession) -> None:
    await _follow(session, "epl")
    _pin(session, "espn:soccer:1", ROVERS, "Harbour Park, Port Ember")
    _home_games(session, "epl", ROVERS, "Sponsor Arena", 2)

    assert await _placed(session, _game("epl", ROVERS, None)) == [None]
    assert await _placed(session, _game("epl", ROVERS, "")) == [None]
