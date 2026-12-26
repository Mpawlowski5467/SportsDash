"""ESPN byathlete leaders: label-index + positional value parsing."""

from __future__ import annotations

import httpx
import pytest

from app.models.domain import Sport
from app.providers import espn_leaders


def test_label_index_finds_stat_position() -> None:
    categories = [
        {"name": "general", "labels": ["GP", "MIN"]},
        {"name": "offensive", "labels": ["PTS", "FGM", "FGA"]},
    ]
    assert espn_leaders._label_index(categories, "offensive", "PTS") == 0
    assert espn_leaders._label_index(categories, "offensive", "FGA") == 2
    assert espn_leaders._label_index(categories, "offensive", "REB") is None
    assert espn_leaders._label_index(categories, "missing", "PTS") is None


def test_value_at_reads_positional_total() -> None:
    block = {
        "categories": [
            {"name": "offensive", "totals": ["28.4", "10.1", "21.7"]},
        ]
    }
    assert espn_leaders._value_at(block, "offensive", 0) == 28.4
    assert espn_leaders._value_at(block, "offensive", 2) == 21.7
    # Out-of-range index or missing category -> None.
    assert espn_leaders._value_at(block, "offensive", 9) is None
    assert espn_leaders._value_at(block, "defensive", 0) is None


def test_supports_only_us_team_sports() -> None:
    assert espn_leaders.supports(Sport.BASKETBALL)
    assert espn_leaders.supports(Sport.BASEBALL)
    assert espn_leaders.supports(Sport.HOCKEY)
    assert not espn_leaders.supports(Sport.SOCCER)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", None, {}, "bad"])
def test_nonfinite_or_invalid_statistics_are_skipped(value):
    assert (
        espn_leaders._value_at(
            {"categories": [{"name": "offensive", "totals": [value]}]}, "offensive", 0
        )
        is None
    )


@pytest.mark.parametrize("categories", [None, 12, "bad", {}])
def test_malformed_category_lists_are_skipped(categories):
    assert espn_leaders._value_at({"categories": categories}, "offensive", 0) is None


async def test_leaders_include_provider_headshots_and_skip_bad_records(monkeypatch):
    payload = {
        "categories": [{"name": "offensive", "labels": ["PTS"]}],
        "athletes": [
            {
                "athlete": {
                    "id": "101",
                    "displayName": "Rowan Vale",
                    "headshot": {"href": "https://img.example/rowan.png"},
                },
                "categories": [{"name": "offensive", "totals": [25]}],
            },
            {"athlete": {"id": "102", "displayName": "Sable Marsh"}, "categories": 42},
        ],
    }
    client_type = httpx.AsyncClient
    monkeypatch.setattr(
        espn_leaders.httpx,
        "AsyncClient",
        lambda **kwargs: client_type(
            **kwargs,
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)),
        ),
    )
    rows = await espn_leaders.fetch_league_leaders("basketball/harbor", Sport.BASKETBALL)
    assert len(rows) == 1
    assert rows[0].photo_url == "https://img.example/rowan.png"


async def test_leaders_fetch_failure_raises_instead_of_reading_as_empty(monkeypatch):
    """``[]`` is kept for a feed that answered with nothing; one that cannot
    be fetched is a typed error, so the route can tell an outage apart."""
    answers = [
        httpx.Response(503, text="feed down"),
        httpx.Response(200, json={"categories": [], "athletes": []}),
    ]
    client_type = httpx.AsyncClient
    monkeypatch.setattr(
        espn_leaders.httpx,
        "AsyncClient",
        lambda **kwargs: client_type(
            **kwargs, transport=httpx.MockTransport(lambda req: answers.pop(0))
        ),
    )
    with pytest.raises(espn_leaders.EspnLeadersError):
        await espn_leaders.fetch_league_leaders("basketball/harbor", Sport.BASKETBALL)
    assert await espn_leaders.fetch_league_leaders("basketball/harbor", Sport.BASKETBALL) == []


# --- a soccer season's scorers -------------------------------------------------


