"""Unit tests for the pure ESPN payload parsers.

All payloads are fictional ESPN-shaped JSON; no network I/O anywhere.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import timeutil
from app.models.domain import (
    FightMethod,
    FightResult,
    GamePhase,
    Goal,
    League,
    PlayerStatus,
    Sport,
    Team,
)
from app.providers.espn import (
    EspnProvider,
    _FIGHT_RESULT_MAX_BOUTS,
    _career_line_from_overview,
    _classify_fight_method,
    _core_event_path,
    _event_overlaps_window,
    _golf_detail,
    _golf_round_label,
    _golf_score,
    _leaderboard,
    _parse_athlete,
    _chunk_date_range,
    _format_stat_line,
    _merge_fight_results,
    _merge_games,
    _mma_status_urls,
    _month_buckets,
    _parse_bout_status,
    _parse_game_summary,
    _parse_golf_event,
    _parse_golf_scoreboard,
    _parse_individual_scoreboard,
    _parse_news,
    _parse_pickcenter,
    _parse_plays,
    _parse_predictor,
    _parse_roster,
    _parse_win_probability,
    _play_period_label,
    _parse_schedule,
    _parse_scoreboard,
    _parse_standings,
    _parse_summary_state,
    _parse_team_location,
    _parse_tennis_rankings,
    _stat_line_from_overview,
)
from app.providers.espn.standings import _parse_season
from app.providers.espn_catalog import get_catalog_league
from app.providers.http_util import ProviderAccessError, TransientProviderError

FIXTURES = Path(__file__).parent / "fixtures"

BASKETBALL_LEAGUE = League(
    id="crestline-basketball",
    sport=Sport.BASKETBALL,
    name="Crestline Basketball Association",
    provider="espn",
    provider_key="basketball/crestline",
)
SOCCER_LEAGUE = League(
    id="harborline-soccer",
    sport=Sport.SOCCER,
    name="Harborline Soccer Circuit",
    provider="espn",
    provider_key="soccer/harborline",
)
BASEBALL_LEAGUE = League(
    id="meridian-baseball",
    sport=Sport.BASEBALL,
    name="Meridian Baseball Association",
    provider="espn",
    provider_key="baseball/meridian",
)
HOCKEY_LEAGUE = League(
    id="glacierline-hockey",
    sport=Sport.HOCKEY,
    name="Glacierline Hockey Loop",
    provider="espn",
    provider_key="hockey/glacierline",
)
FOOTBALL_LEAGUE = League(
    id="harvest-football",
    sport=Sport.FOOTBALL,
    name="Harvest Football Alliance",
    provider="espn",
    provider_key="football/harvest",
)
# A whole-competition (follow_all) tournament league — the World Cup
# analog exercised by get_competition_schedule.
COMPETITION_LEAGUE = League(
    id="coastline-nations-cup",
    sport=Sport.SOCCER,
    name="Coastline Nations Cup",
    provider="espn",
    provider_key="soccer/coastline.nations",
    follow_all=True,
)
# Individual-sport leagues: a "team" is a single athlete.
TENNIS_LEAGUE = League(
    id="coastline-tennis",
    sport=Sport.TENNIS,
    name="Coastline Tennis Series",
    provider="espn",
    provider_key="tennis/coastline",
)
MMA_LEAGUE = League(
    id="summit-fc",
    sport=Sport.MMA,
    name="Summit Fighting Championship",
    provider="espn",
    provider_key="mma/summit",
)


@pytest.fixture(scope="module")
def scoreboard_data() -> dict[str, Any]:
    with (FIXTURES / "espn_scoreboard.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def _event(
    *,
    event_id: str,
    date: str,
    home: tuple[str, str, str],
    away: tuple[str, str, str],
    home_score: Any,
    away_score: Any,
    status: dict[str, Any],
    venue: str | None = None,
) -> dict[str, Any]:
    """Build a minimal ESPN-shaped event with fictional teams."""
    home_id, home_name, home_abbr = home
    away_id, away_name, away_abbr = away
    competition: dict[str, Any] = {
        "id": event_id,
        "date": date,
        "competitors": [
            {
                "id": away_id,
                "homeAway": "away",
                "score": away_score,
                "team": {"id": away_id, "displayName": away_name, "abbreviation": away_abbr},
            },
            {
                "id": home_id,
                "homeAway": "home",
                "score": home_score,
                "team": {"id": home_id, "displayName": home_name, "abbreviation": home_abbr},
            },
        ],
        "status": status,
    }
    if venue is not None:
        competition["venue"] = {"fullName": venue}
    return {"id": event_id, "date": date, "competitions": [competition]}


def _status(
    *,
    state: str,
    name: str,
    period: int = 0,
    display_clock: str | None = None,
    detail: str = "",
    short_detail: str = "",
    alt_detail: str | None = None,
) -> dict[str, Any]:
    status: dict[str, Any] = {
        "period": period,
        "type": {
            "state": state,
            "name": name,
            "detail": detail,
            "shortDetail": short_detail,
        },
    }
    if alt_detail is not None:
        status["type"]["altDetail"] = alt_detail
    if display_clock is not None:
        status["displayClock"] = display_clock
    return status


# ---------------------------------------------------------------------------
# Scoreboard fixture
# ---------------------------------------------------------------------------


def test_scoreboard_parses_two_games_and_skips_malformed(scoreboard_data: dict[str, Any]) -> None:
    games = _parse_scoreboard(scoreboard_data, BASKETBALL_LEAGUE)
    assert [game.id for game in games] == ["espn:9100001", "espn:9100002"]
    assert all(game.league_id == BASKETBALL_LEAGUE.id for game in games)


def test_parse_event_extracts_side_logos_and_colors() -> None:
    from app.providers.espn import _parse_event

    event = {
        "id": "9100777",
        "date": "2026-06-13T22:00Z",
        "competitions": [
            {
                "id": "9100777",
                "date": "2026-06-13T22:00Z",
                "status": {"type": {"state": "pre", "completed": False}},
                "competitors": [
                    {
                        "homeAway": "home",
                        "score": "0",
                        "team": {
                            "id": "1",
                            "displayName": "Brackenford United",
                            "abbreviation": "BRK",
                            "logo": "https://cdn.example/brk.png",
                            "color": "1d428a",
                        },
                    },
                    {
                        "homeAway": "away",
                        "score": "0",
                        "team": {
                            "id": "2",
                            "displayName": "Marlowe City",
                            "abbreviation": "MAR",
                            "logos": [{"href": "https://cdn.example/mar.png"}],
                            "color": "#ff0000",
                        },
                    },
                ],
            }
        ],
    }
    game = _parse_event(event, SOCCER_LEAGUE)
    assert game is not None
    assert game.home_logo_url == "https://cdn.example/brk.png"
    assert game.away_logo_url == "https://cdn.example/mar.png"
    assert game.home_color == "#1d428a"  # bare hex normalized
    assert game.away_color == "#ff0000"


def test_scoreboard_in_progress_game(scoreboard_data: dict[str, Any]) -> None:
    games = _parse_scoreboard(scoreboard_data, BASKETBALL_LEAGUE)
    game = next(g for g in games if g.id == "espn:9100001")

    assert game.home_name == "Crestfall Lynx"
    assert game.away_name == "Rivermont Gulls"
    assert game.home_abbreviation == "CFL"
    assert game.away_abbreviation == "RVG"
    assert game.venue == "Crestfall Fieldhouse"
    assert game.start_time == datetime(2026, 6, 11, 23, 30, tzinfo=timezone.utc)
    # No team context on a scoreboard call: internal team ids stay unset.
    assert game.home_team_id is None and game.away_team_id is None

    state = game.state
    assert state is not None
    assert state.game_id == "espn:9100001"
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.home_score == 67
    assert state.away_score == 71
    assert state.period == 3
    assert state.period_label == "Q3"
    assert state.clock == "7:42"
    assert state.is_intermission is False


def test_scoreboard_final_game(scoreboard_data: dict[str, Any]) -> None:
    games = _parse_scoreboard(scoreboard_data, BASKETBALL_LEAGUE)
    game = next(g for g in games if g.id == "espn:9100002")

    # homeAway mapping must win over competitor ordering (away listed first).
    assert game.home_name == "Dunwick Spires"
    assert game.away_name == "Bellharbor Manticores"

    state = game.state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert state.home_score == 97
    assert state.away_score == 104
    assert state.period == 4
    assert state.period_label == "Q4"
    assert state.clock is None
    assert state.is_intermission is False


# ---------------------------------------------------------------------------
# Broadcasts ("where to watch")
# ---------------------------------------------------------------------------


def test_scoreboard_broadcasts_prefer_us_english_geo(scoreboard_data: dict[str, Any]) -> None:
    """geoBroadcasts win: US-English feeds only, national market first.

    The fixture lists the home feed before the national one and includes
    a foreign-language entry — the parse must reorder and filter both.
    """
    games = _parse_scoreboard(scoreboard_data, BASKETBALL_LEAGUE)
    game = next(g for g in games if g.id == "espn:9100001")
    assert game.broadcasts == ("Crestline Sports Network", "Fieldhouse Local 5")


def test_scoreboard_broadcasts_fall_back_to_flat_names(scoreboard_data: dict[str, Any]) -> None:
    """Without geoBroadcasts, ``broadcasts[].names`` fills in, national first."""
    games = _parse_scoreboard(scoreboard_data, BASKETBALL_LEAGUE)
    game = next(g for g in games if g.id == "espn:9100002")
    assert game.broadcasts == ("Meridian Sports Web", "Dunwick Cable One")


def test_schedule_broadcasts_rich_entries_without_geo_key() -> None:
    """Team-schedule payloads put the rich entries in ``broadcasts`` itself.

    The schedule endpoint has no ``geoBroadcasts`` key at all — the same
    market/media/lang/region shape arrives under ``broadcasts``.  The
    daily refresh syncs followed teams through that endpoint, so this
    shape MUST parse (regression: it originally fell through both the
    geo pass and the flat-names fallback and stored nothing).
    """
    event = _event(
        event_id="9100021",
        date="2026-06-13T23:00Z",
        home=("55", "Crestfall Lynx", "CFL"),
        away=("77", "Rivermont Gulls", "RVG"),
        home_score="0",
        away_score="0",
        status=_status(state="pre", name="STATUS_SCHEDULED"),
    )
    event["competitions"][0]["broadcasts"] = [
        {
            "type": {"id": "4", "shortName": "Streaming"},
            "market": {"id": "1", "type": "National"},
            "media": {"shortName": "Meridian Sports Web"},
            "lang": "en",
            "region": "us",
        },
        {
            "type": {"id": "1", "shortName": "TV"},
            "market": {"id": "2", "type": "Home"},
            "media": {"shortName": "Lynx Local"},
            "lang": "en",
            "region": "us",
        },
        # Foreign-language feed: filtered out like any rich entry.
        {
            "market": {"id": "1", "type": "National"},
            "media": {"shortName": "Meridian Norte"},
            "lang": "es",
            "region": "us",
        },
    ]
    assert "geoBroadcasts" not in event["competitions"][0]
    games = _parse_scoreboard({"events": [event]}, BASKETBALL_LEAGUE)
    assert games[0].broadcasts == ("Meridian Sports Web", "Lynx Local")


def test_broadcasts_dedupe_case_insensitive_markets_and_skip_malformed() -> None:
    event = _event(
        event_id="9100020",
        date="2026-06-12T23:00Z",
        home=("55", "Crestfall Lynx", "CFL"),
        away=("77", "Rivermont Gulls", "RVG"),
        home_score="0",
        away_score="0",
        status=_status(state="pre", name="STATUS_SCHEDULED"),
    )
    event["competitions"][0]["geoBroadcasts"] = [
        # Away feed listed first; market.type case varies across sports.
        {
            "market": {"type": "AWAY"},
            "media": {"shortName": "Gullscast"},
            "lang": "en",
            "region": "us",
        },
        # Malformed entries in every shape the feed has shipped: skipped.
        "not-an-object",
        {"market": {"type": "National"}, "lang": "en", "region": "us"},
        {
            "market": {"type": "National"},
            "media": {"shortName": "  "},
            "lang": "en",
            "region": "us",
        },
        {"market": "not-an-object", "media": {"shortName": "Fieldhouse Local 5"}},
        {
            "market": {"type": "national"},
            "media": {"shortName": "Crestline Sports Network"},
            "lang": "en",
            "region": "us",
        },
        # The same network on a second (streaming) entry: deduped.
        {
            "market": {"type": "National"},
            "media": {"shortName": "Crestline Sports Network"},
            "lang": "en",
            "region": "us",
        },
    ]
    games = _parse_scoreboard({"events": [event]}, BASKETBALL_LEAGUE)
    assert games[0].broadcasts == ("Crestline Sports Network", "Gullscast")


def test_broadcasts_capped_and_default_empty() -> None:
    event = _event(
        event_id="9100021",
        date="2026-06-12T23:00Z",
        home=("55", "Crestfall Lynx", "CFL"),
        away=("77", "Rivermont Gulls", "RVG"),
        home_score="0",
        away_score="0",
        status=_status(state="pre", name="STATUS_SCHEDULED"),
    )
    event["competitions"][0]["geoBroadcasts"] = [
        {
            "market": {"type": "National"},
            "media": {"shortName": f"Crestline Feed {index}"},
            "lang": "en",
            "region": "us",
        }
        for index in range(9)
    ]
    games = _parse_scoreboard({"events": [event]}, BASKETBALL_LEAGUE)
    assert games[0].broadcasts == tuple(f"Crestline Feed {index}" for index in range(6))

    # No broadcast keys at all (every committed pre-feature payload): ().
    bare = _event(
        event_id="9100022",
        date="2026-06-12T23:00Z",
        home=("55", "Crestfall Lynx", "CFL"),
        away=("77", "Rivermont Gulls", "RVG"),
        home_score="0",
        away_score="0",
        status=_status(state="pre", name="STATUS_SCHEDULED"),
    )
    games = _parse_scoreboard({"events": [bare]}, BASKETBALL_LEAGUE)
    assert games[0].broadcasts == ()


# ---------------------------------------------------------------------------
# Status / period normalization across sports
# ---------------------------------------------------------------------------


def test_basketball_overtime_labels() -> None:
    event = _event(
        event_id="9100010",
        date="2026-06-10T01:00Z",
        home=("41", "Gravenford Owls", "GRV"),
        away=("42", "Telmark Foxes", "TLM"),
        home_score="119",
        away_score="117",
        status=_status(state="in", name="STATUS_IN_PROGRESS", period=6, display_clock="2:11"),
    )
    games = _parse_scoreboard({"events": [event]}, BASKETBALL_LEAGUE)
    assert games[0].state is not None
    assert games[0].state.period_label == "2OT"
    assert games[0].state.clock == "2:11"


def test_soccer_halftime_is_intermission() -> None:
    event = _event(
        event_id="9200001",
        date="2026-06-11T18:00Z",
        home=("12", "Larkmoor Albion", "LKM"),
        away=("13", "Pellwick Rangers", "PLW"),
        home_score="1",
        away_score="0",
        status=_status(state="in", name="STATUS_HALFTIME", period=1, display_clock="45'"),
    )
    games = _parse_scoreboard({"events": [event]}, SOCCER_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.period == 1
    assert state.period_label == "1st Half"
    assert state.is_intermission is True
    assert state.clock == "45'"


def test_soccer_second_half_clock() -> None:
    event = _event(
        event_id="9200002",
        date="2026-06-11T18:00Z",
        home=("12", "Larkmoor Albion", "LKM"),
        away=("13", "Pellwick Rangers", "PLW"),
        home_score="1",
        away_score="2",
        status=_status(state="in", name="STATUS_IN_PROGRESS", period=2, display_clock="67'"),
    )
    games = _parse_scoreboard({"events": [event]}, SOCCER_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.period == 2
    assert state.period_label == "2nd Half"
    assert state.clock == "67'"
    assert state.is_intermission is False


@pytest.mark.parametrize(
    ("period", "display_clock", "label", "clock"),
    [
        (3, "98'", "Extra Time", "98'"),
        (4, "120'+1'", "Extra Time", "120'+1'"),
        # The clock stays at the last minute played, 97' without extra time.
        (5, "120'", "Penalties", None),
        (5, "97'", "Penalties", None),
    ],
)
def test_soccer_after_ninety_minutes(
    period: int, display_clock: str, label: str, clock: str | None
) -> None:
    event = _event(
        event_id="9200003",
        date="2026-06-11T18:00Z",
        home=("12", "Larkmoor Albion", "LKM"),
        away=("13", "Pellwick Rangers", "PLW"),
        home_score="1",
        away_score="1",
        status=_status(
            state="in", name="STATUS_IN_PROGRESS", period=period, display_clock=display_clock
        ),
    )
    state = _parse_scoreboard({"events": [event]}, SOCCER_LEAGUE)[0].state
    assert state is not None
    assert (state.period, state.period_label, state.clock) == (period, label, clock)
    assert state.is_intermission is False


@pytest.mark.parametrize(
    ("short_detail", "expected_label", "expected_period"),
    [
        ("Top 3rd", "Top 3", 3),
        ("Bot 7th", "Bot 7", 7),
        ("Bottom 9th", "Bot 9", 9),
    ],
)
def test_baseball_inning_labels(
    short_detail: str, expected_label: str, expected_period: int
) -> None:
    event = _event(
        event_id="9300001",
        date="2026-06-11T20:00Z",
        home=("21", "Saltmarsh Herons", "SLT"),
        away=("22", "Cobblewick Badgers", "CBW"),
        home_score="4",
        away_score="2",
        status=_status(
            state="in",
            name="STATUS_IN_PROGRESS",
            period=expected_period,
            display_clock="0:00",
            short_detail=short_detail,
        ),
    )
    games = _parse_scoreboard({"events": [event]}, BASEBALL_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.period == expected_period
    assert state.period_label == expected_label
    assert state.clock is None  # baseball never reports a clock


@pytest.mark.parametrize(
    ("short_detail", "expected_label", "expected_period"),
    [
        ("Mid 5th", "Mid 5", 5),
        ("Middle 3rd", "Mid 3", 3),
        ("End of the 6th", "End 6", 6),
    ],
)
def test_baseball_half_inning_breaks_are_intermissions(
    short_detail: str, expected_label: str, expected_period: int
) -> None:
    """Mid/End half-inning breaks (as seen in live traffic) are intermissions."""
    event = _event(
        event_id="9300002",
        date="2026-06-12T18:00Z",
        home=("21", "Saltmarsh Herons", "SLT"),
        away=("22", "Cobblewick Badgers", "CBW"),
        home_score="3",
        away_score="4",
        status=_status(
            state="in",
            name="STATUS_IN_PROGRESS",
            period=expected_period,
            short_detail=short_detail,
        ),
    )
    games = _parse_scoreboard({"events": [event]}, BASEBALL_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.period == expected_period
    assert state.period_label == expected_label
    assert state.is_intermission is True
    assert state.clock is None


def test_scheduled_baseball_does_not_leak_inning_one() -> None:
    """Live ESPN reports ``period: 1`` pre-game; period must stay 0 until tip-off."""
    event = _event(
        event_id="9300003",
        date="2026-06-12T22:40Z",
        home=("21", "Saltmarsh Herons", "SLT"),
        away=("22", "Cobblewick Badgers", "CBW"),
        home_score="0",
        away_score="0",
        status=_status(
            state="pre",
            name="STATUS_SCHEDULED",
            period=1,
            display_clock="0:00",
            detail="Scheduled",
            short_detail="6/12 - 6:40 PM EDT",
        ),
    )
    games = _parse_scoreboard({"events": [event]}, BASEBALL_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.phase is GamePhase.SCHEDULED
    assert state.period == 0
    assert state.period_label == ""
    assert state.clock is None
    assert state.is_intermission is False


def test_postponed_baseball_does_not_leak_inning_one() -> None:
    event = _event(
        event_id="9300004",
        date="2026-06-12T23:40Z",
        home=("21", "Saltmarsh Herons", "SLT"),
        away=("22", "Cobblewick Badgers", "CBW"),
        home_score="0",
        away_score="0",
        status=_status(state="post", name="STATUS_POSTPONED", period=1),
    )
    games = _parse_scoreboard({"events": [event]}, BASEBALL_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.phase is GamePhase.POSTPONED
    assert state.period == 0
    assert state.period_label == ""


def test_postponed_and_canceled_from_status_name() -> None:
    postponed = _event(
        event_id="9100020",
        date="2026-06-12T00:00Z",
        home=("41", "Gravenford Owls", "GRV"),
        away=("42", "Telmark Foxes", "TLM"),
        home_score="0",
        away_score="0",
        status=_status(state="post", name="STATUS_POSTPONED"),
    )
    canceled = _event(
        event_id="9100021",
        date="2026-06-12T00:00Z",
        home=("41", "Gravenford Owls", "GRV"),
        away=("42", "Telmark Foxes", "TLM"),
        home_score="0",
        away_score="0",
        status=_status(state="post", name="STATUS_CANCELED"),
    )
    games = _parse_scoreboard({"events": [postponed, canceled]}, BASKETBALL_LEAGUE)
    assert games[0].state is not None and games[0].state.phase is GamePhase.POSTPONED
    assert games[1].state is not None and games[1].state.phase is GamePhase.CANCELED


# ---------------------------------------------------------------------------
# Hockey normalization (fixture mirrors live NHL scoreboard shapes)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def hockey_scoreboard_data() -> dict[str, Any]:
    with (FIXTURES / "espn_hockey_scoreboard.json").open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def hockey_games(hockey_scoreboard_data: dict[str, Any]) -> dict[str, Any]:
    games = _parse_scoreboard(hockey_scoreboard_data, HOCKEY_LEAGUE)
    return {game.id: game for game in games}


def test_hockey_scoreboard_skips_malformed_event(hockey_games: dict[str, Any]) -> None:
    assert sorted(hockey_games) == [
        "espn:9500001",
        "espn:9500002",
        "espn:9500003",
        "espn:9500004",
        "espn:9500005",
    ]


def test_hockey_live_second_period_with_clock(hockey_games: dict[str, Any]) -> None:
    state = hockey_games["espn:9500001"].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert (state.home_score, state.away_score) == (2, 1)
    assert state.period == 2
    assert state.period_label == "P2"
    assert state.clock == "14:02"
    assert state.is_intermission is False


def test_hockey_regulation_final_third_period(hockey_games: dict[str, Any]) -> None:
    state = hockey_games["espn:9500002"].state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert (state.home_score, state.away_score) == (4, 2)
    assert state.period == 3
    assert state.period_label == "P3"
    assert state.clock is None
    assert state.is_intermission is False


def test_hockey_overtime_final(hockey_games: dict[str, Any]) -> None:
    """``Final/OT`` (altDetail "OT"), period 4 → label "OT"."""
    state = hockey_games["espn:9500003"].state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert state.period == 4
    assert state.period_label == "OT"
    assert state.clock is None


def test_hockey_shootout_final(hockey_games: dict[str, Any]) -> None:
    """``Final/SO`` wins over the raw period 5 (which would label "2OT")."""
    state = hockey_games["espn:9500004"].state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    # The shootout winner's score includes the +1 bump ESPN applies.
    assert (state.home_score, state.away_score) == (2, 1)
    assert state.period == 5
    assert state.period_label == "SO"
    assert state.clock is None


def test_hockey_end_of_period_is_intermission(hockey_games: dict[str, Any]) -> None:
    state = hockey_games["espn:9500005"].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.period == 1
    assert state.period_label == "P1"
    assert state.is_intermission is True
    assert state.clock is None  # "0:00" must not leak through the break


def test_hockey_playoff_double_overtime_label() -> None:
    """Playoff period 5 without any SO marker is double overtime."""
    event = _event(
        event_id="9500010",
        date="2026-06-11T23:00Z",
        home=("301", "Glacierport Narwhals", "GPN"),
        away=("302", "Embermont Yetis", "EMY"),
        home_score="3",
        away_score="3",
        status=_status(
            state="in",
            name="STATUS_IN_PROGRESS",
            period=5,
            display_clock="8:12",
            detail="8:12 - 2nd Overtime",
        ),
    )
    games = _parse_scoreboard({"events": [event]}, HOCKEY_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.period_label == "2OT"
    assert state.clock == "8:12"
    assert state.is_intermission is False


def test_hockey_live_shootout_status_name() -> None:
    event = _event(
        event_id="9500011",
        date="2026-06-11T23:00Z",
        home=("307", "Drelford Glaciers", "DRG"),
        away=("308", "Karswick Aurorans", "KAR"),
        home_score="1",
        away_score="1",
        status=_status(
            state="in",
            name="STATUS_SHOOTOUT",
            period=5,
            display_clock="0:00",
            detail="Shootout",
        ),
    )
    games = _parse_scoreboard({"events": [event]}, HOCKEY_LEAGUE)
    state = games[0].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.period_label == "SO"
    assert state.is_intermission is False


# ---------------------------------------------------------------------------
# Football normalization
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def football_scoreboard_data() -> dict[str, Any]:
    with (FIXTURES / "espn_football_scoreboard.json").open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def football_games(football_scoreboard_data: dict[str, Any]) -> dict[str, Any]:
    games = _parse_scoreboard(football_scoreboard_data, FOOTBALL_LEAGUE)
    return {game.id: game for game in games}


def test_football_fourth_quarter_final(football_games: dict[str, Any]) -> None:
    state = football_games["espn:9600001"].state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert (state.home_score, state.away_score) == (31, 24)
    assert state.period == 4
    assert state.period_label == "Q4"
    assert state.clock is None
    assert state.is_intermission is False


def test_football_overtime_final(football_games: dict[str, Any]) -> None:
    state = football_games["espn:9600002"].state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert (state.home_score, state.away_score) == (27, 30)
    assert state.period == 5
    assert state.period_label == "OT"
    assert state.clock is None


def test_football_halftime_is_intermission(football_games: dict[str, Any]) -> None:
    state = football_games["espn:9600003"].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.period == 2
    assert state.period_label == "Q2"
    assert state.is_intermission is True
    assert state.clock is None


@pytest.mark.parametrize(
    ("league", "period", "detail", "home_score", "away_score", "expected"),
    [
        # Scores apart at the end of regulation: the game is over (ESPN shows
        # this for a poll before Final, as recorded live), not a break.
        (HOCKEY_LEAGUE, 3, "End of 3rd", "4", "2", False),
        (FOOTBALL_LEAGUE, 4, "End of 4th", "27", "20", False),
        (BASKETBALL_LEAGUE, 4, "End of 4th", "101", "98", False),
        # Level scores: the break before overtime.
        (HOCKEY_LEAGUE, 3, "End of 3rd", "2", "2", True),
        (FOOTBALL_LEAGUE, 4, "End of 4th", "20", "20", True),
        # Before the end of regulation the score doesn't matter.
        (HOCKEY_LEAGUE, 2, "End of 2nd", "3", "1", True),
        (FOOTBALL_LEAGUE, 1, "End of 1st", "7", "0", True),
    ],
)
def test_end_of_regulation_with_a_leader_is_not_a_break(
    league: League,
    period: int,
    detail: str,
    home_score: str,
    away_score: str,
    expected: bool,
) -> None:
    event = _event(
        event_id="9700001",
        date="2026-10-18T23:00Z",
        home=("31", "Gravenford Owls", "GRV"),
        away=("32", "Tidewick Gulls", "TDW"),
        home_score=home_score,
        away_score=away_score,
        status=_status(
            state="in",
            name="STATUS_END_PERIOD",
            period=period,
            display_clock="0:00",
            detail=detail,
            short_detail=detail,
        ),
    )
    state = _parse_scoreboard({"events": [event]}, league)[0].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.is_intermission is expected


# ---------------------------------------------------------------------------
# Team schedule
# ---------------------------------------------------------------------------


def test_schedule_sets_internal_team_id_on_matching_side_only() -> None:
    team = Team(
        id="gravenford-owls",
        league_id=BASKETBALL_LEAGUE.id,
        name="Gravenford Owls",
        abbreviation="GRV",
        provider_key="41",
    )
    home_event = _event(
        event_id="9400001",
        date="2026-06-14T23:00Z",
        home=("41", "Gravenford Owls", "GRV"),
        away=("42", "Telmark Foxes", "TLM"),
        home_score={"value": 0.0, "displayValue": "0"},
        away_score={"value": 0.0, "displayValue": "0"},
        status=_status(state="pre", name="STATUS_SCHEDULED"),
    )
    away_event = _event(
        event_id="9400002",
        date="2026-06-16T23:00Z",
        home=("43", "Wrenfield Stags", "WRN"),
        away=("41", "Gravenford Owls", "GRV"),
        home_score={"value": 102.0, "displayValue": "102"},
        away_score={"value": 96.0, "displayValue": "96"},
        status=_status(state="post", name="STATUS_FINAL", period=4),
    )
    games = _parse_schedule({"events": [home_event, away_event]}, BASKETBALL_LEAGUE, team)
    assert len(games) == 2

    as_home = next(g for g in games if g.id == "espn:9400001")
    assert as_home.home_team_id == team.id
    assert as_home.away_team_id is None
    assert as_home.state is not None and as_home.state.phase is GamePhase.SCHEDULED

    as_away = next(g for g in games if g.id == "espn:9400002")
    assert as_away.away_team_id == team.id
    assert as_away.home_team_id is None
    # Dict-shaped schedule scores are parsed.
    assert as_away.state is not None
    assert as_away.state.home_score == 102
    assert as_away.state.away_score == 96
    assert as_away.state.phase is GamePhase.FINAL


# ---------------------------------------------------------------------------
# Soccer schedule double-call + merge
# ---------------------------------------------------------------------------

SOCCER_TEAM = Team(
    id="larkmoor-albion",
    league_id=SOCCER_LEAGUE.id,
    name="Larkmoor Albion",
    abbreviation="LKM",
    provider_key="12",
)


def _soccer_result_event(event_id: str, date: str) -> dict[str, Any]:
    return _event(
        event_id=event_id,
        date=date,
        home=("12", "Larkmoor Albion", "LKM"),
        away=("13", "Pellwick Rangers", "PLW"),
        home_score="2",
        away_score="1",
        status=_status(state="post", name="STATUS_FULL_TIME", period=2),
    )


def _soccer_fixture_event(event_id: str, date: str) -> dict[str, Any]:
    return _event(
        event_id=event_id,
        date=date,
        home=("14", "Marrowgate Wanderers", "MRW"),
        away=("12", "Larkmoor Albion", "LKM"),
        home_score="0",
        away_score="0",
        status=_status(state="pre", name="STATUS_SCHEDULED"),
    )


def test_merge_games_dedupes_by_id_and_earlier_batch_wins() -> None:
    # The same game finished in the results batch but still listed as a
    # stale fixture: the earlier (results) batch must win the merge.
    results = _parse_schedule(
        {"events": [_soccer_result_event("9200100", "2026-06-01T14:00Z")]},
        SOCCER_LEAGUE,
        SOCCER_TEAM,
    )
    fixtures = _parse_schedule(
        {
            "events": [
                _soccer_fixture_event("9200100", "2026-06-01T14:00Z"),
                _soccer_fixture_event("9200101", "2026-06-20T14:00Z"),
            ]
        },
        SOCCER_LEAGUE,
        SOCCER_TEAM,
    )
    merged = _merge_games(results, fixtures)
    assert [game.id for game in merged] == ["espn:9200100", "espn:9200101"]
    duplicate = merged[0]
    assert duplicate.state is not None
    assert duplicate.state.phase is GamePhase.FINAL  # results version kept


async def test_soccer_schedule_merges_results_and_fixtures() -> None:
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        if params and params.get("fixture") == "true":
            return {"events": [_soccer_fixture_event("9200111", "2026-06-20T14:00Z")]}
        return {"events": [_soccer_result_event("9200110", "2026-06-01T14:00Z")]}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        SOCCER_LEAGUE, SOCCER_TEAM, date(2026, 5, 1), date(2026, 7, 1)
    )
    assert calls == [None, {"fixture": "true"}]
    assert [game.id for game in games] == ["espn:9200110", "espn:9200111"]
    assert games[0].state is not None and games[0].state.phase is GamePhase.FINAL
    assert games[1].state is not None and games[1].state.phase is GamePhase.SCHEDULED


async def test_soccer_schedule_survives_one_failed_call() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        if params is None:
            raise httpx.ConnectError("bare call down")
        return {"events": [_soccer_fixture_event("9200121", "2026-06-20T14:00Z")]}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        SOCCER_LEAGUE, SOCCER_TEAM, date(2026, 5, 1), date(2026, 7, 1)
    )
    # Half a schedule beats none: the fixtures half still comes through.
    assert [game.id for game in games] == ["espn:9200121"]


async def test_soccer_schedule_raises_when_both_calls_fail() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.ConnectError("everything down")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    with pytest.raises(httpx.ConnectError):
        await provider.get_schedule(SOCCER_LEAGUE, SOCCER_TEAM, date(2026, 5, 1), date(2026, 7, 1))


async def test_schedule_of_a_sport_with_no_param_sets_makes_single_bare_call() -> None:
    """Every team sport the ESPN catalog offers has an entry in
    ``_SCHEDULE_PARAM_SETS``; a sport without one still gets one bare call."""
    provider = EspnProvider()
    league = League(
        id="larkhaven-volleyball",
        sport=Sport.VOLLEYBALL,
        name="Larkhaven Volleyball League",
        provider="espn",
        provider_key="volleyball/larkhaven",
    )
    team = Team(
        id="marlow-kestrels",
        league_id=league.id,
        name="Marlow Kestrels",
        abbreviation="MRK",
        provider_key="61",
    )
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        return {"events": []}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    await provider.get_schedule(league, team, date(2026, 5, 1), date(2026, 7, 1))
    assert calls == [None]


# ---------------------------------------------------------------------------
# Hockey/football/baseball schedule seasontype 2+3 double-call + merge
# ---------------------------------------------------------------------------

HOCKEY_TEAM = Team(
    id="glacierport-narwhals",
    league_id=HOCKEY_LEAGUE.id,
    name="Glacierport Narwhals",
    abbreviation="GPN",
    provider_key="301",
)
FOOTBALL_TEAM = Team(
    id="harrowgate-plowmen",
    league_id=FOOTBALL_LEAGUE.id,
    name="Harrowgate Plowmen",
    abbreviation="HGP",
    provider_key="401",
)


async def test_hockey_schedule_fetches_both_seasontypes() -> None:
    """The bare endpoint defaults to the current phase only; the adapter
    must request regular season (2) and postseason (3) explicitly."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    def _hockey_event(event_id: str, date: str, status: dict[str, Any]) -> dict[str, Any]:
        return _event(
            event_id=event_id,
            date=date,
            home=("301", "Glacierport Narwhals", "GPN"),
            away=("302", "Embermont Yetis", "EMY"),
            home_score={"value": 3.0, "displayValue": "3"},
            away_score={"value": 2.0, "displayValue": "2"},
            status=status,
        )

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        if params and params.get("seasontype") == "3":
            return {
                "events": [
                    _hockey_event(
                        "9500102",
                        "2026-06-20T00:00Z",
                        _status(state="pre", name="STATUS_SCHEDULED"),
                    )
                ]
            }
        return {
            "events": [
                _hockey_event(
                    "9500101",
                    "2026-04-10T23:00Z",
                    _status(state="post", name="STATUS_FINAL", period=3),
                )
            ]
        }

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        HOCKEY_LEAGUE, HOCKEY_TEAM, date(2026, 4, 1), date(2026, 7, 1)
    )
    assert calls == [{"seasontype": "2"}, {"seasontype": "3"}]
    assert [game.id for game in games] == ["espn:9500101", "espn:9500102"]
    # Object-shaped schedule scores still parse on the merged path.
    assert games[0].state is not None
    assert games[0].state.phase is GamePhase.FINAL
    assert (games[0].state.home_score, games[0].state.away_score) == (3, 2)
    assert games[1].state is not None
    assert games[1].state.phase is GamePhase.SCHEDULED