def _scorer(name: str, goals: object, team: str = "Glimmer Foxes") -> dict:
    return {
        "displayValue": "Matches: 16, Goals: 15",
        "value": goals,
        "athlete": {
            "id": "7",
            "displayName": name,
            "team": {
                "id": "77",
                "displayName": team,
                "logos": [{"href": "https://a.espncdn.com/i/teamlogos/soccer/500/77.png"}],
            },
        },
    }


def _scorers_payload(*entries: object) -> dict:
    return {
        "season": {"year": 2026, "displayName": "2026-27 Harbor Cup"},
        "stats": [
            {"name": "assistsLeaders", "leaders": [_scorer("Not A Scorer", 12.0)]},
            {"name": "goalsLeaders", "leaders": list(entries)},
        ],
    }


def _serve(monkeypatch: pytest.MonkeyPatch, reply: httpx.Response) -> list[httpx.Request]:
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return reply

    real = httpx.AsyncClient
    monkeypatch.setattr(
        espn_leaders.httpx,
        "AsyncClient",
        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs),
    )
    return asked


async def test_season_scorers_reads_goals_not_assists(monkeypatch):
    asked = _serve(
        monkeypatch,
        httpx.Response(
            200, json=_scorers_payload(_scorer("Wren Halloway", 15.0), _scorer("Rook Ashby", 9.0))
        ),
    )

    board = await espn_leaders.fetch_season_scorers("soccer/harbor")

    assert board.season == "2026-27 Harbor Cup"
    assert [(row.player, row.team, row.goals) for row in board.rows] == [
        ("Wren Halloway", "Glimmer Foxes", 15),
        ("Rook Ashby", "Glimmer Foxes", 9),
    ]
    assert board.rows[0].team_logo_url == "https://a.espncdn.com/i/teamlogos/soccer/500/77.png"
    assert asked[0].url.path == "/apis/site/v2/sports/soccer/harbor/statistics"
    assert "season" not in asked[0].url.params


async def test_season_scorers_asks_for_a_season_by_year_and_stops_at_the_limit(monkeypatch):
    asked = _serve(
        monkeypatch,
        httpx.Response(200, json=_scorers_payload(*(_scorer(f"P{n}", 5.0) for n in range(9)))),
    )
    board = await espn_leaders.fetch_season_scorers("soccer/harbor", 2025, limit=4)
    assert [row.player for row in board.rows] == ["P0", "P1", "P2", "P3"]
    assert asked[0].url.params["season"] == "2025"


async def test_season_scorers_skips_what_it_cannot_read(monkeypatch):
    nobody = _scorer("", 4.0)
    teamless = {"value": 3.0, "athlete": {"displayName": "Free Agent"}}
    bad = [None, "x", {}, {"value": 2.0}, nobody]
    bad += [_scorer("Bad Value", value) for value in (None, "4", True, 0.0)]
    _serve(monkeypatch, httpx.Response(200, json=_scorers_payload(*bad, teamless)))

    board = await espn_leaders.fetch_season_scorers("soccer/harbor")

    assert [(row.player, row.team, row.team_logo_url) for row in board.rows] == [
        ("Free Agent", "", None)
    ]


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {},
        {"stats": None},
        {"stats": [{"name": "goalsLeaders"}]},
        {"season": {"displayName": "2027 Harbor Cup"}, "stats": []},
    ],
)
async def test_season_scorers_without_a_list_is_empty_not_an_error(monkeypatch, payload):
    _serve(monkeypatch, httpx.Response(200, json=payload))
    assert (await espn_leaders.fetch_season_scorers("soccer/harbor")).rows == []


@pytest.mark.parametrize("reply", [httpx.Response(502), httpx.Response(200, text="<html>")])
async def test_season_scorers_outage_raises(monkeypatch, reply):
    _serve(monkeypatch, reply)
    with pytest.raises(espn_leaders.EspnLeadersError):
        await espn_leaders.fetch_season_scorers("soccer/harbor")