async def test_football_schedule_tolerates_empty_postseason() -> None:
    """Off-season seasontype=3 returns zero events (verified live); the
    regular-season half must still come through."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        if params and params.get("seasontype") == "3":
            return {"events": []}
        return {
            "events": [
                _event(
                    event_id="9600101",
                    date="2026-09-20T17:00Z",
                    home=("401", "Harrowgate Plowmen", "HGP"),
                    away=("402", "Cinderfall Drakes", "CFD"),
                    home_score=None,
                    away_score=None,
                    status=_status(state="pre", name="STATUS_SCHEDULED"),
                )
            ]
        }

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        FOOTBALL_LEAGUE, FOOTBALL_TEAM, date(2026, 8, 1), date(2027, 2, 1)
    )
    assert calls == [{"seasontype": "2"}, {"seasontype": "3"}]
    assert [game.id for game in games] == ["espn:9600101"]


async def test_hockey_schedule_survives_one_failed_seasontype_call() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        if params and params.get("seasontype") == "2":
            raise httpx.ConnectError("regular-season call down")
        return {
            "events": [
                _event(
                    event_id="9500111",
                    date="2026-06-20T00:00Z",
                    home=("301", "Glacierport Narwhals", "GPN"),
                    away=("302", "Embermont Yetis", "EMY"),
                    home_score=None,
                    away_score=None,
                    status=_status(state="pre", name="STATUS_SCHEDULED"),
                )
            ]
        }

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        HOCKEY_LEAGUE, HOCKEY_TEAM, date(2026, 5, 1), date(2026, 7, 1)
    )
    # Half a schedule beats none: the postseason half still comes through.
    assert [game.id for game in games] == ["espn:9500111"]


BASEBALL_TEAM = Team(
    id="saltmarsh-herons",
    league_id=BASEBALL_LEAGUE.id,
    name="Saltmarsh Herons",
    abbreviation="SLT",
    provider_key="21",
)


def _baseball_event(event_id: str, date: str, *, final: bool = True) -> dict[str, Any]:
    return _event(
        event_id=event_id,
        date=date,
        home=("21", "Saltmarsh Herons", "SLT"),
        away=("22", "Cobblewick Badgers", "CBW"),
        home_score={"value": 5.0, "displayValue": "5"} if final else None,
        away_score={"value": 3.0, "displayValue": "3"} if final else None,
        status=(
            _status(state="post", name="STATUS_FINAL", period=9)
            if final
            else _status(state="pre", name="STATUS_SCHEDULED")
        ),
    )


def _baseball_schedule_mid_postseason(
    calls: list[dict[str, str] | None], *, made_postseason: bool
) -> Any:
    """A ``_get_json`` stub answering as ESPN's baseball schedule did with a
    postseason under way (verified live 2026-10-11).

    The bare call is the CURRENT phase only: the postseason games of a team
    still in it, and no events at all for a team that missed out.
    ``seasontype=2`` is the whole regular season either way, ``seasontype=3``
    the same as the bare call.
    """
    regular_season = {
        "events": [
            _baseball_event("9300501", "2026-09-26T23:05Z"),
            _baseball_event("9300502", "2026-09-27T19:10Z"),
        ]
    }
    postseason: dict[str, Any] = {"events": []}
    if made_postseason:
        postseason["events"] = [
            _baseball_event("9300601", "2026-10-04T20:08Z"),
            _baseball_event("9300602", "2026-10-13T00:08Z", final=False),
        ]

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        if params and params.get("seasontype") == "2":
            return regular_season
        return postseason

    return fake_get_json


async def test_baseball_schedule_keeps_the_regular_season_during_the_postseason() -> None:
    """One bare call listed the postseason alone once it began, so the
    regular season's last games were no longer fetched."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []
    provider._get_json = _baseball_schedule_mid_postseason(  # type: ignore[method-assign]
        calls, made_postseason=True
    )
    games = await provider.get_schedule(
        BASEBALL_LEAGUE, BASEBALL_TEAM, date(2026, 9, 20), date(2026, 11, 15)
    )
    assert calls == [{"seasontype": "2"}, {"seasontype": "3"}]
    assert [game.id for game in games] == [
        "espn:9300501",
        "espn:9300502",
        "espn:9300601",
        "espn:9300602",
    ]
    phases = [game.state.phase for game in games if game.state is not None]
    assert phases == [GamePhase.FINAL, GamePhase.FINAL, GamePhase.FINAL, GamePhase.SCHEDULED]


async def test_baseball_schedule_of_a_team_that_missed_the_postseason() -> None:
    """Its bare call answers with no events at all in October; the regular
    season is still there under seasontype=2, and the empty postseason
    half is not an error."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []
    provider._get_json = _baseball_schedule_mid_postseason(  # type: ignore[method-assign]
        calls, made_postseason=False
    )
    games = await provider.get_schedule(
        BASEBALL_LEAGUE, BASEBALL_TEAM, date(2026, 9, 20), date(2026, 11, 15)
    )
    assert calls == [{"seasontype": "2"}, {"seasontype": "3"}]
    assert [game.id for game in games] == ["espn:9300501", "espn:9300502"]


# ---------------------------------------------------------------------------
# Basketball schedule: seasontype 2 + 5 (the play-in) + 3
# ---------------------------------------------------------------------------

BASKETBALL_TEAM = Team(
    id="gravenford-owls",
    league_id=BASKETBALL_LEAGUE.id,
    name="Gravenford Owls",
    abbreviation="GRV",
    provider_key="41",
)
_BASKETBALL_SEASONTYPES = [{"seasontype": "2"}, {"seasontype": "5"}, {"seasontype": "3"}]


def _basketball_event(event_id: str, date: str, *, final: bool = True) -> dict[str, Any]:
    return _event(
        event_id=event_id,
        date=date,
        home=("41", "Gravenford Owls", "GRV"),
        away=("42", "Telmark Foxes", "TLM"),
        home_score={"value": 104.0, "displayValue": "104"} if final else None,
        away_score={"value": 98.0, "displayValue": "98"} if final else None,
        status=(
            _status(state="post", name="STATUS_FINAL", period=4)
            if final
            else _status(state="pre", name="STATUS_SCHEDULED")
        ),
    )


def _basketball_schedule(
    calls: list[dict[str, str] | None], by_seasontype: dict[str, list[dict[str, Any]]]
) -> Any:
    """A ``_get_json`` stub answering a basketball schedule by season type,
    as ESPN's did for every NBA and WNBA team (verified live 2026-10-11).

    A bare call is the CURRENT phase only, here the preseason
    (``seasontype=1``).  A season type with nothing in it — or one the
    league does not have at all — answers with no events, not an error.
    """

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        seasontype = params.get("seasontype", "1") if params else "1"
        return {"events": by_seasontype.get(seasontype, [])}

    return fake_get_json


async def test_basketball_schedule_in_the_preseason_is_the_regular_season_ahead() -> None:
    """One bare call listed the preseason alone until opening night, so
    none of the regular season was fetched; and the exhibition games it
    did list are no longer asked for."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []
    provider._get_json = _basketball_schedule(  # type: ignore[method-assign]
        calls,
        {
            "1": [
                _basketball_event("9400501", "2026-10-08T23:00Z"),
                _basketball_event("9400502", "2026-10-16T23:00Z", final=False),
            ],
            "2": [
                _basketball_event("9400601", "2026-10-20T23:30Z", final=False),
                _basketball_event("9400602", "2026-10-23T23:00Z", final=False),
            ],
        },
    )
    games = await provider.get_schedule(
        BASKETBALL_LEAGUE, BASKETBALL_TEAM, date(2026, 10, 4), date(2026, 11, 25)
    )
    assert calls == _BASKETBALL_SEASONTYPES
    assert [game.id for game in games] == ["espn:9400601", "espn:9400602"]
    assert all(game.state is not None and game.state.phase is GamePhase.SCHEDULED for game in games)


@pytest.mark.parametrize(
    ("play_in", "playoffs", "expected"),
    [
        # Through the play-in and into the first round.
        (True, True, ["9400701", "9400801", "9400802", "9400901", "9400902"]),
        # Out in the play-in: the postseason call answers with no events.
        (True, False, ["9400701", "9400801", "9400802"]),
        # A league with no play-in at all, or a team seeded past it.
        (False, True, ["9400701", "9400901", "9400902"]),
    ],
)
async def test_basketball_schedule_includes_the_play_in(
    play_in: bool, playoffs: bool, expected: list[str]
) -> None:
    """Play-in games are a season type of their own (5): ESPN lists them
    under neither the regular season nor the postseason, so two calls
    would have left a team's play-in out of its schedule altogether."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []
    by_seasontype = {"2": [_basketball_event("9400701", "2026-04-12T19:30Z")]}
    if play_in:
        by_seasontype["5"] = [
            _basketball_event("9400801", "2026-04-15T23:30Z"),
            _basketball_event("9400802", "2026-04-17T23:30Z"),
        ]
    if playoffs:
        by_seasontype["3"] = [
            _basketball_event("9400901", "2026-04-19T17:00Z"),
            _basketball_event("9400902", "2026-04-22T23:00Z", final=False),
        ]
    provider._get_json = _basketball_schedule(  # type: ignore[method-assign]
        calls, by_seasontype
    )
    games = await provider.get_schedule(
        BASKETBALL_LEAGUE, BASKETBALL_TEAM, date(2026, 4, 5), date(2026, 5, 20)
    )
    assert calls == _BASKETBALL_SEASONTYPES
    assert [game.id for game in games] == [f"espn:{event_id}" for event_id in expected]


# ---------------------------------------------------------------------------
# Summary (single game state)
# ---------------------------------------------------------------------------


def test_parse_summary_state() -> None:
    data = {
        "header": {
            "id": "9100001",
            "competitions": [
                {
                    "id": "9100001",
                    "date": "2026-06-11T23:30Z",
                    "competitors": [
                        {
                            "id": "55",
                            "homeAway": "home",
                            "score": "82",
                            "team": {"id": "55", "displayName": "Crestfall Lynx"},
                        },
                        {
                            "id": "77",
                            "homeAway": "away",
                            "score": "80",
                            "team": {"id": "77", "displayName": "Rivermont Gulls"},
                        },
                    ],
                    "status": {
                        "displayClock": "4:55",
                        "period": 4,
                        "type": {"state": "in", "name": "STATUS_IN_PROGRESS"},
                    },
                }
            ],
        }
    }
    state = _parse_summary_state(data, BASKETBALL_LEAGUE, "9100001")
    assert state is not None
    assert state.game_id == "espn:9100001"
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.home_score == 82
    assert state.away_score == 80
    assert state.period_label == "Q4"
    assert state.clock == "4:55"

    assert _parse_summary_state({}, BASKETBALL_LEAGUE, "9100001") is None
    assert _parse_summary_state({"header": {}}, BASKETBALL_LEAGUE, "9100001") is None


def _final_summary(
    *,
    event_id: str,
    status_name: str,
    home_score: str,
    away_score: str,
    home_linescores: list[str],
    away_linescores: list[str],
) -> dict[str, Any]:
    """A finished-game summary header: real ones omit ``status.period``."""
    return {
        "header": {
            "id": event_id,
            "competitions": [
                {
                    "id": event_id,
                    "date": "2026-06-11T00:30Z",
                    "competitors": [
                        {
                            "id": "55",
                            "homeAway": "home",
                            "score": home_score,
                            "linescores": [{"displayValue": value} for value in home_linescores],
                            "team": {"id": "55", "displayName": "Crestfall Lynx"},
                        },
                        {
                            "id": "77",
                            "homeAway": "away",
                            "score": away_score,
                            "linescores": [{"displayValue": value} for value in away_linescores],
                            "team": {"id": "77", "displayName": "Rivermont Gulls"},
                        },
                    ],
                    "status": {
                        "type": {
                            "id": "3",
                            "name": status_name,
                            "state": "post",
                            "completed": True,
                            "description": "Final",
                            "detail": "Final",
                            "shortDetail": "Final",
                        }
                    },
                }
            ],
        }
    }


def test_summary_final_recovers_period_from_linescores() -> None:
    """Final summaries omit ``status.period``; linescores reveal periods played."""
    data = _final_summary(
        event_id="9100030",
        status_name="STATUS_FINAL",
        home_score="107",
        away_score="106",
        home_linescores=["22", "27", "26", "32"],
        away_linescores=["25", "24", "29", "28"],
    )
    state = _parse_summary_state(data, BASKETBALL_LEAGUE, "9100030")
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert state.period == 4
    assert state.period_label == "Q4"
    assert state.clock is None


def test_summary_final_baseball_uses_longest_linescore_side() -> None:
    # The home side skips the bottom of the 9th when already ahead.
    data = _final_summary(
        event_id="9300030",
        status_name="STATUS_FINAL",
        home_score="5",
        away_score="2",
        home_linescores=["1", "0", "0", "3", "0", "0", "1", "0"],
        away_linescores=["0", "0", "2", "0", "0", "0", "0", "0", "0"],
    )
    state = _parse_summary_state(data, BASEBALL_LEAGUE, "9300030")
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert state.period == 9
    assert state.period_label == "Inning 9"


def test_summary_full_time_soccer_recovers_second_half() -> None:
    data = _final_summary(
        event_id="9200030",
        status_name="STATUS_FULL_TIME",
        home_score="1",
        away_score="2",
        home_linescores=["0", "1"],
        away_linescores=["1", "1"],
    )
    state = _parse_summary_state(data, SOCCER_LEAGUE, "9200030")
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert state.period == 2
    assert state.period_label == "2nd Half"
    assert state.clock is None


# ---------------------------------------------------------------------------
# Game summary / box-score drill-down (Phase 7b)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def basketball_summary_data() -> dict[str, Any]:
    with (FIXTURES / "espn_basketball_summary.json").open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def basketball_summary_no_boxscore_data() -> dict[str, Any]:
    path = FIXTURES / "espn_basketball_summary_no_boxscore.json"
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def test_game_summary_basketball_periods_and_performers(
    basketball_summary_data: dict[str, Any],
) -> None:
    summary = _parse_game_summary(basketball_summary_data, BASKETBALL_LEAGUE, "9100200")
    assert summary is not None
    assert summary.game_id == "espn:9100200"
    # Four quarter columns, both sides aligned, labeled Q1..Q4.
    assert [p.label for p in summary.periods] == ["Q1", "Q2", "Q3", "Q4"]
    assert [(p.home, p.away) for p in summary.periods] == [
        (28, 26),
        (24, 30),
        (31, 22),
        (29, 27),
    ]
    # Per-period home points sum to the final total.
    assert sum(p.home for p in summary.periods) == 112
    assert sum(p.away for p in summary.periods) == 105
    assert summary.home_total == 112
    assert summary.away_total == 105
    # Top performers per side (home first), one per leaders category with a
    # short stat detail; home has points + rebounds leaders, away just points.
    assert [(p.name, p.side, p.detail) for p in summary.performers] == [
        ("Della Marsh", "home", "34 PTS"),
        ("Petra Kohl", "home", "12 REB"),
        ("Soraya Vance", "away", "29 PTS"),
    ]
    # This fixture has no boxscore team statistics → no comparison rows.
    assert summary.team_stats == ()


def test_parse_team_stats_soccer_curated_and_percent() -> None:
    from app.providers.espn import _parse_team_stats

    boxscore = {
        "teams": [
            {
                "homeAway": "home",
                "statistics": [
                    {"name": "possessionPct", "label": "Possession", "displayValue": "53.7"},
                    {"name": "totalShots", "label": "SHOTS", "displayValue": "15"},
                    {"name": "foulsCommitted", "label": "Fouls", "displayValue": "11"},
                ],
            },
            {
                "homeAway": "away",
                "statistics": [
                    {"name": "possessionPct", "label": "Possession", "displayValue": "46.3"},
                    {"name": "totalShots", "label": "SHOTS", "displayValue": "9"},
                    {"name": "foulsCommitted", "label": "Fouls", "displayValue": "14"},
                ],
            },
        ]
    }
    stats = _parse_team_stats(boxscore, Sport.SOCCER)
    # Curated order/labels; percentage stats gain a trailing "%".
    assert [(s.label, s.home, s.away) for s in stats] == [
        ("Possession", "53.7%", "46.3%"),
        ("Shots", "15", "9"),
        ("Fouls", "11", "14"),
    ]


def _goal_event(kind: str, player: str, team: str = "Larkmoor Albion", **more: Any) -> dict:
    return {
        "type": {"type": kind},
        "scoringPlay": True,
        "shootout": False,
        "team": {"displayName": team},
        "participants": [
            {"athlete": {"displayName": player}},
            {"athlete": {"displayName": "The Assist"}},
        ],
        "clock": {"displayValue": "28'"},
        "shortText": f"{player} Goal",
        **more,
    }


@pytest.mark.parametrize(
    ("kind", "own_goal", "penalty"),
    [
        ("goal", False, False),
        ("goal---header", False, False),
        ("goal---volley", False, False),
        ("goal---free-kick", False, False),
        ("penalty---scored", False, True),
        ("own-goal", True, False),
        ("goal---of-a-new-kind", False, False),
    ],
)
def test_parse_goals_reads_every_kind_of_goal(kind: str, own_goal: bool, penalty: bool) -> None:
    from app.providers.espn import _parse_goals

    assert _parse_goals({"keyEvents": [_goal_event(kind, "Ada Frost")]}) == [
        Goal(
            player="Ada Frost",
            team="Larkmoor Albion",
            minute="28'",
            own_goal=own_goal,
            penalty=penalty,
        )
    ]


def test_parse_goals_does_not_read_the_text() -> None:
    """ "Brown Goal" contains "own goal", and a goal can follow a penalty."""
    from app.providers.espn import _parse_goals

    text = "Goal! Tobin Brown scores after the penalty is saved."
    goals = _parse_goals({"keyEvents": [_goal_event("goal", "Tobin Brown", text=text)]})
    assert [(g.player, g.own_goal, g.penalty) for g in goals] == [("Tobin Brown", False, False)]


def test_parse_goals_skips_what_is_not_a_goal() -> None:
    from app.providers.espn import _parse_goals

    events = [
        None,
        {"type": {"type": "kickoff"}, "scoringPlay": False},
        _goal_event("penalty---missed", "Ada Frost", scoringPlay=False),
        _goal_event("penalty---scored", "Ada Frost", shootout=True),
        _goal_event("goal", "Ada Frost", participants=[]),
        _goal_event("goal", "Ada Frost", team={}),
    ]
    assert _parse_goals({"keyEvents": events}) == []


def test_parse_goals_empty_for_non_soccer_payload() -> None:
    from app.providers.espn import _parse_goals

    assert _parse_goals({}) == []
    assert _parse_goals({"keyEvents": []}) == []


def test_parse_team_stats_empty_without_two_sides() -> None:
    from app.providers.espn import _parse_team_stats

    assert _parse_team_stats(None, Sport.SOCCER) == []
    assert _parse_team_stats({"teams": []}, Sport.SOCCER) == []


def test_game_summary_no_boxscore_yields_empty_periods(
    basketball_summary_no_boxscore_data: dict[str, Any],
) -> None:
    summary = _parse_game_summary(basketball_summary_no_boxscore_data, BASKETBALL_LEAGUE, "9100201")
    # A valid header with no linescores/leaders: a summary with empty
    # periods/performers (the detail modal shows scores only), not None.
    assert summary is not None
    assert summary.periods == ()
    assert summary.performers == ()
    assert summary.home_total is None
    assert summary.away_total is None


def test_game_summary_returns_none_without_header() -> None:
    assert _parse_game_summary({}, BASKETBALL_LEAGUE, "9100200") is None
    assert _parse_game_summary({"header": {}}, BASKETBALL_LEAGUE, "9100200") is None
    # Header present but no home/away competitors -> None.
    no_sides = {"header": {"competitions": [{"id": "9100200", "competitors": []}]}}
    assert _parse_game_summary(no_sides, BASKETBALL_LEAGUE, "9100200") is None


def test_game_summary_parses_highlight_clips(basketball_summary_data: dict[str, Any]) -> None:
    summary = _parse_game_summary(basketball_summary_data, BASKETBALL_LEAGUE, "9100200")
    assert summary is not None
    full, bare = summary.clips
    assert full.headline == "Lynx storm back in the fourth"
    assert full.description == "Crestfall closes on a 12-0 run to take the opener."
    assert full.duration_seconds == 58
    assert full.thumbnail_url == "https://cdn.example/clips/82000001.jpg"
    assert full.url == "https://video.example/clips/82000001"
    # A clip is web link + headline; everything else is optional.
    assert bare.headline == "Marsh drops 34 on the Gulls"
    assert bare.url == "https://video.example/clips/82000002"
    assert bare.description is None
    assert bare.duration_seconds is None
    assert bare.thumbnail_url is None


def _clip_video(clip_id: int, **overrides: Any) -> dict[str, Any]:
    """A minimal valid summary ``videos[]`` entry, fictional throughout."""
    video: dict[str, Any] = {
        "id": clip_id,
        "headline": f"Fictional highlight {clip_id}",
        "links": {"web": {"href": f"https://video.example/clips/{clip_id}"}},
    }
    video.update(overrides)
    return video


def test_game_summary_clips_skip_expired_unplayable_and_malformed() -> None:
    data = _final_summary(
        event_id="9100230",
        status_name="STATUS_FINAL",
        home_score="101",
        away_score="99",
        home_linescores=["25", "25", "25", "26"],
        away_linescores=["24", "25", "25", "25"],
    )
    data["videos"] = [
        # Already expired: the provider pulls these, so linking one 404s.
        _clip_video(1, timeRestrictions={"expirationDate": "2020-01-01T00:00Z"}),
        # No web link / no headline: nothing to show, skipped.
        _clip_video(2, links={"source": {"href": "https://media.example/2.mp4"}}),
        _clip_video(3, headline=""),
        "not-an-object",
        # Unparseable or absent expiry keeps the clip.
        _clip_video(4, timeRestrictions={"expirationDate": "whenever"}),
        _clip_video(5, timeRestrictions="not-an-object"),
        _clip_video(6),
    ]
    summary = _parse_game_summary(data, BASKETBALL_LEAGUE, "9100230")
    assert summary is not None
    assert [clip.url for clip in summary.clips] == [
        "https://video.example/clips/4",
        "https://video.example/clips/5",
        "https://video.example/clips/6",
    ]


def test_game_summary_clips_capped() -> None:
    data = _final_summary(
        event_id="9100231",
        status_name="STATUS_FINAL",
        home_score="101",
        away_score="99",
        home_linescores=["25", "25", "25", "26"],
        away_linescores=["24", "25", "25", "25"],
    )
    data["videos"] = [_clip_video(clip_id) for clip_id in range(20)]
    summary = _parse_game_summary(data, BASKETBALL_LEAGUE, "9100231")
    assert summary is not None
    assert len(summary.clips) == 12
    assert summary.clips[0].url == "https://video.example/clips/0"
    assert summary.clips[-1].url == "https://video.example/clips/11"


def test_game_summary_hockey_period_labels() -> None:
    data = _final_summary(
        event_id="9500200",
        status_name="STATUS_FINAL",
        home_score="2",
        away_score="1",
        home_linescores=["1", "1", "0"],
        away_linescores=["1", "0", "0"],
    )
    summary = _parse_game_summary(data, HOCKEY_LEAGUE, "9500200")
    assert summary is not None
    assert [p.label for p in summary.periods] == ["P1", "P2", "P3"]
    assert [(p.home, p.away) for p in summary.periods] == [(1, 1), (1, 0), (0, 0)]
    assert summary.home_total == 2
    assert summary.away_total == 1


def _shootout_summary(event_periods: list[int], kicks: tuple[int, int] | None = (4, 3)) -> Any:
    """A 1-1 soccer match settled on penalties, with events in some periods."""
    data = _final_summary(
        event_id="9400300",
        status_name="STATUS_FINAL_PEN",
        home_score="1",
        away_score="1",
        home_linescores=["1", "0", "0", "0", "4"],
        away_linescores=["0", "1", "0", "0", "3"],
    )
    data["keyEvents"] = [{"period": {"number": number}} for number in event_periods]
    if kicks is not None:
        home, away = data["header"]["competitions"][0]["competitors"]
        home["shootoutScore"], away["shootoutScore"] = map(float, kicks)
    return data


def test_game_summary_soccer_shootout_after_extra_time() -> None:
    data = _shootout_summary([1, 2, 3, 4, 5])
    summary = _parse_game_summary(data, SOCCER_LEAGUE, "9400300")
    assert summary is not None
    assert [p.label for p in summary.periods] == ["1st", "2nd", "ET", "ET2", "Pens"]
    assert (summary.periods[-1].home, summary.periods[-1].away) == (4, 3)
    # The kicks do not count towards the score.
    assert (summary.home_total, summary.away_total) == (1, 1)


def test_game_summary_soccer_shootout_without_extra_time() -> None:
    """ESPN sends extra time as zeros in a cup that has none."""
    summary = _parse_game_summary(_shootout_summary([1, 2, 5]), SOCCER_LEAGUE, "9400300")
    assert summary is not None
    assert [(p.label, p.home, p.away) for p in summary.periods] == [
        ("1st", 1, 0),
        ("2nd", 0, 1),
        ("Pens", 4, 3),
    ]


@pytest.mark.parametrize("event_periods", [[], [1, 2]])
def test_game_summary_soccer_keeps_extra_time_it_cannot_rule_out(event_periods: list[int]) -> None:
    summary = _parse_game_summary(_shootout_summary(event_periods), SOCCER_LEAGUE, "9400300")
    assert summary is not None
    assert [p.label for p in summary.periods] == ["1st", "2nd", "ET", "ET2", "Pens"]


def test_game_summary_soccer_shootout_counts_the_kicks_alone() -> None:
    """Some competitions add the goals to the fifth entry of the line score."""
    data = _shootout_summary([1, 2, 5], kicks=(3, 2))
    summary = _parse_game_summary(data, SOCCER_LEAGUE, "9400300")
    assert summary is not None
    assert (summary.periods[-1].home, summary.periods[-1].away) == (3, 2)
    # Without the separate count, the entry is what there is.
    summary = _parse_game_summary(_shootout_summary([1, 2, 5], None), SOCCER_LEAGUE, "9400300")
    assert summary is not None
    assert (summary.periods[-1].home, summary.periods[-1].away) == (4, 3)


def test_game_summary_soccer_extra_time_without_a_shootout() -> None:
    data = _final_summary(
        event_id="9400301",
        status_name="STATUS_FINAL_AET",
        home_score="2",
        away_score="1",
        home_linescores=["1", "0", "0", "1"],
        away_linescores=["0", "1", "0", "0"],
    )
    summary = _parse_game_summary(data, SOCCER_LEAGUE, "9400301")
    assert summary is not None
    assert [p.label for p in summary.periods] == ["1st", "2nd", "ET", "ET2"]


def test_game_summary_basketball_overtime_label() -> None:
    data = _final_summary(
        event_id="9100210",
        status_name="STATUS_FINAL",
        home_score="120",
        away_score="118",
        home_linescores=["28", "24", "31", "25", "12"],
        away_linescores=["26", "30", "22", "30", "10"],
    )
    summary = _parse_game_summary(data, BASKETBALL_LEAGUE, "9100210")
    assert summary is not None
    # A fifth column past the four regulation quarters is overtime.
    assert [p.label for p in summary.periods] == ["Q1", "Q2", "Q3", "Q4", "OT"]


def test_game_summary_baseball_inning_columns_pad_short_side() -> None:
    # The home side, ahead, skips the bottom of the 9th: 8 home / 9 away.
    data = _final_summary(
        event_id="9300210",
        status_name="STATUS_FINAL",
        home_score="4",
        away_score="2",
        home_linescores=["1", "0", "0", "1", "0", "0", "1", "1"],
        away_linescores=["0", "0", "1", "0", "1", "0", "0", "0", "0"],
    )
    summary = _parse_game_summary(data, BASEBALL_LEAGUE, "9300210")
    assert summary is not None
    assert [p.label for p in summary.periods] == [str(n) for n in range(1, 10)]
    # The missing home half-inning is padded with 0.
    assert summary.periods[-1].home == 0
    assert summary.periods[-1].away == 0


async def test_provider_get_game_summary_parses_fixture(
    basketball_summary_data: dict[str, Any],
) -> None:
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        return basketball_summary_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    summary = await provider.get_game_summary(BASKETBALL_LEAGUE, "9100200")
    assert calls == [{"event": "9100200"}]
    assert summary is not None
    assert summary.game_id == "espn:9100200"
    assert len(summary.periods) == 4


async def test_provider_get_game_summary_returns_none_on_http_failure() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.ConnectError("summary endpoint down")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    # Never raises: an HTTP failure degrades to None.
    assert await provider.get_game_summary(BASKETBALL_LEAGUE, "9100200") is None


async def test_provider_get_game_summary_none_for_individual_sports() -> None:
    provider = EspnProvider()
    called = False

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        nonlocal called
        called = True
        return {}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    # Tennis/MMA have no reliable summary endpoint: None without any fetch.
    assert await provider.get_game_summary(TENNIS_LEAGUE, "9700001") is None
    assert await provider.get_game_summary(MMA_LEAGUE, "9700002") is None
    assert called is False


async def test_get_game_summary_propagates_transient_but_swallows_404() -> None:
    from app.providers.http_util import TransientProviderError

    provider = EspnProvider()

    async def transient(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise TransientProviderError("summary endpoint timed out")

    provider._get_json = transient  # type: ignore[method-assign]
    # A sustained transient outage now propagates so the breaker counts it: it
    # is not an httpx error, so the method's `except httpx.HTTPError` won't
    # swallow it (the ESPN side of the dead-breaker fix).
    with pytest.raises(TransientProviderError):
        await provider.get_game_summary(BASKETBALL_LEAGUE, "9100200")

    async def not_found(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.HTTPStatusError(
            "404",
            request=httpx.Request("GET", "http://x"),
            response=httpx.Response(404),
        )

    provider._get_json = not_found  # type: ignore[method-assign]
    # A genuine not-found still degrades to None (no breaker hit).
    assert await provider.get_game_summary(BASKETBALL_LEAGUE, "9100200") is None


# ---------------------------------------------------------------------------
# Win-probability series + play-by-play (on the game summary)
# ---------------------------------------------------------------------------


def test_parse_win_probability_scales_and_orders() -> None:
    data = {
        "winprobability": [
            {"homeWinPercentage": 0.5},
            {"homeWinPercentage": 0.62},
            {"homeWinPercentage": 0.31},
        ]
    }
    assert _parse_win_probability(data) == (50.0, 62.0, 31.0)


def test_parse_win_probability_empty() -> None:
    assert _parse_win_probability({}) == ()
    assert _parse_win_probability({"winprobability": []}) == ()
    assert _parse_win_probability("nope") == ()


def test_parse_win_probability_downsamples_long_series() -> None:
    data = {"winprobability": [{"homeWinPercentage": i / 1000} for i in range(1000)]}
    out = _parse_win_probability(data)
    assert len(out) == 160
    assert out[0] == 0.0
    assert out[-1] == round(999 / 1000 * 100, 1)  # last point preserved


def test_play_period_label() -> None:
    assert _play_period_label({"displayValue": "5th Inning"}) == "5th Inning"
    assert _play_period_label({"type": "Bottom", "number": 5}) == "Bottom 5"
    assert _play_period_label({}) == ""


def test_parse_plays_soccer_keyevents() -> None:
    data = {
        "keyEvents": [
            {
                "type": {"text": "Goal"},
                "text": "Goal! Larkmoor Albion 1, Coldstream 0",
                "scoringPlay": True,
                "period": {"number": 1, "displayValue": "1st Half"},
                "clock": {"displayValue": "23'"},
                "team": {"displayName": "Larkmoor Albion"},
            },
            {
                "type": {"text": "Yellow Card"},
                "text": "Booking",
                "scoringPlay": False,
                "period": {"displayValue": "2nd Half"},
            },
        ]
    }
    plays = _parse_plays(data, Sport.SOCCER)
    assert len(plays) == 2
    assert plays[0].scoring is True
    assert plays[0].clock == "23'"
    assert plays[0].team == "Larkmoor Albion"
    assert plays[1].scoring is False
    assert plays[1].period_label == "2nd Half"


def test_parse_plays_us_sport_scoring_plays() -> None:
    data = {
        "scoringPlays": [
            {
                "text": "Home run to deep center",
                "period": {"displayValue": "3rd Inning"},
                "homeScore": 0,
                "awayScore": 2,
                "scoringPlay": True,
                "team": {"displayName": "Meridian Mallards"},
            }
        ]
    }
    plays = _parse_plays(data, Sport.BASEBALL)
    assert len(plays) == 1
    assert plays[0].home_score == 0
    assert plays[0].away_score == 2
    assert plays[0].scoring is True


def test_parse_plays_us_sport_falls_back_to_scoring_filter() -> None:
    data = {
        "plays": [
            {"text": "Strike", "scoringPlay": False, "period": {"displayValue": "1st"}},
            {
                "text": "RBI single",
                "scoringPlay": True,
                "period": {"displayValue": "5th"},
                "homeScore": 1,
                "awayScore": 0,
            },
        ]
    }
    plays = _parse_plays(data, Sport.BASEBALL)
    assert [p.text for p in plays] == ["RBI single"]


def test_parse_plays_empty() -> None:
    assert _parse_plays({}, Sport.BASKETBALL) == []
    assert _parse_plays({"keyEvents": []}, Sport.SOCCER) == []


# ---------------------------------------------------------------------------
# Odds + win-probability (pickcenter + predictor)
# ---------------------------------------------------------------------------

# Fictional sportsbook name — sample data never names a real book.
_PICKCENTER_SAMPLE = {
    "pickcenter": [
        {
            "provider": {"name": "Summit Sportsbook"},
            "details": "CRS -150",
            "spread": -2.5,
            "overUnder": 7.5,
            "homeTeamOdds": {"moneyLine": -150, "favorite": True},
            "awayTeamOdds": {"moneyLine": 130, "favorite": False},
        }
    ]
}

_PREDICTOR_SAMPLE = {
    "homeTeam": {"statistics": [{"name": "gameProjection", "displayValue": "63.0"}]},
    "awayTeam": {"statistics": [{"name": "gameProjection", "displayValue": "37.0"}]},
}


def test_parse_pickcenter_reads_line() -> None:
    provider, details, home_ml, away_ml, spread, over_under = _parse_pickcenter(_PICKCENTER_SAMPLE)
    assert provider == "Summit Sportsbook"
    assert details == "CRS -150"
    assert home_ml == -150
    assert away_ml == 130
    assert spread == -2.5
    assert over_under == 7.5


def test_parse_pickcenter_empty_or_malformed() -> None:
    # Soccer commonly returns an empty/absent pickcenter — every field None.
    assert _parse_pickcenter({"pickcenter": []}) == (None,) * 6
    assert _parse_pickcenter({"pickcenter": [None]}) == (None,) * 6
    assert _parse_pickcenter({}) == (None,) * 6
    assert _parse_pickcenter("nope") == (None,) * 6


def test_parse_predictor_reads_projection() -> None:
    assert _parse_predictor(_PREDICTOR_SAMPLE) == (63.0, 37.0)


def test_parse_predictor_missing_degrades() -> None:
    assert _parse_predictor({}) == (None, None)
    assert _parse_predictor({"homeTeam": {"statistics": []}}) == (None, None)


def test_core_event_path_inserts_leagues_segment() -> None:
    # The core API addresses a league with a `leagues` segment the site API
    # omits — `provider_key` carries the site form, so this MUST re-insert it
    # or the predictor endpoint 404s (no win-probability). Regression guard.
    assert _core_event_path("baseball/mlb") == "baseball/leagues/mlb"
    assert _core_event_path("soccer/fifa.world") == "soccer/leagues/fifa.world"


async def test_provider_get_game_odds_combines_line_and_projection() -> None:
    provider = EspnProvider()
    seen_urls: list[str] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        seen_urls.append(url)
        if "predictor" in url:
            return _PREDICTOR_SAMPLE
        return _PICKCENTER_SAMPLE

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    odds = await provider.get_game_odds(BASKETBALL_LEAGUE, "9100200")
    assert odds is not None
    assert odds.provider == "Summit Sportsbook"
    assert odds.home_moneyline == -150
    assert odds.away_moneyline == 130
    assert odds.spread == -2.5
    assert odds.over_under == 7.5
    assert odds.home_win_pct == 63.0
    assert odds.away_win_pct == 37.0
    # The predictor URL hits the core API with the `/leagues/` segment.
    predictor_url = next(u for u in seen_urls if "predictor" in u)
    assert "/basketball/leagues/crestline/" in predictor_url
    assert "sports.core.api.espn.com" in predictor_url


async def test_provider_get_game_odds_none_for_individual_sports() -> None:
    provider = EspnProvider()
    called = False

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        nonlocal called
        called = True
        return {}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    assert await provider.get_game_odds(TENNIS_LEAGUE, "9700001") is None
    assert await provider.get_game_odds(MMA_LEAGUE, "9700002") is None
    assert called is False


async def test_provider_get_game_odds_predictor_404_keeps_line() -> None:
    """A missing projection (404) still yields the betting line."""
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        if "predictor" in url:
            raise httpx.HTTPStatusError(
                "404",
                request=httpx.Request("GET", "http://x"),
                response=httpx.Response(404),
            )
        return _PICKCENTER_SAMPLE

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    odds = await provider.get_game_odds(BASKETBALL_LEAGUE, "9100200")
    assert odds is not None
    assert odds.home_moneyline == -150
    assert odds.home_win_pct is None
    assert odds.away_win_pct is None


async def test_provider_get_game_odds_soccer_line_absent_uses_projection() -> None:
    """No pickcenter (typical soccer) but a projection — odds carry win-prob only."""
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        if "predictor" in url:
            return _PREDICTOR_SAMPLE
        return {"pickcenter": []}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    odds = await provider.get_game_odds(SOCCER_LEAGUE, "9200300")
    assert odds is not None
    assert odds.provider is None
    assert odds.home_moneyline is None
    assert odds.home_win_pct == 63.0


async def test_provider_get_game_odds_all_empty_is_none() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        return {}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    assert await provider.get_game_odds(BASKETBALL_LEAGUE, "9100200") is None


async def test_provider_get_game_odds_propagates_transient() -> None:
    from app.providers.http_util import TransientProviderError

    provider = EspnProvider()

    async def transient(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise TransientProviderError("odds endpoint timed out")

    provider._get_json = transient  # type: ignore[method-assign]
    with pytest.raises(TransientProviderError):
        await provider.get_game_odds(BASKETBALL_LEAGUE, "9100200")


async def test_provider_get_game_odds_propagates_access_denial() -> None:
    """A refused summary is not "no line".

    With the summary host answering 403 the betting line cannot be read, and
    a ``None`` here is cached by the odds route as that game's "no line" for
    ten minutes while the breaker records a success.  The predictor's 404 is
    its ordinary "no projection" and must not hide the denial.
    """
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        if "predictor" in url:
            raise httpx.HTTPStatusError(
                "404",
                request=httpx.Request("GET", "http://x"),
                response=httpx.Response(404),
            )
        raise ProviderAccessError("espn GET http://x -> 403: access denied")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    with pytest.raises(ProviderAccessError):
        await provider.get_game_odds(BASKETBALL_LEAGUE, "9100200")


# ---------------------------------------------------------------------------
# Standings
# ---------------------------------------------------------------------------


def _standing_entry(name: str, stats: dict[str, float]) -> dict[str, Any]:
    return {
        "team": {"displayName": name},
        "stats": [{"name": key, "value": value} for key, value in stats.items()],
    }


def test_parse_standings_soccer_fields() -> None:
    data = {
        "season": {"displayName": "2026"},
        "children": [
            {
                "standings": {
                    "entries": [
                        _standing_entry(
                            "Larkmoor Albion",
                            {
                                "rank": 2,
                                "wins": 10,
                                "losses": 4,
                                "ties": 6,
                                "points": 36,
                                "pointDifferential": 11,
                            },
                        ),
                        _standing_entry(
                            "Pellwick Rangers",
                            {
                                "rank": 1,
                                "wins": 13,
                                "losses": 3,
                                "ties": 4,
                                "points": 43,
                                "pointDifferential": 19,
                            },
                        ),
                        "not-an-entry",
                    ]
                }
            }
        ],
    }
    standings = _parse_standings(data, SOCCER_LEAGUE)
    assert standings.league_id == SOCCER_LEAGUE.id
    assert standings.season == "2026"
    assert [row.team_name for row in standings.rows] == [
        "Pellwick Rangers",
        "Larkmoor Albion",
    ]
    assert [row.rank for row in standings.rows] == [1, 2]
    # A nameless child block carries no group label.
    assert all(row.group is None for row in standings.rows)
    top = standings.rows[0]
    assert (top.wins, top.losses, top.draws, top.points, top.goal_diff) == (13, 3, 4, 43, 19)
    assert top.win_pct is None and top.games_back is None


def test_parse_standings_carries_team_logo_abbr_color() -> None:
    # Every row carries its crest/abbr/color (from entry.team) so the table
    # shows logos for all teams, not just the followed handful.
    data = {
        "standings": {
            "entries": [
                {
                    "team": {
                        "id": "501",
                        "displayName": "Gravenford Owls",
                        "abbreviation": "GVO",
                        "color": "1d428a",
                        "logos": [{"href": "https://cdn.example/gvo.png", "rel": ["default"]}],
                    },
                    "stats": [
                        {"name": "rank", "value": 1},
                        {"name": "wins", "value": 30},
                        {"name": "losses", "value": 10},
                    ],
                },
            ]
        }
    }
    standings = _parse_standings(data, BASKETBALL_LEAGUE)
    row = standings.rows[0]
    assert row.logo_url == "https://cdn.example/gvo.png"
    assert row.abbreviation == "GVO"
    assert row.color == "#1d428a"  # bare hex normalized to "#"-prefixed


def test_parse_standings_basketball_fields() -> None:
    data = {
        "standings": {
            "entries": [
                _standing_entry(
                    "Gravenford Owls",
                    {"rank": 1, "wins": 30, "losses": 10, "winPercent": 0.75, "gamesBehind": 0.0},
                ),
                _standing_entry(
                    "Telmark Foxes",
                    {"rank": 2, "wins": 26, "losses": 14, "winPercent": 0.65, "gamesBehind": 4.0},
                ),
            ]
        }
    }
    standings = _parse_standings(data, BASKETBALL_LEAGUE)
    assert [row.rank for row in standings.rows] == [1, 2]
    # The un-nested top-level standings block carries no group.
    assert all(row.group is None for row in standings.rows)
    second = standings.rows[1]
    assert second.win_pct == 0.65
    assert second.games_back == 4.0
    assert second.draws is None and second.points is None and second.goal_diff is None


def test_parse_standings_groups_from_children_names() -> None:
    data = {
        "season": {"displayName": "2026"},
        "children": [
            {
                "name": "Eastreach Conference",
                "abbreviation": "ER",
                "standings": {
                    "entries": [
                        _standing_entry(
                            "Gravenford Owls",
                            {"rank": 2, "wins": 26, "losses": 14, "winPercent": 0.65},
                        ),
                        _standing_entry(
                            "Telmark Foxes",
                            {"rank": 1, "wins": 30, "losses": 10, "winPercent": 0.75},
                        ),
                    ]
                },
            },
            {
                "name": "Westmark Conference",
                "abbreviation": "WM",
                "standings": {
                    "entries": [
                        _standing_entry(
                            "Wrenfield Stags",
                            {"rank": 1, "wins": 28, "losses": 12, "winPercent": 0.7},
                        ),
                        _standing_entry(
                            "Dunwick Spires",
                            {"rank": 2, "wins": 22, "losses": 18, "winPercent": 0.55},
                        ),
                    ]
                },
            },
        ],
    }
    standings = _parse_standings(data, BASKETBALL_LEAGUE)
    # Flattened group-by-group in payload order, rank-sorted within each.
    assert [(row.group, row.rank, row.team_name) for row in standings.rows] == [
        ("Eastreach Conference", 1, "Telmark Foxes"),
        ("Eastreach Conference", 2, "Gravenford Owls"),
        ("Westmark Conference", 1, "Wrenfield Stags"),
        ("Westmark Conference", 2, "Dunwick Spires"),
    ]


def test_parse_standings_mixed_top_level_and_children_blocks() -> None:
    data = {
        "standings": {
            "entries": [
                _standing_entry("Bellharbor Manticores", {"rank": 1, "wins": 31, "losses": 9})
            ]
        },
        "children": [
            {
                "abbreviation": "ER",  # no name: abbreviation is the fallback
                "standings": {
                    "entries": [
                        _standing_entry("Telmark Foxes", {"rank": 1, "wins": 30, "losses": 10})
                    ]
                },
            }
        ],
    }
    standings = _parse_standings(data, BASKETBALL_LEAGUE)
    assert [(row.group, row.rank, row.team_name) for row in standings.rows] == [
        (None, 1, "Bellharbor Manticores"),
        ("ER", 1, "Telmark Foxes"),
    ]


def test_parse_standings_hockey_two_conferences() -> None:
    """Hockey rows: W/L/OTL/points, playoffSeed rank, conference groups."""
    summary_stats = [
        # Null-valued summary stats as live NHL payloads carry them
        # ("overall" has value null + a non-numeric displayValue).
        {"name": "overall", "value": None, "displayValue": "53-22-7, 113 PTS"},
    ]
    glacierport = _standing_entry(
        "Glacierport Narwhals",
        {"playoffSeed": 1, "wins": 53, "losses": 22, "otLosses": 7, "points": 113},
    )
    glacierport["stats"].extend(summary_stats)
    embermont = _standing_entry(
        "Embermont Yetis",
        # The same value also arrives under "overtimeLosses"; either
        # spelling must be accepted.
        {"playoffSeed": 2, "wins": 48, "losses": 26, "overtimeLosses": 8, "points": 104},
    )
    data = {
        "season": {"displayName": "2025-26"},
        "children": [
            {
                "name": "Eastreach Conference",
                "abbreviation": "ER",
                "standings": {"entries": [embermont, glacierport]},
            },
            {
                "name": "Westmark Conference",
                "abbreviation": "WM",
                "standings": {
                    "entries": [
                        _standing_entry(
                            "Frosthelm Wardens",
                            {
                                "playoffSeed": 1,
                                "wins": 50,
                                "losses": 24,
                                "otLosses": 8,
                                "points": 108,
                            },
                        )
                    ]
                },
            },
        ],
    }
    standings = _parse_standings(data, HOCKEY_LEAGUE)
    assert standings.season == "2025-26"
    assert [(row.group, row.rank, row.team_name) for row in standings.rows] == [
        ("Eastreach Conference", 1, "Glacierport Narwhals"),
        ("Eastreach Conference", 2, "Embermont Yetis"),
        ("Westmark Conference", 1, "Frosthelm Wardens"),
    ]
    top = standings.rows[0]
    assert (top.wins, top.losses, top.ot_losses, top.points) == (53, 22, 7, 113)
    assert top.draws is None and top.win_pct is None and top.games_back is None
    second = standings.rows[1]
    assert second.ot_losses == 8  # via the "overtimeLosses" spelling
    assert second.points == 104


def test_parse_standings_football_ties() -> None:
    data = {
        "season": {"displayName": "2026"},
        "children": [
            {
                "name": "Harvest Conference",
                "standings": {
                    "entries": [
                        _standing_entry(
                            "Cinderfall Drakes",
                            {
                                "playoffSeed": 2,
                                "wins": 10,
                                "losses": 6,
                                "ties": 1,
                                "winPercent": 0.618,
                            },
                        ),
                        _standing_entry(
                            "Harrowgate Plowmen",
                            {
                                "playoffSeed": 1,
                                "wins": 13,
                                "losses": 4,
                                "ties": 0,
                                "winPercent": 0.765,
                            },
                        ),
                        # No winPercent stat: derived with ties as half-wins.
                        _standing_entry(
                            "Mossbridge Anvils",
                            {"playoffSeed": 3, "wins": 8, "losses": 8, "ties": 1},
                        ),
                    ]
                },
            }
        ],
    }
    standings = _parse_standings(data, FOOTBALL_LEAGUE)
    assert [(row.rank, row.team_name) for row in standings.rows] == [
        (1, "Harrowgate Plowmen"),
        (2, "Cinderfall Drakes"),
        (3, "Mossbridge Anvils"),
    ]
    assert all(row.group == "Harvest Conference" for row in standings.rows)
    top = standings.rows[0]
    assert (top.wins, top.losses, top.draws, top.win_pct) == (13, 4, 0, 0.765)
    assert top.points is None and top.ot_losses is None and top.games_back is None
    derived = standings.rows[2]
    assert derived.draws == 1
    assert derived.win_pct == 0.5  # (8 + 0.5) / 17


def test_parse_standings_inline_subgroup_when_only_one_level() -> None:
    """A child whose own entries are the table -> group set, subgroup None
    (the single-level shape: today's conference-only / one-table leagues)."""
    data = {
        "season": {"displayName": "2026"},
        "children": [
            {
                "name": "English Premier League 2025-2026",
                "standings": {
                    "entries": [
                        _standing_entry("Pellwick Rangers", {"rank": 1, "wins": 13, "losses": 3})
                    ]
                },
            }
        ],
    }
    standings = _parse_standings(data, SOCCER_LEAGUE)
    assert [(row.group, row.subgroup, row.team_name) for row in standings.rows] == [
        ("English Premier League 2025-2026", None, "Pellwick Rangers")
    ]


def test_parse_standings_division_nested_children_of_children() -> None:
    """``?level=3`` shape: conference children carry division children.

    Each row gets group=conference + subgroup=division, ranks restart per
    the finest (division) grouping, and groups stay in payload order.
    """
    with (FIXTURES / "espn_basketball_standings_divisions.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    standings = _parse_standings(data, BASKETBALL_LEAGUE)
    assert standings.season == "2025-26"
    assert [(row.group, row.subgroup, row.rank, row.team_name) for row in standings.rows] == [
        ("Eastreach Conference", "Tidewater Division", 1, "Telmark Foxes"),
        ("Eastreach Conference", "Tidewater Division", 2, "Gravenford Owls"),
        ("Eastreach Conference", "Highland Division", 1, "Bellharbor Manticores"),
        ("Eastreach Conference", "Highland Division", 2, "Marrow Creek Bisons"),
        ("Westmark Conference", "Sandsea Division", 1, "Wrenfield Stags"),
        ("Westmark Conference", "Sandsea Division", 2, "Dunwick Spires"),
        ("Westmark Conference", "Summit Division", 1, "Ironvale Cougars"),
    ]
    # The empty conference-level ``standings.entries`` produce no rows; only
    # the division (finest) tables are flattened.
    assert all(row.subgroup is not None for row in standings.rows)


def test_parse_standings_season_is_the_tables_not_the_leagues() -> None:
    """The label is the season of the rows, not the league's current season.

    Once a regular season ends the payload's top-level ``season`` moves on
    to the next one (2027 here) while the table is still the finished
    season's: its division blocks say 2026 and hold the final records.
    """
    with (FIXTURES / "espn_baseball_standings_postseason.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    assert data["season"]["displayName"] == "2027"
    standings = _parse_standings(data, BASEBALL_LEAGUE)
    assert standings.season == "2026"
    assert [
        (row.group, row.subgroup, row.rank, row.team_name, row.wins, row.losses)
        for row in standings.rows
    ] == [
        ("Lantern League", "Lantern League East", 1, "Dunmore Lamplighters", 97, 65),
        ("Lantern League", "Lantern League East", 2, "Saltmarsh Herons", 91, 71),
        ("Pennant League", "Pennant League Central", 1, "Harrowgate Millers", 103, 59),
        ("Pennant League", "Pennant League Central", 2, "Quillfield Barnstormers", 89, 73),
    ]


_NEXT_SEASON = {"year": 2028, "displayName": "2027-28"}
_SEASON_LIST = [_NEXT_SEASON, {"year": 2027, "displayName": "2026-27"}]


@pytest.mark.parametrize(
    ("payload", "tables", "expected"),
    [
        # The block's own name wins, and is kept whole: a soccer label is
        # a sentence the frontend reads the leading year range from.
        (
            {"season": _NEXT_SEASON},
            [{"season": 2026, "seasonDisplayName": "2026-27 Harborline Soccer Circuit"}],
            "2026-27 Harborline Soccer Circuit",
        ),
        # Only the year key on the block: named by the payload's season
        # object for that year, wherever it sits.
        ({"season": _NEXT_SEASON, "seasons": _SEASON_LIST}, [{"season": 2027}], "2026-27"),
        ({"season": _NEXT_SEASON}, [{"season": 2028}], "2027-28"),
        # ...and the bare year when nothing names it.
        ({"season": _NEXT_SEASON, "seasons": "nope"}, [{"season": 2026}], "2026"),
        # A block with rows speaks before an empty one.
        (
            {},
            [
                {"seasonDisplayName": "2027", "entries": []},
                {"seasonDisplayName": "2026", "entries": [{}]},
            ],
            "2026",
        ),
        # No block says: the top-level season, then the first of the list.
        ({"season": _NEXT_SEASON, "seasons": _SEASON_LIST}, [{"entries": [{}]}], "2027-28"),
        ({"season": 2026}, [], "2026"),
        ({"season": {}, "seasons": _SEASON_LIST}, [], "2027-28"),
    ],
)
def test_parse_season_prefers_the_standings_blocks(
    payload: dict[str, Any], tables: list[dict[str, Any]], expected: str
) -> None:
    assert _parse_season(payload, tables) == expected


async def test_get_standings_requests_division_depth() -> None:
    """``get_standings`` asks ESPN for division depth (``level=3``)."""
    provider = EspnProvider()
    calls: list[tuple[str, dict[str, str] | None]] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append((url, params))
        with (FIXTURES / "espn_basketball_standings_divisions.json").open(
            encoding="utf-8"
        ) as handle:
            return json.load(handle)

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    standings = await provider.get_standings(BASKETBALL_LEAGUE)
    assert calls and calls[0][1] == {"level": "3"}
    assert standings.rows[0].subgroup == "Tidewater Division"


# ---------------------------------------------------------------------------
# Roster
# ---------------------------------------------------------------------------


def test_parse_roster_grouped_athletes_and_injuries() -> None:
    team = Team(
        id="gravenford-owls",
        league_id=BASKETBALL_LEAGUE.id,
        name="Gravenford Owls",
        abbreviation="GRV",
        provider_key="41",
    )
    data = {
        "athletes": [
            {
                "position": "guards",
                "items": [
                    {
                        "id": 8001,
                        "fullName": "Orin Latchford",
                        "jersey": "7",
                        "position": {"abbreviation": "PG"},
                        "injuries": [],
                    },
                    {
                        "id": 8002,
                        "fullName": "Bram Hollowell",
                        "jersey": 23,
                        "position": {"abbreviation": "SG"},
                        "injuries": [{"status": "Out", "details": {"type": "Ankle"}}],
                    },
                ],
            },
            {
                "id": 8003,
                "fullName": "Cassius Wrenmore",
                "jersey": "31",
                "position": {"abbreviation": "C"},
                "injuries": [{"status": "Day-To-Day"}],
            },
            {"jersey": "99"},
        ]
    }
    roster = _parse_roster(data, BASKETBALL_LEAGUE, team)
    assert roster.team_id == team.id
    assert len(roster.players) == 3  # the id/name-less athlete is skipped

    by_id = {player.id: player for player in roster.players}
    assert by_id["espn:8001"].status is PlayerStatus.ACTIVE
    assert by_id["espn:8001"].status_detail is None
    assert by_id["espn:8001"].jersey_number == "7"

    assert by_id["espn:8002"].status is PlayerStatus.OUT
    assert by_id["espn:8002"].status_detail == "Out - Ankle"
    assert by_id["espn:8002"].jersey_number == "23"

    assert by_id["espn:8003"].status is PlayerStatus.DAY_TO_DAY
    assert by_id["espn:8003"].status_detail == "Day-To-Day"


def test_parse_roster_injuries_win_over_active_status_type() -> None:
    """NHL/NFL rosters keep ``status.type`` "active" while ``injuries[]``
    says otherwise (verified live); the injury list must win."""
    team = Team(
        id="glacierport-narwhals",
        league_id=HOCKEY_LEAGUE.id,
        name="Glacierport Narwhals",
        abbreviation="GPN",
        provider_key="301",
    )
    active_status = {"id": "1", "name": "Active", "type": "active", "abbreviation": "Active"}
    data = {
        "athletes": [
            {
                "position": "Centers",
                "items": [
                    {
                        "id": 8101,
                        "fullName": "Anders Velkstrom",
                        "jersey": "19",
                        "position": {"abbreviation": "C"},
                        "status": active_status,
                        # NHL injury entries carry no details dict.
                        "injuries": [{"status": "Out", "date": "2026-06-01T17:21Z"}],
                    },
                    {
                        "id": 8102,
                        "fullName": "Marek Tindwall",
                        "jersey": "8",
                        "position": {"abbreviation": "D"},
                        "status": active_status,
                        "injuries": [{"status": "Questionable", "date": "2026-06-10T15:08Z"}],
                    },
                    {
                        "id": 8103,
                        "fullName": "Joren Aspvik",
                        "jersey": "31",
                        "position": {"abbreviation": "G"},
                        "status": active_status,
                        "injuries": [{"status": "Injured Reserve", "date": "2026-05-12T11:00Z"}],
                    },
                ],
            }
        ]
    }
    roster = _parse_roster(data, HOCKEY_LEAGUE, team)
    by_id = {player.id: player for player in roster.players}

    assert by_id["espn:8101"].status is PlayerStatus.OUT
    assert by_id["espn:8101"].status_detail == "Out"

    assert by_id["espn:8102"].status is PlayerStatus.DAY_TO_DAY
    assert by_id["espn:8102"].status_detail == "Questionable"

    assert by_id["espn:8103"].status is PlayerStatus.INJURED
    assert by_id["espn:8103"].status_detail == "Injured Reserve"


def test_parse_roster_status_type_fallback_without_injuries() -> None:
    """With no injuries[] entry, a non-active ``status.type`` still maps."""
    team = Team(
        id="harrowgate-plowmen",
        league_id=FOOTBALL_LEAGUE.id,
        name="Harrowgate Plowmen",
        abbreviation="HGP",
        provider_key="401",
    )
    data = {
        "athletes": [
            {
                "id": 8201,
                "fullName": "Corwin Bramleigh",
                "status": {"id": "5", "name": "Day-To-Day", "type": "day-to-day"},
                "injuries": [],
            },
            {
                "id": 8202,
                "fullName": "Stellan Mossworth",
                "status": {"id": "3", "name": "Injured Reserve", "type": "injured-reserve"},
            },
            {
                "id": 8203,
                "fullName": "Tobias Fenncroft",
                "status": {"id": "1", "name": "Active", "type": "active"},
                "injuries": [],
            },
        ]
    }
    roster = _parse_roster(data, FOOTBALL_LEAGUE, team)
    by_id = {player.id: player for player in roster.players}

    assert by_id["espn:8201"].status is PlayerStatus.DAY_TO_DAY
    assert by_id["espn:8201"].status_detail == "Day-To-Day"

    assert by_id["espn:8202"].status is PlayerStatus.INJURED
    assert by_id["espn:8202"].status_detail == "Injured Reserve"

    assert by_id["espn:8203"].status is PlayerStatus.ACTIVE
    assert by_id["espn:8203"].status_detail is None


# ---------------------------------------------------------------------------
# Player stat lines (athlete "overview" -> Player.stat_line)
# ---------------------------------------------------------------------------


def test_format_stat_line_per_sport() -> None:
    # Basketball: PPG · REB · AST, in roster order.
    assert (
        _format_stat_line(
            Sport.BASKETBALL,
            {"avgPoints": "24.1", "avgRebounds": "7.8", "avgAssists": "5.2"},
        )
        == "24.1 PPG · 7.8 REB · 5.2 AST"
    )
    # Hockey: G · A · PTS.
    assert (
        _format_stat_line(Sport.HOCKEY, {"goals": "31", "assists": "44", "points": "75"})
        == "31 G · 44 A · 75 PTS"
    )
    # Baseball batter: AVG (derived from hits/at-bats) · HR · RBI.
    assert (
        _format_stat_line(
            Sport.BASEBALL,
            {"hits": "162", "atBats": "557", "homeRuns": "22", "RBIs": "74"},
        )
        == ".291 AVG · 22 HR · 74 RBI"
    )
    # Baseball pitcher: ERA · K, ERA derived from earned runs over innings
    # (``178.0`` IP, 62 ER -> 3.13; no ``atBats`` -> not read as a batter).
    assert (
        _format_stat_line(
            Sport.BASEBALL,
            {"innings": "178.0", "earnedRuns": "62", "strikeouts": "178", "homeRuns": "18"},
        )
        == "3.13 ERA · 178 K"
    )
    # ESPN-supplied ERA is used verbatim when present.
    assert (
        _format_stat_line(Sport.BASEBALL, {"innings": "200.0", "ERA": "3.12", "strikeouts": "210"})
        == "3.12 ERA · 210 K"
    )
    # Innings ``27.2`` is 27 + 2/3 IP, not 27.2 decimal: 12 ER -> 3.90 ERA.
    assert (
        _format_stat_line(
            Sport.BASEBALL, {"innings": "27.2", "earnedRuns": "12", "strikeouts": "33"}
        )
        == "3.90 ERA · 33 K"
    )
    # Football QB: TD · INT · YDS (commas in the YDS display preserved).
    assert (
        _format_stat_line(
            Sport.FOOTBALL,
            {"passingTouchdowns": "28", "interceptions": "9", "passingYards": "4,015"},
        )
        == "28 TD · 9 INT · 4,015 YDS"
    )
    # Soccer: G · A.
    assert _format_stat_line(Sport.SOCCER, {"goals": "12", "assists": "5"}) == "12 G · 5 A"


def test_format_stat_line_pass_catcher_with_trick_play_carries() -> None:
    # A TE/WR career split carries a few trick-play rushing attempts; the
    # line must reflect the dominant RECEIVING production, not the rushing
    # yards (regression: the rushing branch used to win on any carry).
    kmet_career = {
        "receptions": "288",
        "receivingYards": "2,939",
        "receivingTouchdowns": "21",
        "rushingAttempts": "7",
        "rushingYards": "8",
        "rushingTouchdowns": "0",
    }
    assert _format_stat_line(Sport.FOOTBALL, kmet_career) == "288 REC · 2,939 YDS · 21 TD"
    # A true running back (rushing >> receiving) still shows the rushing line.
    rb = {
        "rushingAttempts": "240",
        "rushingYards": "1,087",
        "rushingTouchdowns": "9",
        "receptions": "42",
        "receivingYards": "380",
    }
    assert _format_stat_line(Sport.FOOTBALL, rb) == "1,087 YDS · 9 TD"


def test_format_stat_line_none_when_no_relevant_stats() -> None:
    # A defender's offensive-only zeros yield no football skill line.
    assert (
        _format_stat_line(
            Sport.FOOTBALL,
            {"receptions": "0", "receivingYards": "0", "rushingAttempts": "0"},
        )
        is None
    )
    # Basketball with no scoring average -> no line.
    assert _format_stat_line(Sport.BASKETBALL, {"avgRebounds": "7.8"}) is None
    # Individual sports never carry a roster line.
    assert _format_stat_line(Sport.TENNIS, {"avgPoints": "10"}) is None


def test_stat_line_from_overview_prefers_regular_season() -> None:
    with (FIXTURES / "espn_basketball_overview.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    # Regular Season split wins over the (alphabetically earlier) Career split.
    assert _stat_line_from_overview(data, Sport.BASKETBALL) == "24.1 PPG · 7.8 REB · 5.2 AST"


def test_stat_line_from_overview_baseball_batter() -> None:
    with (FIXTURES / "espn_baseball_overview_batter.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    assert _stat_line_from_overview(data, Sport.BASEBALL) == ".291 AVG · 22 HR · 74 RBI"


def test_stat_line_from_overview_none_without_statistics() -> None:
    with (FIXTURES / "espn_overview_no_stats.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    assert _stat_line_from_overview(data, Sport.BASKETBALL) is None
    # A bare/garbage payload is also tolerated (never raises).
    assert _stat_line_from_overview({}, Sport.BASKETBALL) is None
    assert _stat_line_from_overview("not-a-dict", Sport.BASKETBALL) is None


def test_career_line_from_overview_picks_career_split() -> None:
    with (FIXTURES / "espn_basketball_overview.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    # The Career split (not Regular Season) drives the career line.
    assert _career_line_from_overview(data, Sport.BASKETBALL) == "22.9 PPG · 8.4 REB · 5.7 AST"


def test_career_line_from_overview_none_without_career_split() -> None:
    # A payload with only a Regular Season split has no career line.
    season_only = {
        "statistics": {
            "names": ["avgPoints"],
            "splits": [{"displayName": "Regular Season", "stats": ["24.1"]}],
        }
    }
    assert _career_line_from_overview(season_only, Sport.BASKETBALL) is None
    assert _career_line_from_overview({}, Sport.BASKETBALL) is None
    assert _career_line_from_overview("not-a-dict", Sport.BASKETBALL) is None


def test_parse_athlete_extracts_headshot() -> None:
    team = Team(
        id="gravenford-owls",
        league_id=BASKETBALL_LEAGUE.id,
        name="Gravenford Owls",
        abbreviation="GRV",
        provider_key="501",
    )
    player = _parse_athlete(
        {
            "id": "9001",
            "fullName": "Cassius Wrenmore",
            "position": {"abbreviation": "PG"},
            "jersey": "7",
            "headshot": {"href": "https://a.espncdn.com/i/headshots/x.png"},
        },
        team,
    )
    assert player is not None
    assert player.photo_url == "https://a.espncdn.com/i/headshots/x.png"
    # A missing/empty headshot degrades to None (never raises).
    no_photo = _parse_athlete({"id": "9002", "fullName": "No Photo"}, team)
    assert no_photo is not None
    assert no_photo.photo_url is None


async def test_get_roster_attaches_stat_lines_and_tolerates_missing() -> None:
    """get_roster fans out to per-athlete overviews; a player with no
    statistics keeps stat_line None, and the rest are populated."""
    team = Team(
        id="gravenford-owls",
        league_id=BASKETBALL_LEAGUE.id,
        name="Gravenford Owls",
        abbreviation="GRV",
        provider_key="501",
    )
    with (FIXTURES / "espn_basketball_roster.json").open(encoding="utf-8") as handle:
        roster_payload = json.load(handle)
    with (FIXTURES / "espn_basketball_overview.json").open(encoding="utf-8") as handle:
        overview_payload = json.load(handle)
    with (FIXTURES / "espn_overview_no_stats.json").open(encoding="utf-8") as handle:
        no_stats_payload = json.load(handle)

    provider = EspnProvider()
    overview_urls: list[str] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        if url.endswith("/roster"):
            return roster_payload
        overview_urls.append(url)
        if url.endswith("/athletes/9003/overview"):
            # Cassius Wrenmore has no statistics -> stat_line stays None.
            return no_stats_payload
        if url.endswith("/athletes/9004/overview"):
            # Simulate an upstream failure for one athlete; must not raise.
            raise httpx.ConnectError("overview down")
        return overview_payload

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    roster = await provider.get_roster(BASKETBALL_LEAGUE, team)

    by_id = {player.id: player for player in roster.players}
    assert len(by_id) == 4
    # The overview is fetched once per athlete (using the league's
    # basketball/crestline path) — the bare athlete id, no espn: prefix.
    assert any(
        url.endswith("/basketball/crestline/athletes/9001/overview") for url in overview_urls
    )

    assert by_id["espn:9001"].stat_line == "24.1 PPG · 7.8 REB · 5.2 AST"
    assert by_id["espn:9002"].stat_line == "24.1 PPG · 7.8 REB · 5.2 AST"
    assert by_id["espn:9003"].stat_line is None  # no statistics in overview
    assert by_id["espn:9004"].stat_line is None  # overview call failed
    # The same single overview fetch also yields the career line.
    assert by_id["espn:9001"].career_stat_line == "22.9 PPG · 8.4 REB · 5.7 AST"
    assert by_id["espn:9003"].career_stat_line is None
    assert by_id["espn:9004"].career_stat_line is None


async def test_get_roster_tolerates_an_overview_that_is_not_json() -> None:
    """An HTML error page under a 200 degrades like any other blip.

    ``json.JSONDecodeError`` is raised inside ``_get_json`` rather than by
    the HTTP layer, so it is a ValueError, not an ``httpx.HTTPError``; the
    roster still comes back, just without the garnish.
    """
    team = Team(
        id="gravenford-owls",
        league_id=BASKETBALL_LEAGUE.id,
        name="Gravenford Owls",
        abbreviation="GRV",
        provider_key="501",
    )
    with (FIXTURES / "espn_basketball_roster.json").open(encoding="utf-8") as handle:
        roster_payload = json.load(handle)

    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        if url.endswith("/roster"):
            return roster_payload
        raise json.JSONDecodeError("Expecting value", "<html>503</html>", 0)

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    roster = await provider.get_roster(BASKETBALL_LEAGUE, team)

    assert len(roster.players) == 4
    assert all(player.stat_line is None for player in roster.players)
    assert all(player.career_stat_line is None for player in roster.players)


async def test_get_roster_individual_sport_skips_stat_lines() -> None:
    """Tennis/MMA "teams" are single athletes with empty rosters; no
    overview calls happen."""
    team = Team(
        id="vance-orrick",
        league_id=TENNIS_LEAGUE.id,
        name="Vance Orrick",
        abbreviation="ORR",
        provider_key="7001",
    )
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise AssertionError(f"individual sport must not fetch: {url}")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    roster = await provider.get_roster(TENNIS_LEAGUE, team)
    assert roster.players == ()


# ---------------------------------------------------------------------------
# News
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def news_data() -> dict[str, Any]:
    with (FIXTURES / "espn_news.json").open(encoding="utf-8") as handle:
        return json.load(handle)


NEWS_TEAM = Team(
    id="gravenford-owls",
    league_id=BASKETBALL_LEAGUE.id,
    name="Gravenford Owls",
    abbreviation="GRV",
    provider_key="41",
)


def test_parse_news_skips_premium_and_linkless_articles(news_data: dict[str, Any]) -> None:
    items = _parse_news(news_data, team=NEWS_TEAM)
    # Fixture holds 4 articles: one premium and one without a web link
    # must be dropped, leaving the playoff story and the injury note.
    assert [item.title for item in items] == [
        "Gravenford Owls clinch a playoff berth behind Latchford's 41 points",
        "Bram Hollowell out two weeks with an ankle sprain",
    ]
    assert all(item.team_id == NEWS_TEAM.id for item in items)
    assert all(item.league_id is None for item in items)
    assert all(item.source == "ESPN" for item in items)


def test_parse_news_league_scope_tags_league_not_team(news_data: dict[str, Any]) -> None:
    # A whole-competition feed: no team filter, items keyed by league_id with
    # team_id left None.
    items = _parse_news(news_data, league_id="worldcup")
    assert items, "expected the same non-premium, linked articles"
    assert all(item.team_id is None for item in items)
    assert all(item.league_id == "worldcup" for item in items)


def test_parse_news_fields(news_data: dict[str, Any]) -> None:
    items = _parse_news(news_data, team=NEWS_TEAM)
    story = items[0]
    assert story.url == "https://sports.example.com/crestline/story/owls-clinch-playoff-berth"
    assert story.id == hashlib.sha1(story.url.encode("utf-8")).hexdigest()[:16]
    assert story.published_at == datetime(2026, 6, 11, 14, 5, tzinfo=timezone.utc)
    assert story.summary is not None and story.summary.startswith("Orin Latchford")
    assert story.image_url == "https://img.example.com/photo/2026/0611/owls-clinch_16-9.jpg"

    injury_note = items[1]  # null description, empty images list
    assert injury_note.summary is None
    assert injury_note.image_url is None
    assert injury_note.published_at == datetime(2026, 6, 9, 21, 45, tzinfo=timezone.utc)


def test_parse_news_tolerates_malformed_payloads() -> None:
    assert _parse_news(None, team=NEWS_TEAM) == []
    assert _parse_news({}, team=NEWS_TEAM) == []
    assert _parse_news({"articles": "nope"}, team=NEWS_TEAM) == []
    assert (
        _parse_news({"articles": ["not-an-article", {"headline": "No link"}]}, team=NEWS_TEAM) == []
    )


async def test_get_news_queries_team_endpoint(news_data: dict[str, Any]) -> None:
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        captured["params"] = params
        return news_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    items = await provider.get_news(BASKETBALL_LEAGUE, NEWS_TEAM)
    assert captured["url"].endswith("/basketball/crestline/news")
    assert captured["params"] == {"team": "41", "limit": "20"}
    assert len(items) == 2


# ---------------------------------------------------------------------------
# Team location (map view): /teams/{id} venue parsing
# ---------------------------------------------------------------------------

LOCATION_TEAM = Team(
    id="crestline-foxglen-wardens",
    league_id=BASKETBALL_LEAGUE.id,
    name="Foxglen Wardens",
    abbreviation="FOX",
    provider_key="8801",
)


@pytest.fixture(scope="module")
def team_venue_data() -> dict[str, Any]:
    with (FIXTURES / "espn_team_venue.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def test_parse_team_location_reads_franchise_venue(team_venue_data: dict[str, Any]) -> None:
    """US franchise sports carry the venue under team.franchise.venue.

    The geocode query combines the full name with the address city/state/
    country so Nominatim can resolve a common stadium name; ESPN ships no
    usable coordinates here, so lat/lon are None for the geocoder to fill.
    """
    location = _parse_team_location(team_venue_data)
    assert location is not None
    assert location.venue == "Foxglen Coliseum, Foxglen, CA, USA"
    assert location.lat is None
    assert location.lon is None


def test_parse_team_location_reads_top_level_venue() -> None:
    data = {
        "team": {
            "venue": {
                "fullName": "Harborline Park",
                "address": {"city": "Harborline", "state": "ME"},
            }
        }
    }
    location = _parse_team_location(data)
    assert location is not None
    assert location.venue == "Harborline Park, Harborline, ME"
    assert (location.lat, location.lon) == (None, None)


def test_parse_team_location_prefers_top_level_over_franchise() -> None:
    """A populated top-level venue wins over the franchise venue."""
    data = {
        "team": {
            "venue": {"fullName": "Primary Stadium", "address": {"city": "Cinderbay"}},
            "franchise": {"venue": {"fullName": "Old Ground"}},
        }
    }
    location = _parse_team_location(data)
    assert location is not None
    assert location.venue == "Primary Stadium, Cinderbay"


def test_parse_team_location_none_when_no_venue() -> None:
    """Soccer teams expose no venue on /teams/{id} — returns None.

    (The scheduler then falls back to the team's most common home-game
    venue from stored games before geocoding.)
    """
    assert _parse_team_location({"team": {"venue": None, "franchise": None}}) is None
    assert _parse_team_location({"team": {}}) is None


def _soccer_team_with_next_event(home_id: str) -> dict[str, Any]:
    """A soccer /teams/{id} payload: no venue, but a nextEvent at a stadium."""
    return {
        "team": {
            "id": "160",
            "venue": None,
            "franchise": None,
            "nextEvent": [
                {
                    "competitions": [
                        {
                            "venue": {
                                "fullName": "Parc des Princes",
                                "address": {"city": "Paris", "country": "France"},
                            },
                            "competitors": [
                                {"homeAway": "home", "id": home_id},
                                {"homeAway": "away", "id": "169"},
                            ],
                        }
                    ]
                }
            ],
        }
    }


def test_parse_team_location_uses_next_event_home_venue() -> None:
    """Soccer clubs get their venue from nextEvent when they're the home side.

    ESPN omits the venue on the soccer team payload, but the next fixture's
    competition venue is the home side's ground — used when our provider_key
    is the home competitor (resolves e.g. PSG → Parc des Princes).
    """
    data = _soccer_team_with_next_event(home_id="160")
    location = _parse_team_location(data, provider_key="160")
    assert location is not None
    assert location.venue == "Parc des Princes, Paris, France"
    assert (location.lat, location.lon) == (None, None)


def test_parse_team_location_ignores_next_event_when_away() -> None:
    """An away next match must not strand the club at the opponent's stadium."""
    data = _soccer_team_with_next_event(home_id="169")  # we (160) are away
    assert _parse_team_location(data, provider_key="160") is None


def test_parse_team_location_next_event_needs_provider_key() -> None:
    """Without a provider_key we can't tell whose ground it is — skip it."""
    data = _soccer_team_with_next_event(home_id="160")
    assert _parse_team_location(data) is None
    assert _parse_team_location({}) is None
    assert _parse_team_location(None) is None
    # A venue object with no usable name is also None.
    assert _parse_team_location({"team": {"venue": {"address": {"city": "X"}}}}) is None


def test_parse_team_location_falls_back_to_short_name() -> None:
    data = {"team": {"venue": {"shortName": "The Hollow"}}}
    location = _parse_team_location(data)
    assert location is not None
    assert location.venue == "The Hollow"


async def test_get_team_location_queries_team_endpoint(team_venue_data: dict[str, Any]) -> None:
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        captured["params"] = params
        return team_venue_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    location = await provider.get_team_location(BASKETBALL_LEAGUE, LOCATION_TEAM)
    assert captured["url"].endswith("/basketball/crestline/teams/8801")
    assert captured["params"] is None
    assert location is not None
    assert location.venue == "Foxglen Coliseum, Foxglen, CA, USA"
    assert (location.lat, location.lon) == (None, None)


async def test_get_team_location_returns_none_on_http_failure() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.ConnectError("teams endpoint down")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    # Never raises: a transport failure degrades to None.
    assert await provider.get_team_location(BASKETBALL_LEAGUE, LOCATION_TEAM) is None


# ---------------------------------------------------------------------------
# Provider object
# ---------------------------------------------------------------------------


async def test_live_games_scoreboard_passes_limit(scoreboard_data: dict[str, Any]) -> None:
    """ESPN silently caps scoreboards at 100 events; limit=400 must be sent."""
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        captured["params"] = params
        return scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_live_games(BASKETBALL_LEAGUE)
    assert captured["url"].endswith("/basketball/crestline/scoreboard")
    assert captured["params"] is not None
    assert captured["params"]["limit"] == "400"
    assert len(captured["params"]["dates"]) == 8  # YYYYMMDD
    assert len(games) == 2


async def test_live_games_scoreboard_date_is_eastern_not_utc(
    scoreboard_data: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ESPN buckets scoreboard days by US/Eastern (espn.py documents that a
    UTC date after 8pm ET 'silently misses every live evening game'). At
    01:30 UTC on Jan 2 — 20:30 ET on Jan 1 — the requested date must be the
    previous ET day, not the UTC one."""
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["params"] = params
        return scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    monkeypatch.setattr(
        timeutil,
        "utcnow",
        lambda: datetime(2026, 1, 2, 1, 30, tzinfo=timezone.utc),
    )
    await provider.get_live_games(BASKETBALL_LEAGUE)
    assert captured["params"]["dates"] == "20260101"


async def test_provider_close_without_use_is_safe() -> None:
    provider = EspnProvider()
    assert provider.provider_id == "espn"
    await provider.close()  # never created a client; must be a no-op
    assert provider._client is None


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


def test_catalog_includes_nhl_and_nfl() -> None:
    nhl = get_catalog_league("nhl")
    assert nhl is not None
    assert (nhl.name, nhl.sport, nhl.provider, nhl.provider_key) == (
        "NHL",
        Sport.HOCKEY,
        "espn",
        "hockey/nhl",
    )

    nfl = get_catalog_league("nfl")
    assert nfl is not None
    assert (nfl.name, nfl.sport, nfl.provider, nfl.provider_key) == (
        "NFL",
        Sport.FOOTBALL,
        "espn",
        "football/nfl",
    )


# ---------------------------------------------------------------------------
# Whole-competition schedule (follow_all): ranged scoreboard + chunking
# ---------------------------------------------------------------------------


def test_chunk_date_range_short_range_is_single_chunk() -> None:
    """A range within the 45-day budget is fetched in one call."""
    chunks = _chunk_date_range(date(2026, 6, 11), date(2026, 7, 19))
    assert chunks == [(date(2026, 6, 11), date(2026, 7, 19))]


def test_chunk_date_range_at_threshold_stays_single() -> None:
    # Exactly max_days apart (inclusive 46-day span) is still one chunk.
    start = date(2026, 6, 1)
    end = start + timedelta(days=45)
    assert _chunk_date_range(start, end) == [(start, end)]


def test_chunk_date_range_long_range_splits_on_month_boundaries() -> None:
    """A multi-month range is cut on calendar-month boundaries, tiling
    the whole span with no gaps or overlaps."""
    chunks = _chunk_date_range(date(2026, 1, 15), date(2026, 4, 10))
    assert chunks == [
        (date(2026, 1, 15), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 28)),
        (date(2026, 3, 1), date(2026, 3, 31)),
        (date(2026, 4, 1), date(2026, 4, 10)),
    ]
    # Contiguous: each chunk starts the day after the previous one ends.
    for (_, prev_end), (next_start, _) in zip(chunks, chunks[1:], strict=False):
        assert next_start == prev_end + timedelta(days=1)


def test_chunk_date_range_crosses_year_boundary() -> None:
    chunks = _chunk_date_range(date(2026, 12, 10), date(2027, 2, 5))
    assert chunks == [
        (date(2026, 12, 10), date(2026, 12, 31)),
        (date(2027, 1, 1), date(2027, 1, 31)),
        (date(2027, 2, 1), date(2027, 2, 5)),
    ]


def test_chunk_date_range_inverted_range_is_empty() -> None:
    assert _chunk_date_range(date(2026, 6, 20), date(2026, 6, 10)) == []


@pytest.fixture(scope="module")
def competition_scoreboard_data() -> dict[str, Any]:
    with (FIXTURES / "espn_competition_scoreboard.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def test_competition_scoreboard_parses_multi_event_fixture(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    """The fictional fixture has 4 valid games across June plus one
    malformed event the parser must skip."""
    games = _parse_scoreboard(competition_scoreboard_data, COMPETITION_LEAGUE)
    assert sorted(game.id for game in games) == [
        "espn:9700001",
        "espn:9700002",
        "espn:9700003",
        "espn:9700004",
    ]
    # Whole-competition games carry no internal team ids (no team scope).
    assert all(g.home_team_id is None and g.away_team_id is None for g in games)
    # All starts are tz-aware UTC.
    assert all(g.start_time.utcoffset() == timedelta(0) for g in games)


async def test_get_competition_schedule_filters_to_window(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    """A short window keeps in-window fixtures and drops the two out of
    range (the June 10 result before the window, the June 26 fixture
    after it)."""
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        captured["params"] = params
        return competition_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_competition_schedule(
        COMPETITION_LEAGUE, date(2026, 6, 14), date(2026, 6, 21)
    )
    # The single short-range call hits the scoreboard endpoint with a
    # ranged ET-bucketed dates param and the load-bearing limit=400.
    assert captured["url"].endswith("/soccer/coastline.nations/scoreboard")
    assert captured["params"] == {"dates": "20260614-20260621", "limit": "400"}
    # In-window games kept and sorted ascending by start; the June 10
    # result and the June 26 fixture are dropped.
    assert [game.id for game in games] == ["espn:9700002", "espn:9700003"]
    assert games[0].start_time <= games[1].start_time


async def test_get_competition_schedule_chunks_long_range_by_month(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    """A >45-day range is split into month chunks (one call each) and
    the per-chunk results are merged by game id."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        # Every chunk returns the same fixture payload; the merge must
        # dedupe by game id so games aren't double-counted.
        return competition_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_competition_schedule(
        COMPETITION_LEAGUE, date(2026, 5, 1), date(2026, 7, 31)
    )
    # May / June / July → three month-aligned ranged calls.
    assert [params["dates"] for params in calls] == [  # type: ignore[index]
        "20260501-20260531",
        "20260601-20260630",
        "20260701-20260731",
    ]
    assert all(params["limit"] == "400" for params in calls)  # type: ignore[index]
    # All four June fixtures land in the window exactly once (no dupes
    # despite each chunk returning the full payload).
    assert [game.id for game in games] == [
        "espn:9700001",
        "espn:9700002",
        "espn:9700003",
        "espn:9700004",
    ]


async def test_get_competition_schedule_survives_one_failed_chunk(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    """One failing chunk logs and is skipped; surviving chunks still
    contribute their games (a partial schedule beats none)."""
    provider = EspnProvider()

    # Only the May chunk returns the fixtures payload; June fails, July
    # is empty.  In real ESPN traffic each ranged call returns only its
    # own window, so a dropped chunk means losing only that window's
    # games — here the May chunk still delivers, the call doesn't raise.
    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        assert params is not None
        if params["dates"].startswith("202606"):
            raise httpx.ConnectError("June chunk down")
        if params["dates"].startswith("202605"):
            return competition_scoreboard_data
        return {"events": []}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_competition_schedule(
        COMPETITION_LEAGUE, date(2026, 5, 1), date(2026, 7, 31)
    )
    # The surviving May chunk's four in-window fixtures still come
    # through despite the failed June chunk.
    assert [game.id for game in games] == [
        "espn:9700001",
        "espn:9700002",
        "espn:9700003",
        "espn:9700004",
    ]


async def test_get_competition_schedule_raises_when_all_chunks_fail() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.ConnectError("everything down")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    with pytest.raises(httpx.ConnectError):
        await provider.get_competition_schedule(
            COMPETITION_LEAGUE, date(2026, 5, 1), date(2026, 7, 31)
        )


# ---------------------------------------------------------------------------
# Ranged scoreboards ESPN refuses (400) degrade to whole-month buckets
# ---------------------------------------------------------------------------


def _range_refused() -> httpx.HTTPStatusError:
    """ESPN's answer to a day-range ``dates`` param on a team-sport scoreboard."""
    request = httpx.Request("GET", "http://x")
    response = httpx.Response(
        400, json={"code": 400, "message": "Failed to get events endpoint."}, request=request
    )
    return httpx.HTTPStatusError("400 Bad Request", request=request, response=response)


def _month_only_espn(months: dict[str, dict[str, Any]], calls: list[dict[str, str]]) -> Any:
    """A ``_get_json`` stub behaving like ESPN's team-sport scoreboards did
    on 2026-10-10: every day range is a 400, every month bucket a 200."""

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        assert params is not None
        calls.append(params)
        if "-" in params["dates"]:
            raise _range_refused()
        return months.get(params["dates"], {"events": []})

    return fake_get_json


def test_month_buckets_cover_the_window() -> None:
    assert _month_buckets(date(2026, 10, 3), date(2026, 10, 31)) == ["202610"]
    assert _month_buckets(date(2026, 10, 3), date(2026, 11, 24)) == ["202610", "202611"]
    assert _month_buckets(date(2026, 12, 10), date(2027, 2, 5)) == ["202612", "202701", "202702"]
    assert _month_buckets(date(2026, 6, 20), date(2026, 6, 10)) == []


def test_month_buckets_reach_back_when_the_window_opens_on_the_first() -> None:
    """ESPN buckets by US/Eastern: a game in the small hours of the 1st
    (UTC) is filed under the last ET day of the month before."""
    assert _month_buckets(date(2026, 11, 1), date(2026, 11, 24)) == ["202610", "202611"]
    assert _month_buckets(date(2027, 1, 1), date(2027, 1, 5)) == ["202612", "202701"]


async def test_get_competition_schedule_falls_back_to_month_buckets(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    """A refused day range no longer fails the league: the window is
    re-fetched as a month bucket and trimmed back to [start, end]."""
    provider = EspnProvider()
    calls: list[dict[str, str]] = []
    provider._get_json = _month_only_espn(  # type: ignore[method-assign]
        {"202606": competition_scoreboard_data}, calls
    )
    games = await provider.get_competition_schedule(
        COMPETITION_LEAGUE, date(2026, 6, 14), date(2026, 6, 21)
    )
    # One refused ranged attempt, then the month — with the higher limit a
    # whole month needs.
    assert calls == [
        {"dates": "20260614-20260621", "limit": "400"},
        {"dates": "202606", "limit": "1000"},
    ]
    # The bucket holds all of June; only the in-window fixtures survive.
    assert [game.id for game in games] == ["espn:9700002", "espn:9700003"]


async def test_get_competition_schedule_fallback_covers_the_whole_long_window(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    """The first refusal switches the REST of the window to buckets: no
    further ranged chunk is attempted, and overlapping buckets dedupe."""
    provider = EspnProvider()
    calls: list[dict[str, str]] = []
    every_month = dict.fromkeys(
        ("202604", "202605", "202606", "202607"), competition_scoreboard_data
    )
    provider._get_json = _month_only_espn(every_month, calls)  # type: ignore[method-assign]
    games = await provider.get_competition_schedule(
        COMPETITION_LEAGUE, date(2026, 5, 1), date(2026, 7, 31)
    )
    assert [params["dates"] for params in calls] == [
        "20260501-20260531",
        # April too: the window opens on the 1st (see _month_buckets).
        "202604",
        "202605",
        "202606",
        "202607",
    ]
    assert [game.id for game in games] == [
        "espn:9700001",
        "espn:9700002",
        "espn:9700003",
        "espn:9700004",
    ]


async def test_get_competition_schedule_fallback_keeps_late_et_game_of_prior_month(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    """A July 1 00:30Z kickoff is June 30 in US/Eastern, so ESPN files it
    in the JUNE bucket — which a window opening July 1 must still read."""
    late = copy.deepcopy(competition_scoreboard_data["events"][0])
    late["id"] = late["competitions"][0]["id"] = "9700099"
    late["date"] = late["competitions"][0]["date"] = "2026-07-01T00:30Z"
    june = {"events": [*competition_scoreboard_data["events"], late]}
    provider = EspnProvider()
    calls: list[dict[str, str]] = []
    provider._get_json = _month_only_espn({"202606": june}, calls)  # type: ignore[method-assign]
    games = await provider.get_competition_schedule(
        COMPETITION_LEAGUE, date(2026, 7, 1), date(2026, 7, 10)
    )
    assert [params["dates"] for params in calls] == ["20260701-20260710", "202606", "202607"]
    # The rest of June is outside the window and dropped.
    assert [game.id for game in games] == ["espn:9700099"]


async def test_get_competition_schedule_fallback_survives_one_failed_bucket(
    competition_scoreboard_data: dict[str, Any],
) -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        assert params is not None
        if "-" in params["dates"]:
            raise _range_refused()
        if params["dates"] == "202607":
            raise httpx.ConnectError("July bucket down")
        return competition_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_competition_schedule(
        COMPETITION_LEAGUE, date(2026, 6, 14), date(2026, 7, 5)
    )
    assert [game.id for game in games] == ["espn:9700002", "espn:9700003", "espn:9700004"]


async def test_get_competition_schedule_raises_when_buckets_fail_too() -> None:
    """If ESPN refuses the month form as well there is nothing to degrade
    to — the error must reach the scheduler (and the breaker), not turn
    into an empty 'successful' refresh."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        raise _range_refused()

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    with pytest.raises(httpx.HTTPStatusError):
        await provider.get_competition_schedule(
            COMPETITION_LEAGUE, date(2026, 6, 14), date(2026, 6, 21)
        )
    assert [params["dates"] for params in calls] == ["20260614-20260621", "202606"]  # type: ignore[index]


@pytest.mark.parametrize(
    "error",
    [
        httpx.HTTPStatusError(
            "404", request=httpx.Request("GET", "http://x"), response=httpx.Response(404)
        ),
        ProviderAccessError("espn GET http://x -> 403: access denied"),
        TransientProviderError("espn GET http://x -> 503 after 3 attempts"),
    ],
    ids=["not-found", "access-denied", "outage"],
)
async def test_get_competition_schedule_only_a_400_triggers_the_fallback(
    error: Exception,
) -> None:
    """Month buckets answer a refused RANGE, nothing else: a denial or an
    outage must not be worked around by trying another request form."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        raise error

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    with pytest.raises(type(error)):
        await provider.get_competition_schedule(
            COMPETITION_LEAGUE, date(2026, 6, 14), date(2026, 6, 21)
        )
    assert calls == [{"dates": "20260614-20260621", "limit": "400"}]


# ===========================================================================
# Phase 4: tennis + UFC (an athlete is a single-member "team")
# ===========================================================================

# A followed player: the TeamORM provider_key is the ESPN athlete id.
TENNIS_PLAYER = Team(
    id="coastline-rowan-ashgrove",
    league_id=TENNIS_LEAGUE.id,
    name="Rowan Ashgrove",
    abbreviation="R. Ashgrove",
    provider_key="70001",
)
# A followed fighter, mid-bout on the fixture card.
MMA_FIGHTER = Team(
    id="summit-cassius-dunmore",
    league_id=MMA_LEAGUE.id,
    name="Cassius Dunmore",
    abbreviation="C. Dunmore",
    provider_key="80001",
)
# A followed fighter whose bout on the fixture card is already FINAL — the
# only kind the method-of-victory enrichment spends a call on.
MMA_FINISHED_FIGHTER = Team(
    id="summit-dario-welkin",
    league_id=MMA_LEAGUE.id,
    name="Dario Welkin",
    abbreviation="D. Welkin",
    provider_key="80003",
)


@pytest.fixture(scope="module")
def tennis_scoreboard_data() -> dict[str, Any]:
    with (FIXTURES / "espn_tennis_scoreboard.json").open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def ufc_scoreboard_data() -> dict[str, Any]:
    with (FIXTURES / "espn_ufc_scoreboard.json").open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def tennis_rankings_data() -> dict[str, Any]:
    with (FIXTURES / "espn_tennis_rankings.json").open(encoding="utf-8") as handle:
        return json.load(handle)


# ---------------------------------------------------------------------------
# Period normalization: Set n / R n
# ---------------------------------------------------------------------------


def _individual_competition(
    *,
    competition_id: str,
    state: str,
    name: str,
    period: int,
    home: tuple[str, str],
    away: tuple[str, str],
    home_linescores: list[bool] | None = None,
    away_linescores: list[bool] | None = None,
    display_clock: str | None = None,
    homeaway: bool = True,
    date_str: str = "2026-06-12T12:30Z",
) -> dict[str, Any]:
    """Build one tennis/MMA competition (athlete competitors).

    ``home``/``away`` are ``(athlete_id, displayName)``.  Linescores carry
    per-set/round ``winner`` flags so set/round counts are derivable.  When
    ``homeaway`` is False the competitors carry only ``order`` (UFC shape).
    """

    def competitor(
        athlete_id: str, name: str, order: int, side: str, won: list[bool] | None
    ) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "id": athlete_id,
            "type": "athlete",
            "order": order,
            "athlete": {"displayName": name, "shortName": name},
        }
        if homeaway:
            entry["homeAway"] = side
        if won is not None:
            entry["linescores"] = [{"value": 6.0, "winner": flag} for flag in won]
        return entry

    status: dict[str, Any] = {
        "period": period,
        "type": {"state": state, "name": name, "detail": name, "shortDetail": name},
    }
    if display_clock is not None:
        status["displayClock"] = display_clock
    return {
        "id": competition_id,
        "date": date_str,
        "round": {"id": "5", "displayName": "Quarterfinal"},
        "status": status,
        "competitors": [
            competitor(away[0], away[1], 2, "away", away_linescores),
            competitor(home[0], home[1], 1, "home", home_linescores),
        ],
    }


def test_tennis_set_label_and_no_clock(tennis_scoreboard_data: dict[str, Any]) -> None:
    games = {g.id: g for g in _parse_individual_scoreboard(tennis_scoreboard_data, TENNIS_LEAGUE)}
    state = games["espn:9810001"].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.period == 2
    assert state.period_label == "Set 2"
    # Tennis carries no clock and never an intermission.
    assert state.clock is None
    assert state.is_intermission is False
    # Set counts: home took set 1 (6-3), neither has won set 2 yet.
    assert (state.home_score, state.away_score) == (1, 0)


def test_tennis_final_two_set_linescores(tennis_scoreboard_data: dict[str, Any]) -> None:
    games = {g.id: g for g in _parse_individual_scoreboard(tennis_scoreboard_data, TENNIS_LEAGUE)}
    state = games["espn:9810002"].state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    # 6-2 6-4: a straight-sets 2-0 win.
    assert (state.home_score, state.away_score) == (2, 0)
    assert state.period == 2
    assert state.period_label == "Set 2"


def test_tennis_scoreboard_unwraps_groupings_and_skips_malformed(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    """events -> groupings -> competitions nesting is flattened; the
    one-sided competition and the bad-date one are skipped."""
    games = _parse_individual_scoreboard(tennis_scoreboard_data, TENNIS_LEAGUE)
    # Two singles competitions + one scheduled doubles competition; the
    # one-competitor and bad-date entries are dropped.
    assert sorted(g.id for g in games) == [
        "espn:9810001",
        "espn:9810002",
        "espn:9810003",
    ]


def test_tennis_series_label_tournament_and_round(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    games = {g.id: g for g in _parse_individual_scoreboard(tennis_scoreboard_data, TENNIS_LEAGUE)}
    assert games["espn:9810001"].series == "Harborfield Open · Quarterfinal"
    assert games["espn:9810002"].series == "Harborfield Open · Round 1"
    # Athletes (no homeAway needed here — tennis carries it) map straight.
    assert games["espn:9810001"].home_name == "Rowan Ashgrove"
    assert games["espn:9810001"].away_name == "Niall Brackwater"
    assert games["espn:9810001"].home_abbreviation == "R. Ashgrove"


def test_mma_round_label_and_clock(ufc_scoreboard_data: dict[str, Any]) -> None:
    games = {g.id: g for g in _parse_individual_scoreboard(ufc_scoreboard_data, MMA_LEAGUE)}
    state = games["espn:9910001"].state
    assert state is not None
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.period == 2
    assert state.period_label == "R2"
    assert state.clock == "3:18"  # rounds count down while live
    assert state.is_intermission is False


def test_mma_decision_final(ufc_scoreboard_data: dict[str, Any]) -> None:
    games = {g.id: g for g in _parse_individual_scoreboard(ufc_scoreboard_data, MMA_LEAGUE)}
    state = games["espn:9910002"].state
    assert state is not None
    assert state.phase is GamePhase.FINAL
    assert state.period == 3
    assert state.period_label == "R3"
    assert state.clock is None


def test_mma_no_homeaway_uses_order_and_card_name(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    """UFC bouts carry no homeAway: order 1 -> home, 2 -> away; the card
    name is the series label, and every bout inherits the card start
    time (bouts have no per-fight time)."""
    games = {g.id: g for g in _parse_individual_scoreboard(ufc_scoreboard_data, MMA_LEAGUE)}
    bout = games["espn:9910001"]
    assert bout.home_name == "Cassius Dunmore"  # order 1
    assert bout.away_name == "Bryce Harlow"  # order 2
    assert bout.series == "SFC 250: Dunmore vs. Harlow"
    # All bouts share the card start time.
    assert bout.start_time == datetime(2026, 6, 13, 0, 0, tzinfo=timezone.utc)
    assert games["espn:9910003"].start_time == bout.start_time
    assert games["espn:9910002"].start_time == bout.start_time


def test_mma_scoreboard_skips_one_sided_bout(ufc_scoreboard_data: dict[str, Any]) -> None:
    games = _parse_individual_scoreboard(ufc_scoreboard_data, MMA_LEAGUE)
    # The solo-competitor bout (9910004) is dropped; three valid bouts remain.
    assert sorted(g.id for g in games) == [
        "espn:9910001",
        "espn:9910002",
        "espn:9910003",
    ]


# ---------------------------------------------------------------------------
# MMA method of victory (a finished bout's round count is not a result)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bout_status_ko_data() -> dict[str, Any]:
    with (FIXTURES / "espn_ufc_bout_status_ko.json").open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def bout_status_submission_data() -> dict[str, Any]:
    with (FIXTURES / "espn_ufc_bout_status_submission.json").open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def bout_status_decision_data() -> dict[str, Any]:
    with (FIXTURES / "espn_ufc_bout_status_decision.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def test_bout_status_ko_carries_round_and_time(bout_status_ko_data: dict[str, Any]) -> None:
    """A stoppage: the method, what caused it, and when it landed."""
    result = _parse_bout_status(bout_status_ko_data)
    assert result is not None
    assert result.method is FightMethod.KO
    # "KO/TKO" alone names no flavour; the richer "TKO - Punches" does.
    assert result.detail == "Punches"
    assert result.round == 2
    assert result.clock == "4:21"


def test_bout_status_submission_keeps_the_hold(
    bout_status_submission_data: dict[str, Any],
) -> None:
    result = _parse_bout_status(bout_status_submission_data)
    assert result is not None
    assert result.method is FightMethod.SUBMISSION
    assert result.detail == "Rear-Naked Choke"
    assert result.round == 1
    assert result.clock == "2:47"


def test_bout_status_decision_keeps_its_flavour(
    bout_status_decision_data: dict[str, Any],
) -> None:
    result = _parse_bout_status(bout_status_decision_data)
    assert result is not None
    assert result.method is FightMethod.DECISION
    assert result.detail == "Unanimous"
    assert result.round == 3
    assert result.clock == "5:00"  # went the distance


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(None, id="not-a-dict"),
        pytest.param("KO/TKO", id="string-body"),
        pytest.param({}, id="empty"),
        pytest.param({"result": "KO/TKO"}, id="result-not-an-object"),
        pytest.param({"result": {}}, id="result-empty"),
        pytest.param({"result": {"displayName": ""}}, id="result-blank-text"),
        pytest.param({"result": {"displayName": "Final"}}, id="result-names-no-method"),
        pytest.param({"result": {"displayName": 17}}, id="result-text-not-a-string"),
        pytest.param({"period": 2, "displayClock": "4:21"}, id="status-without-a-result"),
    ],
)
def test_bout_status_degrades_to_no_method_known(payload: Any) -> None:
    """The core feed's shape is not contractual: anything unusable is None."""
    assert _parse_bout_status(payload) is None


def test_bout_status_reads_a_wrapped_status_document() -> None:
    """The same parse serves a bare status and a competition wrapping one."""
    result = _parse_bout_status(
        {
            "id": "9910011",
            "status": {
                "period": 3,
                "displayClock": "0:42",
                "result": {"displayName": "Submission - Guillotine Choke"},
            },
        }
    )
    assert result is not None
    assert result.method is FightMethod.SUBMISSION
    assert result.detail == "Guillotine Choke"
    assert result.round == 3
    assert result.clock == "0:42"


@pytest.mark.parametrize(
    ("text", "method", "detail"),
    [
        ("KO/TKO", FightMethod.KO, None),
        ("TKO - Head Kick", FightMethod.KO, "Head Kick"),
        # ESPN spells the method twice; only the spellings are dropped, so
        # the flavour after them survives.
        ("KO/TKO - Punches", FightMethod.KO, "Punches"),
        ("Final - KO/TKO - Head Kick", FightMethod.KO, "Head Kick"),
        ("Knockout", FightMethod.KO, None),
        ("Submission (Armbar)", FightMethod.SUBMISSION, "Armbar"),
        ("Technical Submission - Guillotine", FightMethod.SUBMISSION, "Technical Guillotine"),
        ("Decision - Split", FightMethod.DECISION, "Split"),
        ("Final - Decision - Unanimous", FightMethod.DECISION, "Unanimous"),
        ("Majority Draw", FightMethod.DRAW, "Majority"),
        ("DQ - Illegal Knee", FightMethod.DISQUALIFICATION, "Illegal Knee"),
        ("No Contest - Accidental Clash", FightMethod.NO_CONTEST, "Accidental Clash"),
        # Nothing here names a method — the bout keeps "no method known".
        ("Final", None, None),
        ("", None, None),
        ("Sat, June 13th at 8:00 PM EDT", None, None),
    ],
)
def test_fight_method_classification(
    text: str, method: FightMethod | None, detail: str | None
) -> None:
    classified = _classify_fight_method(text)
    if method is None:
        assert classified is None
        return
    assert classified == (method, detail)


def test_merge_fight_results_fills_gaps_without_losing_the_method() -> None:
    """The core feed wins on the method; what it omits survives from the scoreboard."""
    scoreboard = FightResult(method=FightMethod.DECISION, detail="Unanimous", round=3)
    core = FightResult(method=FightMethod.DECISION, clock="5:00")
    merged = _merge_fight_results(scoreboard, core)
    assert merged == FightResult(
        method=FightMethod.DECISION, detail="Unanimous", round=3, clock="5:00"
    )
    # Nothing known before: the fetched result stands on its own.
    assert _merge_fight_results(None, core) == core


def test_mma_scoreboard_detail_yields_a_method_for_free(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    """The card's own "Final - Decision - Unanimous" needs no extra call."""
    games = {g.id: g for g in _parse_individual_scoreboard(ufc_scoreboard_data, MMA_LEAGUE)}
    result = games["espn:9910002"].fight_result
    assert result is not None
    assert result.method is FightMethod.DECISION
    assert result.detail == "Unanimous"
    assert result.round == 3  # the round the bout ended in
    assert result.clock is None  # the scoreboard never carries the stoppage time


def test_mma_unfinished_bouts_have_no_fight_result(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    games = {g.id: g for g in _parse_individual_scoreboard(ufc_scoreboard_data, MMA_LEAGUE)}
    assert games["espn:9910001"].fight_result is None  # in progress
    assert games["espn:9910003"].fight_result is None  # scheduled


def test_tennis_is_unaffected_by_the_fight_result_field(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    games = _parse_individual_scoreboard(tennis_scoreboard_data, TENNIS_LEAGUE)
    assert games  # the draw parsed
    assert all(game.fight_result is None for game in games)


def test_mma_status_urls_built_from_the_card(ufc_scoreboard_data: dict[str, Any]) -> None:
    """UFC event id != bout id, so the mapping is read off the payload."""
    urls = _mma_status_urls(
        ufc_scoreboard_data,
        core_league_base="https://sports.core.api.espn.com/v2/sports/mma/leagues/summit",
    )
    assert urls["espn:9910002"] == (
        "https://sports.core.api.espn.com/v2/sports/mma/leagues/summit"
        "/events/990058854/competitions/9910002/status"
    )
    assert set(urls) == {"espn:9910001", "espn:9910002", "espn:9910003", "espn:9910004"}


def test_mma_status_urls_prefer_the_payloads_ref_over_https() -> None:
    """ESPN publishes its ``$ref`` links as bare http; follow them as https."""
    urls = _mma_status_urls(
        {
            "events": [
                {
                    "id": "990058854",
                    "competitions": [
                        {
                            "id": "9910002",
                            "status": {
                                "$ref": (
                                    "http://sports.core.api.espn.com/v2/sports/mma/leagues"
                                    "/summit/events/990058854/competitions/9910002/status"
                                    "?lang=en&region=us"
                                )
                            },
                        },
                        # No id at all: nothing to key a bout by, so skipped.
                        {"status": {"$ref": "http://example.invalid/status"}},
                    ],
                },
                # Junk entries never raise, they just contribute nothing.
                "not-an-event",
                {"id": "990058855", "competitions": "not-a-list"},
            ]
        },
        core_league_base="https://sports.core.api.espn.com/v2/sports/mma/leagues/summit",
    )
    assert urls == {
        "espn:9910002": (
            "https://sports.core.api.espn.com/v2/sports/mma/leagues/summit"
            "/events/990058854/competitions/9910002/status?lang=en&region=us"
        )
    }


def test_mma_status_urls_ignore_an_unusable_payload() -> None:
    assert _mma_status_urls(None, core_league_base="https://core.invalid") == {}
    assert _mma_status_urls({"events": {}}, core_league_base="https://core.invalid") == {}


# ---------------------------------------------------------------------------
# Tennis rankings -> Standings
# ---------------------------------------------------------------------------


def test_tennis_rankings_parse_rank_and_points(
    tennis_rankings_data: dict[str, Any],
) -> None:
    standings = _parse_tennis_rankings(tennis_rankings_data, TENNIS_LEAGUE)
    assert standings.league_id == TENNIS_LEAGUE.id
    assert standings.season == "2026"
    # Sorted by current rank; the malformed string entry and the
    # nameless athlete are skipped.
    assert [(row.rank, row.team_name, row.points) for row in standings.rows] == [
        (1, "Idris Calloway", 10240),
        (2, "Rowan Ashgrove", 8120),
        (3, "Niall Brackwater", 6035),
        (4, "Teague Vellmoor", None),
    ]
    # Single group: the tour/ranking name.
    assert all(row.group == "Coastline Tennis Series Rankings" for row in standings.rows)


def test_tennis_rankings_tag_followed_athlete(
    tennis_rankings_data: dict[str, Any],
) -> None:
    standings = _parse_tennis_rankings(
        tennis_rankings_data, TENNIS_LEAGUE, {"70001": TENNIS_PLAYER.id}
    )
    by_name = {row.team_name: row for row in standings.rows}
    assert by_name["Rowan Ashgrove"].team_id == TENNIS_PLAYER.id
    assert by_name["Idris Calloway"].team_id is None


def test_tennis_rankings_tolerates_malformed_payload() -> None:
    empty = _parse_tennis_rankings({}, TENNIS_LEAGUE)
    assert empty.rows == ()
    assert _parse_tennis_rankings({"rankings": "nope"}, TENNIS_LEAGUE).rows == ()


# ---------------------------------------------------------------------------
# Provider methods for an athlete "team"
# ---------------------------------------------------------------------------


async def test_tennis_schedule_scans_draw_for_followed_player(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    """get_schedule for a player scans the tour scoreboard and returns
    only the player's matches, with the player's internal id on the
    matching side and series populated."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        return tennis_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        TENNIS_LEAGUE, TENNIS_PLAYER, date(2026, 6, 8), date(2026, 6, 14)
    )
    # One ranged scoreboard call (the window fits one chunk), limit=400.
    assert calls == [{"dates": "20260608-20260614", "limit": "400"}]
    # Only Rowan's two singles matches; the doubles match (other players)
    # is filtered out.
    assert [g.id for g in games] == ["espn:9810002", "espn:9810001"]
    assert all(g.home_team_id == TENNIS_PLAYER.id for g in games)
    assert games[0].series == "Harborfield Open · Round 1"
    # Sorted ascending by start time.
    assert games[0].start_time <= games[1].start_time


async def test_tennis_schedule_filters_to_window(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    """A window after the player's matches returns nothing even though the
    scoreboard still ships the whole draw."""
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        return tennis_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        TENNIS_LEAGUE, TENNIS_PLAYER, date(2026, 6, 20), date(2026, 6, 25)
    )
    assert games == []


async def test_tennis_schedule_falls_back_to_month_buckets(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    """The tour scoreboard gets the same degrade as the team sports should
    ESPN ever refuse its ranges too: the month bucket still ships the draw."""
    provider = EspnProvider()
    calls: list[dict[str, str]] = []
    provider._get_json = _month_only_espn(  # type: ignore[method-assign]
        {"202606": tennis_scoreboard_data}, calls
    )
    games = await provider.get_schedule(
        TENNIS_LEAGUE, TENNIS_PLAYER, date(2026, 6, 8), date(2026, 6, 14)
    )
    assert calls == [
        {"dates": "20260608-20260614", "limit": "400"},
        {"dates": "202606", "limit": "1000"},
    ]
    assert [g.id for g in games] == ["espn:9810002", "espn:9810001"]


async def test_mma_schedule_fetches_month_buckets(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    """UFC schedules at month granularity (?dates=YYYYMM); a window
    spanning two months issues one call per month and keeps only the
    followed fighter's bouts."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        # Only the June bucket carries the card; July is empty.
        if params and params.get("dates") == "202606":
            return ufc_scoreboard_data
        return {"events": []}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        MMA_LEAGUE, MMA_FIGHTER, date(2026, 6, 1), date(2026, 7, 15)
    )
    assert [params["dates"] for params in calls] == ["202606", "202607"]  # type: ignore[index]
    assert all(params["limit"] == "400" for params in calls)  # type: ignore[index]
    # Only Cassius Dunmore's bout (he is order 1 -> home).
    assert [g.id for g in games] == ["espn:9910001"]
    assert games[0].home_team_id == MMA_FIGHTER.id
    assert games[0].away_team_id is None
    assert games[0].series == "SFC 250: Dunmore vs. Harlow"


async def test_mma_schedule_survives_one_failed_month(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        assert params is not None
        if params["dates"] == "202607":
            raise httpx.ConnectError("July bucket down")
        return ufc_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_schedule(
        MMA_LEAGUE, MMA_FIGHTER, date(2026, 6, 1), date(2026, 7, 15)
    )
    # June still delivers the bout despite the failed July bucket.
    assert [g.id for g in games] == ["espn:9910001"]


# ---------------------------------------------------------------------------
# Method of victory: one bounded core-API call per FINISHED followed bout
# ---------------------------------------------------------------------------

_BOUT_STATUS_URL = (
    "https://sports.core.api.espn.com/v2/sports/mma/leagues/summit"
    "/events/990058854/competitions/9910002/status"
)


def _mma_provider(
    scoreboard: dict[str, Any],
    bout_status: Any,
    calls: list[str],
) -> EspnProvider:
    """A provider whose scoreboard is ``scoreboard`` and core API ``bout_status``.

    Every requested URL is appended to ``calls`` so a test can assert how
    many core-API calls the enrichment actually spent.  ``bout_status`` may
    be an exception instance, which is raised instead of returned.
    """
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(url)
        if "sports.core.api" not in url:
            return scoreboard
        if isinstance(bout_status, Exception):
            raise bout_status
        return bout_status

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    return provider


async def test_mma_schedule_enriches_a_followed_fighters_finished_bout(
    ufc_scoreboard_data: dict[str, Any],
    bout_status_decision_data: dict[str, Any],
) -> None:
    """The finished bout gets ONE core-API call, which adds the stoppage time."""
    calls: list[str] = []
    provider = _mma_provider(ufc_scoreboard_data, bout_status_decision_data, calls)
    games = await provider.get_schedule(
        MMA_LEAGUE, MMA_FINISHED_FIGHTER, date(2026, 6, 1), date(2026, 6, 30)
    )
    assert [g.id for g in games] == ["espn:9910002"]
    result = games[0].fight_result
    assert result is not None
    assert result.method is FightMethod.DECISION
    assert result.detail == "Unanimous"
    assert result.round == 3
    assert result.clock == "5:00"  # only the core feed knows the time
    # Exactly one core-API call, on the https-rewritten bout-status URL.
    core_calls = [url for url in calls if "sports.core.api" in url]
    assert core_calls == [_BOUT_STATUS_URL]


async def test_mma_enrichment_skips_unfinished_and_unfollowed_bouts(
    ufc_scoreboard_data: dict[str, Any],
    bout_status_ko_data: dict[str, Any],
) -> None:
    """The followed fighter's bout is live, so nothing on the card is worth a call."""
    calls: list[str] = []
    provider = _mma_provider(ufc_scoreboard_data, bout_status_ko_data, calls)
    games = await provider.get_schedule(
        MMA_LEAGUE, MMA_FIGHTER, date(2026, 6, 1), date(2026, 6, 30)
    )
    assert [g.id for g in games] == ["espn:9910001"]
    assert games[0].fight_result is None
    assert [url for url in calls if "sports.core.api" in url] == []


@pytest.mark.parametrize(
    "bout_status",
    [
        pytest.param(httpx.ConnectError("core api down"), id="connect-error"),
        pytest.param(TransientProviderError("core api rate limited"), id="transient"),
        # A 200 whose body is an HTML error page: json.JSONDecodeError is
        # raised inside _get_json, not by the HTTP layer.
        pytest.param(json.JSONDecodeError("Expecting value", "<html>503</html>", 0), id="not-json"),
        pytest.param({"result": "not-an-object"}, id="malformed-payload"),
        pytest.param({}, id="empty-payload"),
    ],
)
async def test_mma_fight_result_falls_back_when_the_core_call_is_useless(
    ufc_scoreboard_data: dict[str, Any],
    bout_status: Any,
) -> None:
    """A failed or unparseable status call must never break the bout.

    The schedule still returns, and the bout keeps whatever the scoreboard's
    own status text already told us (here: a unanimous decision, no time).
    """
    calls: list[str] = []
    provider = _mma_provider(ufc_scoreboard_data, bout_status, calls)
    games = await provider.get_schedule(
        MMA_LEAGUE, MMA_FINISHED_FIGHTER, date(2026, 6, 1), date(2026, 6, 30)
    )
    assert [g.id for g in games] == ["espn:9910002"]
    result = games[0].fight_result
    assert result is not None
    assert result.method is FightMethod.DECISION
    assert result.detail == "Unanimous"
    assert result.round == 3
    assert result.clock is None  # the stoppage time stays unknown
    assert len([url for url in calls if "sports.core.api" in url]) == 1


def _finished_card(index: int, fighter_id: str) -> dict[str, Any]:
    """One fight card with a single FINISHED bout, on day ``index`` of June."""
    return {
        "id": f"9900600{index:02d}",
        "name": f"SFC {200 + index}",
        "date": f"2026-06-{index:02d}T00:00Z",
        "competitions": [
            {
                "id": f"9920{index:03d}",
                "status": {
                    "period": 3,
                    "type": {
                        "state": "post",
                        "name": "STATUS_FINAL",
                        "detail": "Final",  # no method: only the core feed knows
                    },
                },
                "competitors": [
                    {"id": fighter_id, "order": 1, "athlete": {"displayName": "Dario Welkin"}},
                    {"id": f"8199{index:02d}", "order": 2, "athlete": {"displayName": "Opponent"}},
                ],
            }
        ],
    }


async def test_mma_fight_result_fanout_is_bounded(
    bout_status_ko_data: dict[str, Any],
) -> None:
    """A followed fighter with more finished bouts than the cap spends the cap.

    An unbounded per-bout fan-out is exactly what rate-limits ESPN into an
    open circuit breaker, so the enrichment stops at
    ``_FIGHT_RESULT_MAX_BOUTS`` — keeping the NEWEST bouts, which are the
    ones being looked at.
    """
    bouts = 20
    assert bouts > _FIGHT_RESULT_MAX_BOUTS
    scoreboard = {
        "events": [
            _finished_card(index, MMA_FINISHED_FIGHTER.provider_key)
            for index in range(1, bouts + 1)
        ]
    }
    calls: list[str] = []
    provider = _mma_provider(scoreboard, bout_status_ko_data, calls)
    games = await provider.get_schedule(
        MMA_LEAGUE, MMA_FINISHED_FIGHTER, date(2026, 6, 1), date(2026, 6, 30)
    )
    assert len(games) == bouts
    core_calls = [url for url in calls if "sports.core.api" in url]
    assert len(core_calls) == _FIGHT_RESULT_MAX_BOUTS
    # The enriched bouts are the newest ones; the older ones are untouched.
    enriched = [game.id for game in games if game.fight_result is not None]
    assert enriched == [f"espn:9920{index:03d}" for index in range(13, bouts + 1)]


async def test_mma_live_games_never_call_the_bout_status_feed(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    """The live path has no team scope, so it could only fan out card-wide."""
    calls: list[str] = []
    provider = _mma_provider(ufc_scoreboard_data, {}, calls)
    games = await provider.get_live_games(MMA_LEAGUE)
    assert len(games) == 3
    assert [url for url in calls if "sports.core.api" in url] == []


async def test_individual_schedule_raises_when_all_chunks_fail() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.ConnectError("everything down")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    with pytest.raises(httpx.ConnectError):
        await provider.get_schedule(
            TENNIS_LEAGUE, TENNIS_PLAYER, date(2026, 6, 8), date(2026, 6, 14)
        )


async def test_tennis_live_games_scans_whole_tour(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    """get_live_games is tour-wide (no team scope): every match on the
    day's scoreboard comes back for live_tick to match by id."""
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        captured["params"] = params
        return tennis_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_live_games(TENNIS_LEAGUE)
    assert captured["url"].endswith("/tennis/coastline/scoreboard")
    assert captured["params"]["limit"] == "400"
    assert len(captured["params"]["dates"]) == 8  # YYYYMMDD
    assert sorted(g.id for g in games) == [
        "espn:9810001",
        "espn:9810002",
        "espn:9810003",
    ]


async def test_mma_live_games_uses_month_bucket(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["params"] = params
        return ufc_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    games = await provider.get_live_games(MMA_LEAGUE)
    # UFC live scan asks for the current month bucket (YYYYMM).
    assert len(captured["params"]["dates"]) == 6
    assert {g.id for g in games} >= {"espn:9910001", "espn:9910002"}


async def test_get_game_state_for_bout_scans_scoreboard(
    ufc_scoreboard_data: dict[str, Any],
) -> None:
    """The /summary endpoint is unreliable for individual sports, so
    get_game_state finds the competition by id on the scoreboard."""
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        return ufc_scoreboard_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    state = await provider.get_game_state(MMA_LEAGUE, "9910001")
    assert "/scoreboard" in captured["url"]  # not /summary
    assert state is not None
    assert state.game_id == "espn:9910001"
    assert state.phase is GamePhase.IN_PROGRESS
    assert state.period_label == "R2"
    # An unknown competition id yields None.
    assert await provider.get_game_state(MMA_LEAGUE, "does-not-exist") is None


async def test_tennis_get_standings_uses_rankings_endpoint(
    tennis_rankings_data: dict[str, Any],
) -> None:
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        return tennis_rankings_data

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    standings = await provider.get_standings(TENNIS_LEAGUE)
    assert captured["url"].endswith("/tennis/coastline/rankings")
    assert standings.rows[0].team_name == "Idris Calloway"
    assert standings.rows[0].rank == 1


async def test_mma_get_standings_is_empty() -> None:
    provider = EspnProvider()
    called = False

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        nonlocal called
        called = True
        return {}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    standings = await provider.get_standings(MMA_LEAGUE)
    assert standings.league_id == MMA_LEAGUE.id
    assert standings.rows == ()
    assert called is False  # no network call for an empty MMA table


async def test_individual_get_roster_is_empty() -> None:
    provider = EspnProvider()
    called = False

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        nonlocal called
        called = True
        return {}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    tennis_roster = await provider.get_roster(TENNIS_LEAGUE, TENNIS_PLAYER)
    mma_roster = await provider.get_roster(MMA_LEAGUE, MMA_FIGHTER)
    assert tennis_roster.team_id == TENNIS_PLAYER.id
    assert tennis_roster.players == ()
    assert mma_roster.players == ()
    assert called is False  # individual sports never hit the roster endpoint


async def test_individual_get_news_is_best_effort() -> None:
    """Individual-sport news omits the team param and survives upstream
    failure with an empty list (the news service still adds Google News)."""
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def ok_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["params"] = params
        return {"articles": []}

    provider._get_json = ok_get_json  # type: ignore[method-assign]
    assert await provider.get_news(TENNIS_LEAGUE, TENNIS_PLAYER) == []
    # No per-athlete team param on the individual-sport news endpoint.
    assert captured["params"] == {"limit": "20"}

    async def failing_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.ConnectError("news down")

    provider._get_json = failing_get_json  # type: ignore[method-assign]
    assert await provider.get_news(MMA_LEAGUE, MMA_FIGHTER) == []


def test_individual_period_normalization_scheduled_guard(
    tennis_scoreboard_data: dict[str, Any],
) -> None:
    """The scheduled/postponed -> (0, "", None, False) guard holds for
    individual sports too (the scheduled doubles match)."""
    games = {g.id: g for g in _parse_individual_scoreboard(tennis_scoreboard_data, TENNIS_LEAGUE)}
    state = games["espn:9810003"].state
    assert state is not None
    assert state.phase is GamePhase.SCHEDULED
    assert state.period == 0
    assert state.period_label == ""
    assert state.clock is None
    assert state.is_intermission is False


# ---------------------------------------------------------------------------
# Golf: leaderboard Events (one tournament, a field on a board)
#
# Payload shape verified live against the real PGA feed (see golf.py): one
# ``events[]`` entry per tournament, ``competitions[0]`` the tournament,
# ``competitions[0].competitors[]`` the field.  Each golfer carries
# ``order`` (pre-sorted, 1 = leader), a to-par display ``score`` string,
# the athlete under ``athlete`` (whose id is null — the ESPN athlete id is
# on ``competitor.id``), and per-round ``linescores`` whose in-progress
# entry nests per-hole linescores (the "thru N" count).
# ---------------------------------------------------------------------------

GOLF_LEAGUE = League(
    id="crestmoor-golf-tour",
    sport=Sport.GOLF,
    name="Crestmoor Golf Tour",
    provider="espn",
    provider_key="golf/crestmoor",
)


def _golf_round_entry(*, value: Any = None, holes: int = 0) -> dict[str, Any]:
    """One round entry in a golfer's top-level ``linescores``.

    A present ``value`` marks the round complete; while the round is in
    progress there is no value yet and the nested per-hole linescores are
    the "thru N" count.  ``holes`` is a bare count — the parser only reads
    the nested list's length, so placeholders stand in for hole scores.
    """
    entry: dict[str, Any] = {"linescores": [{"hole": n} for n in range(1, holes + 1)]}
    if value is not None:
        entry["value"] = value
    return entry


def _golf_competitor(
    *,
    athlete_id: str | None = "90001",
    name: str | None = "Marlow Fenwick",
    order: Any = 1,
    score: Any = "E",
    rounds: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One golfer on the board: the ESPN athlete id lives on
    ``competitor.id`` (``athlete.id`` is null on the real feed), ``order``
    is the pre-sorted board position, ``score`` the to-par display."""
    competitor: dict[str, Any] = {
        "id": athlete_id,
        "type": "athlete",
        "order": order,
        "score": score,
        "athlete": {"id": None, "displayName": name},
    }
    if rounds is not None:
        competitor["linescores"] = rounds
    return competitor


def _golf_status(
    *,
    state: str,
    name: str,
    period: int = 0,
    detail: str | None = None,
    short_detail: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    stype: dict[str, Any] = {"state": state, "name": name}
    if detail is not None:
        stype["detail"] = detail
    if short_detail is not None:
        stype["shortDetail"] = short_detail
    if description is not None:
        stype["description"] = description
    return {"period": period, "type": stype}


def _golf_event(
    *,
    event_id: str = "8800001",
    name: str | None = "Crestmoor Pines Invitational",
    date_str: str | None = "2026-06-11T12:00Z",
    end_date: str | None = "2026-06-14T22:00Z",
    status: dict[str, Any] | None = None,
    competitors: Any = None,
    venue: str | None = "Whispering Dunes Golf Club",
) -> dict[str, Any]:
    """One golf tournament event: ``competitions[0]`` is the tournament and
    its ``competitors`` the field.  None-valued knobs omit the key entirely
    so defensive "missing" branches can be exercised."""
    competition: dict[str, Any] = {"id": event_id}
    if date_str is not None:
        competition["date"] = date_str
    if end_date is not None:
        competition["endDate"] = end_date
    if status is not None:
        competition["status"] = status
    if competitors is not None:
        competition["competitors"] = competitors
    if venue is not None:
        competition["venue"] = {"fullName": venue}
    event: dict[str, Any] = {"id": event_id, "competitions": [competition]}
    if name is not None:
        event["name"] = name
    return event


def test_golf_scoreboard_parses_tournaments_and_skips_malformed() -> None:
    """One Event per tournament; junk entries and an id-less event drop out
    without sinking the rest of the board."""
    payload = {
        "events": [
            _golf_event(),
            "not-an-event",
            {"name": "Missing Id Open"},  # no id -> skipped
        ]
    }
    events = _parse_golf_scoreboard(payload, GOLF_LEAGUE)
    assert [event.id for event in events] == ["espn:8800001"]
    assert events[0].league_id == GOLF_LEAGUE.id
    assert events[0].name == "Crestmoor Pines Invitational"


def test_golf_scoreboard_empty_without_events_list() -> None:
    assert _parse_golf_scoreboard({}, GOLF_LEAGUE) == []
    assert _parse_golf_scoreboard({"events": "nope"}, GOLF_LEAGUE) == []
    # A non-dict payload degrades to no events rather than raising.
    assert _parse_golf_scoreboard(None, GOLF_LEAGUE) == []


def test_golf_event_scheduled_has_no_round_label_or_thru() -> None:
    """Before tee-off the phase is SCHEDULED and the round label is
    suppressed (even when the feed already carries one); no golfer shows a
    detail yet."""
    status = _golf_status(state="pre", name="STATUS_SCHEDULED", detail="Round 1")
    event = _parse_golf_event(
        _golf_event(status=status, competitors=[_golf_competitor()]),
        GOLF_LEAGUE,
    )
    assert event is not None
    assert event.phase is GamePhase.SCHEDULED
    assert event.round_label == ""
    assert event.leaderboard[0].detail is None
    assert event.start_time == datetime(2026, 6, 11, 12, 0, tzinfo=timezone.utc)
    assert event.end_time == datetime(2026, 6, 14, 22, 0, tzinfo=timezone.utc)
    assert event.venue == "Whispering Dunes Golf Club"
    assert event.last_update is not None


def test_golf_event_in_progress_round_label_and_board() -> None:
    status = _golf_status(
        state="in",
        name="STATUS_IN_PROGRESS",
        period=2,
        detail="Round 2 - Play Complete",
    )
    competitors = [
        _golf_competitor(
            athlete_id="90001",
            name="Marlow Fenwick",
            order=1,
            score="-10",
            rounds=[
                _golf_round_entry(value=66.0, holes=18),
                _golf_round_entry(value=65.0, holes=18),
            ],
        ),
        _golf_competitor(
            athlete_id="90002",
            name="Dashiell Crowe",
            order=2,
            score="-8",
            rounds=[
                _golf_round_entry(value=68.0, holes=18),
                _golf_round_entry(holes=11),
            ],
        ),
    ]
    event = _parse_golf_event(_golf_event(status=status, competitors=competitors), GOLF_LEAGUE)
    assert event is not None
    assert event.phase is GamePhase.IN_PROGRESS
    # "Round 2 - Play Complete" trims to the bare round phrase.
    assert event.round_label == "Round 2"
    leader, chaser = event.leaderboard
    assert (leader.position, leader.position_label, leader.score) == (1, "1", "-10")
    # A completed last round (value + 18 holes) reads "F"...
    assert leader.detail == "F"
    # ...while the chaser's in-progress round shows the hole count.
    assert (chaser.position_label, chaser.score, chaser.detail) == ("2", "-8", "thru 11")


def test_golf_event_final_marks_every_golfer_f() -> None:
    """Once the tournament is FINAL every row is "F" — no linescores
    needed; the phase alone decides the detail."""
    status = _golf_status(
        state="post",
        name="STATUS_FINAL",
        period=4,
        detail="Final Round - Play Complete",
    )
    event = _parse_golf_event(
        _golf_event(status=status, competitors=[_golf_competitor(score="-16")]),
        GOLF_LEAGUE,
    )
    assert event is not None
    assert event.phase is GamePhase.FINAL
    assert event.round_label == "Final Round"
    assert all(row.detail == "F" for row in event.leaderboard)


def test_golf_event_postponed_and_canceled_map_from_status_name() -> None:
    # _map_phase reads POSTPON/CANCEL out of the type name even while the
    # state still says "pre".
    postponed = _parse_golf_event(
        _golf_event(
            status=_golf_status(state="pre", name="STATUS_POSTPONED", detail="Round 1 - Postponed")
        ),
        GOLF_LEAGUE,
    )
    assert postponed is not None
    assert postponed.phase is GamePhase.POSTPONED
    # The trailing status clause is trimmed from the round phrase.
    assert postponed.round_label == "Round 1"
    canceled = _parse_golf_event(
        _golf_event(status=_golf_status(state="pre", name="STATUS_CANCELED")),
        GOLF_LEAGUE,
    )
    assert canceled is not None
    assert canceled.phase is GamePhase.CANCELED
    assert canceled.round_label == ""  # no round phrase and no period


# ---------------------------------------------------------------------------
# Round label: detail phrase -> period fallback
# ---------------------------------------------------------------------------


def test_golf_round_label_prefers_leading_round_phrase() -> None:
    status = _golf_status(state="in", name="STATUS_IN_PROGRESS", detail="ROUND 3 - PLAY SUSPENDED")
    # Casing is normalized to a title-case round phrase.
    assert _golf_round_label(status, 3) == "Round 3"


def test_golf_round_label_keeps_final_round_and_playoff_whole() -> None:
    # "Final Round"/"Playoff" carry no trailing status clause to trim.
    final = _golf_status(
        state="in", name="STATUS_IN_PROGRESS", detail="Final Round - Play Complete"
    )
    playoff = _golf_status(state="in", name="STATUS_IN_PROGRESS", detail="Playoff - Hole 2")
    assert _golf_round_label(final, 4) == "Final Round"
    assert _golf_round_label(playoff, 4) == "Playoff"


def test_golf_round_label_falls_through_detail_keys() -> None:
    # A detail with no round phrase is passed over for shortDetail, then
    # description — the first recognizable phrase wins.
    status = _golf_status(
        state="in",
        name="STATUS_IN_PROGRESS",
        detail="18th Hole",
        short_detail="Round 2 - Play Complete",
    )
    assert _golf_round_label(status, 2) == "Round 2"
    desc_only = _golf_status(state="in", name="STATUS_IN_PROGRESS", description="Round 1")
    assert _golf_round_label(desc_only, 1) == "Round 1"


def test_golf_round_label_falls_back_to_period_then_empty() -> None:
    # No recognizable round phrase anywhere: the period number stands in.
    status = _golf_status(state="in", name="STATUS_IN_PROGRESS", detail="In Progress")
    assert _golf_round_label(status, 3) == "Round 3"
    assert _golf_round_label(status, 0) == ""
    # A non-dict status.type is tolerated the same way.
    assert _golf_round_label({"period": 2, "type": "nope"}, 2) == "Round 2"


# ---------------------------------------------------------------------------
# Per-golfer detail: "thru N" / "F" from round+hole linescores
# ---------------------------------------------------------------------------


def test_golf_detail_none_without_linescores() -> None:
    # Before tee-off there is nothing to report (not "thru 0").
    competitor = _golf_competitor()
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) is None
    competitor["linescores"] = []
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) is None
    competitor["linescores"] = "nope"
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) is None


def test_golf_detail_thru_from_in_progress_round() -> None:
    competitor = _golf_competitor(
        rounds=[_golf_round_entry(value=68.0, holes=18), _golf_round_entry(holes=11)]
    )
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) == "thru 11"
    # A full 18 holes without a round value yet still reads "F".
    competitor["linescores"] = [
        _golf_round_entry(value=68.0, holes=18),
        _golf_round_entry(holes=18),
    ]
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) == "F"


def test_golf_detail_completed_round() -> None:
    # 18 holes + a value: finished for the day.
    competitor = _golf_competitor(rounds=[_golf_round_entry(value=70.0, holes=18)])
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) == "F"
    # A recorded round value with fewer than 18 holes still shows thru.
    competitor["linescores"] = [_golf_round_entry(value=33.0, holes=9)]
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) == "thru 9"
    # A value with no hole breakdown at all counts as complete.
    competitor["linescores"] = [{"value": 70.0}]
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) == "F"


def test_golf_detail_walks_back_past_empty_placeholders() -> None:
    # ESPN pads future rounds with empty entries; the most recent round
    # with real play decides the detail.
    competitor = _golf_competitor(
        rounds=[
            _golf_round_entry(value=69.0, holes=18),
            {"linescores": []},  # tomorrow's placeholder: no value, no holes
        ]
    )
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) == "F"
    # Junk entries and non-list holes are tolerated the same way.
    competitor["linescores"] = [
        _golf_round_entry(value=69.0, holes=18),
        "junk",
        {"value": None, "linescores": "nope"},
    ]
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) == "F"
    # Only placeholders -> before tee-off -> None.
    competitor["linescores"] = [{"linescores": []}]
    assert _golf_detail(competitor, GamePhase.IN_PROGRESS) is None


# ---------------------------------------------------------------------------
# To-par score normalization
# ---------------------------------------------------------------------------


def test_golf_score_display_string_passthrough() -> None:
    # ESPN ships the to-par score as a display string already; it is kept
    # verbatim (bar surrounding whitespace).
    for raw, expected in [("-10", "-10"), ("E", "E"), ("+3", "+3"), ("  -7 ", "-7")]:
        assert _golf_score(_golf_competitor(score=raw)) == expected


def test_golf_score_numeric_coercion() -> None:
    # Numeric scores format as to-par strings; zero is even par.
    for raw, expected in [(-4, "-4"), (0, "E"), (3, "+3"), (2.0, "+2")]:
        assert _golf_score(_golf_competitor(score=raw)) == expected
    # A bool is an int subclass but never a score.
    assert _golf_score(_golf_competitor(score=True)) == "E"


def test_golf_score_dict_display_value() -> None:
    assert _golf_score(_golf_competitor(score={"displayValue": "-5"})) == "-5"
    # A blank or absent displayValue degrades to even par.
    assert _golf_score(_golf_competitor(score={"displayValue": "  "})) == "E"
    assert _golf_score(_golf_competitor(score={})) == "E"


def test_golf_score_missing_or_blank_is_even_par() -> None:
    competitor = _golf_competitor()
    del competitor["score"]
    assert _golf_score(competitor) == "E"
    assert _golf_score(_golf_competitor(score="")) == "E"
    assert _golf_score(_golf_competitor(score=None)) == "E"


# ---------------------------------------------------------------------------
# Leaderboard: ordering, ties, malformed rows
# ---------------------------------------------------------------------------


def test_golf_leaderboard_orders_and_labels_field() -> None:
    competitors = [
        _golf_competitor(athlete_id="90003", name="Ellis Hartley", order=3, score="-4"),
        _golf_competitor(athlete_id="90001", name="Marlow Fenwick", order=1, score="-10"),
        _golf_competitor(athlete_id="90002", name="Dashiell Crowe", order=2, score="-7"),
    ]
    rows = _leaderboard(competitors, GamePhase.IN_PROGRESS)
    # ESPN pre-sorts by order, but the board re-sorts defensively.
    assert [row.name for row in rows] == ["Marlow Fenwick", "Dashiell Crowe", "Ellis Hartley"]
    assert [(row.position, row.position_label) for row in rows] == [(1, "1"), (2, "2"), (3, "3")]


def test_golf_leaderboard_ties_share_t_label() -> None:
    """ESPN never flags ties: equal display scores collapse to a shared
    "T{n}" label at the position of the tied group."""
    competitors = [
        _golf_competitor(athlete_id="90001", name="Marlow Fenwick", order=1, score="-10"),
        _golf_competitor(athlete_id="90002", name="Dashiell Crowe", order=2, score="-8"),
        _golf_competitor(athlete_id="90003", name="Ellis Hartley", order=2, score="-8"),
        _golf_competitor(athlete_id="90004", name="Soren Vale", order=4, score="-6"),
        _golf_competitor(athlete_id="90005", name="Bram Kessler", order=4, score="-6"),
        _golf_competitor(athlete_id="90006", name="Wren Halloway", order=4, score="-6"),
    ]
    rows = _leaderboard(competitors, GamePhase.IN_PROGRESS)
    assert [(row.position, row.position_label) for row in rows] == [
        (1, "1"),
        (2, "T2"),
        (2, "T2"),
        (4, "T4"),
        (4, "T4"),
        (4, "T4"),
    ]


def test_golf_leaderboard_skips_malformed_and_non_dict_entries() -> None:
    """A nameless golfer or a junk entry drops out (with a warning);
    position numbers come from ``order`` so the rest of the board stays
    put."""
    competitors = [
        _golf_competitor(athlete_id="90001", name="Marlow Fenwick", order=1, score="-10"),
        "junk",
        _golf_competitor(athlete_id="90002", name=None, order=2, score="-8"),  # no name
        _golf_competitor(athlete_id="90003", name="Ellis Hartley", order=3, score="-6"),
    ]
    rows = _leaderboard(competitors, GamePhase.IN_PROGRESS)
    assert [row.name for row in rows] == ["Marlow Fenwick", "Ellis Hartley"]
    # The skipped slot stays skipped — no renumbering.
    assert [(row.position, row.position_label) for row in rows] == [(1, "1"), (3, "3")]


def test_golf_leaderboard_tie_counts_reflect_surviving_rows() -> None:
    """Tie labels are computed over the rows actually shown: a malformed
    golfer who drops out of the board must not tie the surviving row.

    Behavior change: this replaces the old pin
    (``test_golf_leaderboard_tie_count_includes_skipped_row``) where the
    nameless golfer's score still forced the visible row into a "T1"
    label even though no second row was shown."""
    competitors = [
        _golf_competitor(athlete_id="90001", name="Marlow Fenwick", order=1, score="-10"),
        _golf_competitor(athlete_id="90002", name=None, order=1, score="-10"),  # skipped
    ]
    rows = _leaderboard(competitors, GamePhase.IN_PROGRESS)
    assert [(row.position, row.position_label) for row in rows] == [(1, "1")]


def test_golf_leaderboard_sequential_fallback_covers_position_and_label() -> None:
    # A missing order falls back to board sequence for BOTH the label and
    # the numeric position (they can no longer disagree).
    # Behavior change: the old pin
    # (``test_golf_leaderboard_falls_back_to_sequential_position_without_order``)
    # asserted the numeric position degraded to 0 while the label said "1".
    # A string order still coerces.
    competitors = [
        _golf_competitor(athlete_id="90001", name="Marlow Fenwick", order=None, score="-10"),
        _golf_competitor(athlete_id="90002", name="Dashiell Crowe", order="3", score="-8"),
    ]
    rows = _leaderboard(competitors, GamePhase.IN_PROGRESS)
    assert [(row.position, row.position_label) for row in rows] == [(1, "1"), (3, "3")]


def test_golf_leader_row_carries_espn_athlete_id_transiently() -> None:
    """``player_id`` carries the ESPN athlete id (from ``competitor.id``)
    for the scheduler to rewrite to an internal followed-golfer id; a
    competitor without one gets None."""
    rows = _leaderboard(
        [
            _golf_competitor(athlete_id="90001", name="Marlow Fenwick", order=1, score="-10"),
            _golf_competitor(athlete_id=None, name="Dashiell Crowe", order=2, score="-8"),
        ],
        GamePhase.IN_PROGRESS,
    )
    assert rows[0].player_id == "90001"
    assert rows[1].player_id is None


# ---------------------------------------------------------------------------
# Event-level defensive branches
# ---------------------------------------------------------------------------


def test_golf_event_requires_id_and_name() -> None:
    assert _parse_golf_event({"name": "No Id Open"}, GOLF_LEAGUE) is None
    assert _parse_golf_event({"id": "  ", "name": "Blank Id Open"}, GOLF_LEAGUE) is None
    assert _parse_golf_event({"id": "8800002"}, GOLF_LEAGUE) is None
    # shortName stands in when name is absent.
    event = _parse_golf_event(
        {"id": "8800002", "shortName": "Pines Inv.", "date": "2026-06-11T12:00Z"},
        GOLF_LEAGUE,
    )
    assert event is not None
    assert event.name == "Pines Inv."
    # A non-dict event is skipped, never fatal.
    assert _parse_golf_event("not-an-event", GOLF_LEAGUE) is None


def test_golf_event_start_time_falls_back_to_event_date() -> None:
    # The competition's date wins; the event date is the fallback.
    event = _parse_golf_event(
        {
            "id": "8800003",
            "name": "Fallback Date Open",
            "date": "2026-06-11T12:00Z",
            "competitions": [{"id": "8800003"}],
        },
        GOLF_LEAGUE,
    )
    assert event is not None
    assert event.start_time == datetime(2026, 6, 11, 12, 0, tzinfo=timezone.utc)
    # No usable date anywhere -> the tournament is dropped.
    assert _parse_golf_event(_golf_event(date_str=None), GOLF_LEAGUE) is None
    assert _parse_golf_event(_golf_event(date_str="not-a-date"), GOLF_LEAGUE) is None


def test_golf_event_end_time_optional_and_falls_back() -> None:
    raw = _golf_event(end_date=None)
    raw["endDate"] = "2026-06-15T00:00Z"  # event-level endDate fallback
    event = _parse_golf_event(raw, GOLF_LEAGUE)
    assert event is not None
    assert event.end_time == datetime(2026, 6, 15, 0, 0, tzinfo=timezone.utc)
    # No endDate anywhere: end_time stays None (the window check treats
    # the tournament as a single-day span).
    event = _parse_golf_event(_golf_event(end_date=None), GOLF_LEAGUE)
    assert event is not None
    assert event.end_time is None


def test_golf_event_status_falls_back_to_event_level() -> None:
    # No competition status: the event-level status dict stands in.
    raw = _golf_event()
    raw["status"] = _golf_status(state="in", name="STATUS_IN_PROGRESS", period=1, detail="Round 1")
    event = _parse_golf_event(raw, GOLF_LEAGUE)
    assert event is not None
    assert event.phase is GamePhase.IN_PROGRESS
    assert event.round_label == "Round 1"
    # A non-dict competition status is treated as missing.
    raw = _golf_event()
    raw["competitions"][0]["status"] = "nope"
    event = _parse_golf_event(raw, GOLF_LEAGUE)
    assert event is not None
    assert event.phase is GamePhase.SCHEDULED
    assert event.round_label == ""


def test_golf_event_tolerates_missing_or_junk_competitions() -> None:
    # No competitions array at all: the event date + an empty board.
    event = _parse_golf_event(
        {"id": "8800004", "name": "Bare Bones Open", "date": "2026-06-11T12:00Z"},
        GOLF_LEAGUE,
    )
    assert event is not None
    assert event.phase is GamePhase.SCHEDULED
    assert event.leaderboard == ()
    assert event.venue is None
    # An empty array or a junk first entry degrades the same way.
    for junk_competitions in ([], ["junk"]):
        parsed = _parse_golf_event(
            {
                "id": "8800004",
                "name": "Bare Bones Open",
                "date": "2026-06-11T12:00Z",
                "competitions": junk_competitions,
            },
            GOLF_LEAGUE,
        )
        assert parsed is not None
        assert parsed.leaderboard == ()


def test_golf_event_competitors_not_a_list_yields_empty_board() -> None:
    event = _parse_golf_event(_golf_event(competitors="nope"), GOLF_LEAGUE)
    assert event is not None
    assert event.leaderboard == ()


def test_golf_event_venue_requires_full_name() -> None:
    event = _parse_golf_event(_golf_event(venue=None), GOLF_LEAGUE)
    assert event is not None
    assert event.venue is None
    # A non-dict venue or an empty/non-string fullName drops to None.
    for junk_venue in ("nope", {"fullName": ""}, {"fullName": 123}):
        raw = _golf_event(venue=None)
        raw["competitions"][0]["venue"] = junk_venue
        event = _parse_golf_event(raw, GOLF_LEAGUE)
        assert event is not None
        assert event.venue is None


def test_golf_event_period_coercion_and_non_dict_type() -> None:
    # A junk status.type resolves from empty strings (SCHEDULED), and a
    # string period still coerces (unused while scheduled).
    raw = _golf_event(status={"period": "3", "type": "nope"})
    event = _parse_golf_event(raw, GOLF_LEAGUE)
    assert event is not None
    assert event.phase is GamePhase.SCHEDULED
    assert event.round_label == ""


# ---------------------------------------------------------------------------
# Tournament/window overlap
# ---------------------------------------------------------------------------


def test_golf_event_overlaps_window() -> None:
    """A tournament runs Thu–Sun: any window touching its day span counts,
    even when the first round preceded the window."""
    event = _parse_golf_event(_golf_event(), GOLF_LEAGUE)  # Jun 11 -> Jun 14, 2026
    assert event is not None
    # Window inside the span, and windows the tournament spills into.
    assert _event_overlaps_window(event, date(2026, 6, 12), date(2026, 6, 13))
    assert _event_overlaps_window(event, date(2026, 6, 14), date(2026, 6, 18))
    assert _event_overlaps_window(event, date(2026, 6, 1), date(2026, 6, 11))
    # Entirely before / after: no overlap.
    assert not _event_overlaps_window(event, date(2026, 6, 1), date(2026, 6, 10))
    assert not _event_overlaps_window(event, date(2026, 6, 15), date(2026, 6, 18))
    # Without an endDate the span collapses to the start day.
    one_day = _parse_golf_event(_golf_event(end_date=None), GOLF_LEAGUE)
    assert one_day is not None
    assert _event_overlaps_window(one_day, date(2026, 6, 11), date(2026, 6, 11))
    assert not _event_overlaps_window(one_day, date(2026, 6, 12), date(2026, 6, 12))


# ---------------------------------------------------------------------------
# Provider methods for a leaderboard (golf) league
# ---------------------------------------------------------------------------


def _golf_scoreboard_payload() -> dict[str, Any]:
    """Two fictional tournaments: one live this week, one finished in May."""
    return {
        "events": [
            _golf_event(
                event_id="8800001",
                status=_golf_status(
                    state="in",
                    name="STATUS_IN_PROGRESS",
                    period=2,
                    detail="Round 2 - Play Complete",
                ),
                competitors=[
                    _golf_competitor(
                        athlete_id="90001",
                        name="Marlow Fenwick",
                        order=1,
                        score="-10",
                        rounds=[_golf_round_entry(value=66.0, holes=18)],
                    ),
                    _golf_competitor(
                        athlete_id="90002",
                        name="Dashiell Crowe",
                        order=2,
                        score="-8",
                        rounds=[_golf_round_entry(holes=11)],
                    ),
                ],
            ),
            _golf_event(
                event_id="8800002",
                name="Harbor Dunes Classic",
                date_str="2026-05-14T12:00Z",
                end_date="2026-05-17T22:00Z",
                status=_golf_status(
                    state="post",
                    name="STATUS_FINAL",
                    period=4,
                    detail="Final Round - Play Complete",
                ),
            ),
        ]
    }


async def test_golf_get_events_filters_to_window() -> None:
    """get_events issues one ranged scoreboard call per chunk and keeps
    only tournaments whose span overlaps the window."""
    provider = EspnProvider()
    calls: list[dict[str, str] | None] = []

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        calls.append(params)
        return _golf_scoreboard_payload()

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    events = await provider.get_events(GOLF_LEAGUE, date(2026, 6, 8), date(2026, 6, 14))
    # One ranged call covers the week (limit=400).
    assert calls == [{"dates": "20260608-20260614", "limit": "400"}]
    # The May classic falls outside the window; the live tournament stays.
    assert [event.id for event in events] == ["espn:8800001"]
    board = events[0].leaderboard
    assert [(row.name, row.detail) for row in board] == [
        ("Marlow Fenwick", "F"),
        ("Dashiell Crowe", "thru 11"),
    ]


async def test_golf_get_events_non_leaderboard_league_short_circuits() -> None:
    provider = EspnProvider()
    called = False

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        nonlocal called
        called = True
        return {}

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    # Golf is the only leaderboard sport; everyone else skips the fetch.
    assert await provider.get_events(BASKETBALL_LEAGUE, date(2026, 6, 8), date(2026, 6, 14)) == []
    assert called is False


async def test_golf_get_events_survives_one_failed_chunk() -> None:
    """A long window chunks by month; a failed chunk loses nothing from
    the others, and duplicates across chunks merge by event id."""
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        assert params is not None
        if params["dates"].startswith("202607"):
            raise httpx.ConnectError("July bucket down")
        return _golf_scoreboard_payload()

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    events = await provider.get_events(GOLF_LEAGUE, date(2026, 5, 1), date(2026, 7, 15))
    # May + June chunks both carry both tournaments; the merge dedupes
    # them and the failed July chunk drops nothing.  Sorted by start time.
    assert [event.id for event in events] == ["espn:8800002", "espn:8800001"]


async def test_golf_get_events_raises_when_all_chunks_fail() -> None:
    provider = EspnProvider()

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        raise httpx.ConnectError("everything down")

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    with pytest.raises(httpx.ConnectError):
        await provider.get_events(GOLF_LEAGUE, date(2026, 6, 8), date(2026, 6, 14))


async def test_golf_get_events_falls_back_to_month_buckets() -> None:
    """A refused range degrades to the month bucket for leaderboard
    events as well; the overlap filter still trims to the window."""
    provider = EspnProvider()
    calls: list[dict[str, str]] = []
    provider._get_json = _month_only_espn(  # type: ignore[method-assign]
        {"202606": _golf_scoreboard_payload()}, calls
    )
    events = await provider.get_events(GOLF_LEAGUE, date(2026, 6, 8), date(2026, 6, 14))
    assert calls == [
        {"dates": "20260608-20260614", "limit": "400"},
        {"dates": "202606", "limit": "1000"},
    ]
    # The May classic falls outside the window; the live tournament stays.
    assert [event.id for event in events] == ["espn:8800001"]


async def test_golf_get_event_state_scans_scoreboard_by_id() -> None:
    """Golf's /summary endpoint is unreliable, so the current scoreboard
    is scanned for the tournament whose id matches."""
    provider = EspnProvider()
    captured: dict[str, Any] = {}

    async def fake_get_json(url: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        captured["url"] = url
        return _golf_scoreboard_payload()

    provider._get_json = fake_get_json  # type: ignore[method-assign]
    event = await provider.get_event_state(GOLF_LEAGUE, "8800001")
    assert "/scoreboard" in captured["url"]  # not /summary
    assert event is not None
    assert event.id == "espn:8800001"
    assert event.phase is GamePhase.IN_PROGRESS
    # An unknown tournament id yields None.
    assert await provider.get_event_state(GOLF_LEAGUE, "does-not-exist") is None
    # Non-leaderboard leagues never fetch at all.
    assert await provider.get_event_state(BASKETBALL_LEAGUE, "8800001") is None
