"""Unit tests for the TheSportsDB ``lookup_team_info`` enrichment."""

from __future__ import annotations

import httpx
import pytest

from app.services import stadiums
from tests.tsdb_mock import install_tsdb_handler


@pytest.fixture(autouse=True)
def _clear_caches() -> None:
    stadiums._cache.clear()
    stadiums._info_cache.clear()


async def test_lookup_team_info_reads_description_and_founded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "searchteams.php" in request.url.path
        return httpx.Response(
            200,
            json={
                "teams": [
                    {
                        "strTeam": "Chelsea",
                        "strSport": "Soccer",
                        "strStadium": "Stamford Bridge",
                        "strDescriptionEN": "Chelsea Football Club are a club...",
                        "intFormedYear": "1905",
                    }
                ]
            },
        )

    install_tsdb_handler(monkeypatch, handler)

    info = await stadiums.lookup_team_info("Chelsea", sport="soccer")
    assert info is not None
    assert info.description == "Chelsea Football Club are a club..."
    assert info.founded == 1905


async def test_lookup_team_info_reads_venue_description(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hit with an ``idVenue`` also yields the venue record's prose.

    The stadium sub-section of the "About" page reads
    ``strStadiumDescription`` from ``lookupvenue.php`` — one extra paced call
    keyed by the search hit's ``idVenue``.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if "searchteams.php" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "teams": [
                        {
                            "strTeam": "Cinder Foxes",
                            "strSport": "Soccer",
                            "strStadium": "Cinder Arena",
                            "strDescriptionEN": "Cinder Foxes are a fictional club.",
                            "intFormedYear": "1921",
                            "idVenue": "4242",
                        }
                    ]
                },
            )
        assert "lookupvenue.php" in request.url.path
        assert request.url.params["id"] == "4242"
        return httpx.Response(
            200,
            json={
                "venues": [
                    {
                        "strVenue": "Cinder Arena",
                        "strStadiumDescription": "Cinder Arena has hosted the Foxes since 1921.",
                    }
                ]
            },
        )

    install_tsdb_handler(monkeypatch, handler)

    info = await stadiums.lookup_team_info("Cinder Foxes", sport="soccer")
    assert info is not None
    assert info.description == "Cinder Foxes are a fictional club."
    assert info.founded == 1921
    assert info.venue_description == "Cinder Arena has hosted the Foxes since 1921."


async def test_lookup_team_info_venue_failure_keeps_team_facts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed venue lookup degrades to no venue prose, never to no facts."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "searchteams.php" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "teams": [
                        {
                            "strTeam": "Cinder Foxes",
                            "strSport": "Soccer",
                            "strDescriptionEN": "Cinder Foxes are a fictional club.",
                            "intFormedYear": "1921",
                            "idVenue": "4242",
                        }
                    ]
                },
            )
        return httpx.Response(429, text="<html>rate limited</html>")

    install_tsdb_handler(monkeypatch, handler)

    info = await stadiums.lookup_team_info("Cinder Foxes", sport="soccer")
    assert info is not None
    assert info.description == "Cinder Foxes are a fictional club."
    assert info.founded == 1921
    assert info.venue_description is None


async def test_lookup_team_info_without_venue_id_makes_no_venue_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No ``idVenue`` on the hit → no ``lookupvenue.php`` request is spent."""
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "teams": [
                    {
                        "strTeam": "Cinder Foxes",
                        "strSport": "Soccer",
                        "strDescriptionEN": "Cinder Foxes are a fictional club.",
                        "idVenue": "0",
                    }
                ]
            },
        )

    install_tsdb_handler(monkeypatch, handler)

    info = await stadiums.lookup_team_info("Cinder Foxes", sport="soccer")
    assert info is not None
    assert info.venue_description is None
    assert [path for path in calls if "lookupvenue" in path] == []


async def test_lookup_team_info_none_when_no_facts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        # A hit with neither description nor founded year -> None.
        return httpx.Response(
            200,
            json={"teams": [{"strTeam": "Nowhere FC", "strSport": "Soccer"}]},
        )

    install_tsdb_handler(monkeypatch, handler)
    assert await stadiums.lookup_team_info("Nowhere FC", sport="soccer") is None


async def test_lookup_team_info_never_raises_on_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="<html>rate limited</html>")

    install_tsdb_handler(monkeypatch, handler)
    assert await stadiums.lookup_team_info("Chelsea", sport="soccer") is None


async def test_lookup_team_info_empty_name_is_none() -> None:
    assert await stadiums.lookup_team_info("  ") is None


# ---------------------------------------------------------------------------
# Transient failures must NOT poison the cache (the off-season map bug)
# ---------------------------------------------------------------------------


async def test_lookup_stadium_does_not_cache_transient_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A rate-limited (429) lookup is not cached, so a retry still resolves.

    The off-season map bug: during a busy refresh sweep TheSportsDB's shared
    free key returns a 429 for a club's lookup; if that ``None`` were cached
    the club (Arsenal, Liverpool, ...) would never re-resolve for the life of
    the process, and an off-season club with no fixtures to borrow a venue
    from would stay off the map.  The transient miss must be left uncached.
    """
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert "searchteams.php" in request.url.path
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, text="<html>rate limited</html>")
        return httpx.Response(
            200,
            json={
                "teams": [
                    {
                        "strTeam": "Arsenal",
                        "strSport": "Soccer",
                        "strStadium": "Emirates Stadium",
                        "strLocation": "Holloway, London",
                    }
                ]
            },
        )

    install_tsdb_handler(monkeypatch, handler)

    # First call hits the transient 429 -> None, and MUST NOT be cached.
    assert await stadiums.lookup_stadium("Arsenal", sport="soccer") is None
    assert "arsenal|soccer" not in stadiums._cache

    # Same name, same process: the retry actually re-fetches and resolves.
    second = await stadiums.lookup_stadium("Arsenal", sport="soccer")
    assert second is not None
    assert second.venue == "Emirates Stadium, Holloway, London"
    assert calls["n"] == 2


async def test_lookup_settled_tells_an_answer_from_a_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``None`` means "no such team" or "could not ask", and a caller about
    to record a miss has to know which.

    Settled is an answer on file — a hit or a definitive miss.  A lookup
    that was rate limited settles nothing, and asking whether it did never
    makes a request of its own.
    """
    answers = [
        httpx.Response(429, text="<html>rate limited</html>"),
        httpx.Response(
            200,
            json={
                "teams": [
                    {
                        "strTeam": "Cinder Foxes",
                        "strSport": "Soccer",
                        "strStadium": "Emberfield",
                        "strLocation": "Port Ember",
                    }
                ]
            },
        ),
        httpx.Response(200, json={"teams": None}),
    ]
    requests = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return answers.pop(0)

    install_tsdb_handler(monkeypatch, handler)

    # Never asked about: nothing is known.
    assert stadiums.lookup_settled("Cinder Foxes", sport="soccer") is False

    # Refused: still nothing is known.
    assert await stadiums.lookup_stadium("Cinder Foxes", sport="soccer") is None
    assert stadiums.lookup_settled("Cinder Foxes", sport="soccer") is False

    # A hit settles it — under the same key the lookup files it, so padding
    # and casing in the name make no difference, and another sport is another
    # question.
    assert await stadiums.lookup_stadium("Cinder Foxes", sport="soccer") is not None
    assert stadiums.lookup_settled("  cinder FOXES ", sport="Soccer") is True
    assert stadiums.lookup_settled("Cinder Foxes", sport="hockey") is False

    # So does a definitive miss.
    assert await stadiums.lookup_stadium("Nowhere Wanderers", sport="soccer") is None
    assert stadiums.lookup_settled("Nowhere Wanderers", sport="soccer") is True

    # A blank name is never looked up, and its None will never change.
    assert stadiums.lookup_settled("   ") is True
    assert requests == 3  # the three lookups above; lookup_settled made none


async def test_lookup_stadium_caches_definitive_miss(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A definitive miss (search succeeded, nothing matched) IS cached.

    The counterpart to the transient case: when the call succeeds but the
    team genuinely has no record, the ``None`` is cached so a known-missing
    team is not re-fetched on every refresh pass.
    """
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        # HTTP 200 with no matching team — TheSportsDB's "no such team".
        return httpx.Response(200, json={"teams": None})

    install_tsdb_handler(monkeypatch, handler)

    assert await stadiums.lookup_stadium("Nowhere FC", sport="soccer") is None
    assert await stadiums.lookup_stadium("Nowhere FC", sport="soccer") is None
    # The miss was cached, so only ONE HTTP request was made.
    assert calls["n"] == 1
    assert stadiums._cache["nowhere fc|soccer"] is None


async def test_lookup_team_info_does_not_cache_transient_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same no-poison guarantee holds for the club "About" lookup."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, text="<html>rate limited</html>")
        return httpx.Response(
            200,
            json={
                "teams": [
                    {
                        "strTeam": "Chelsea",
                        "strSport": "Soccer",
                        "strDescriptionEN": "Chelsea Football Club are a club...",
                        "intFormedYear": "1905",
                    }
                ]
            },
        )

    install_tsdb_handler(monkeypatch, handler)

    assert await stadiums.lookup_team_info("Chelsea", sport="soccer") is None
    assert "chelsea|soccer" not in stadiums._info_cache

    info = await stadiums.lookup_team_info("Chelsea", sport="soccer")
    assert info is not None and info.founded == 1905


# ---------------------------------------------------------------------------
# A coarse location must never be passed off as a venue
# ---------------------------------------------------------------------------


async def test_lookup_stadium_never_passes_a_region_off_as_a_venue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hit with no stadium name yields NO venue — not its bare location.

    ``strLocation`` is free text and is regularly a county/region rather
    than an address.  Composing it into the venue name used to make the
    pipeline geocode it, and a region geocodes to its CENTROID — a point
    tens of km from the real ground, cached and plotted as confidently as
    a genuine venue fix.  The area is kept as ``location`` (a true fact);
    it just never becomes a venue.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        assert "searchteams.php" in request.url.path
        return httpx.Response(
            200,
            json={
                "teams": [
                    {
                        "strTeam": "Cinder Foxes",
                        "strSport": "Soccer",
                        # No strStadium: upstream knows only the county.
                        "strLocation": "Elmshire, Wessex",
                        "intStadiumCapacity": "11000",
                    }
                ]
            },
        )

    install_tsdb_handler(monkeypatch, handler)

    location = await stadiums.lookup_stadium("Cinder Foxes", sport="soccer")
    assert location is not None
    assert location.venue is None
    assert location.location == "Elmshire, Wessex"
    # Nothing to geocode, so nothing gets pinned from it.
    assert location.lat is None and location.lon is None
    # The facts that DID resolve survive.
    assert location.capacity == 11000


async def test_lookup_stadium_takes_the_venue_records_name_when_the_hit_has_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stadium-less hit still resolves when the venue record names one.

    The "resolve the stadium name harder" leg: dropping the bare-location
    fallback must not cost a club whose venue record knows the ground even
    though the search hit doesn't.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if "searchteams.php" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "teams": [
                        {
                            "strTeam": "Cinder Foxes",
                            "strSport": "Soccer",
                            "strLocation": "Elmshire, Wessex",
                            "idVenue": "4242",
                        }
                    ]
                },
            )
        assert "lookupvenue.php" in request.url.path
        return httpx.Response(200, json={"venues": [{"strVenue": "Cinder Arena"}]})

    install_tsdb_handler(monkeypatch, handler)

    location = await stadiums.lookup_stadium("Cinder Foxes", sport="soccer")
    assert location is not None
    assert location.venue == "Cinder Arena, Elmshire, Wessex"


def test_compose_venue_joins_stadium_and_location() -> None:
    assert stadiums._compose_venue("Cinder Arena", "Elmshire, Wessex") == (
        "Cinder Arena, Elmshire, Wessex"
    )


def test_compose_venue_uses_the_stadium_alone_when_the_location_adds_nothing() -> None:
    assert stadiums._compose_venue("Cinder Arena", None) == "Cinder Arena"
    assert stadiums._compose_venue("Cinder Arena", "cinder arena") == "Cinder Arena"


def test_compose_venue_refuses_a_location_with_no_stadium() -> None:
    assert stadiums._compose_venue(None, "Elmshire, Wessex") is None
    assert stadiums._compose_venue("", "Elmshire, Wessex") is None
    assert stadiums._compose_venue(None, None) is None


def test_is_area_only_venue_spots_a_venue_that_is_just_its_location() -> None:
    """The fingerprint of a row cached from a coarse area, for the repair pass."""
    assert stadiums.is_area_only_venue("Elmshire, Wessex", "Elmshire, Wessex") is True
    # Whitespace/case drift still matches — it is the same string.
    assert stadiums.is_area_only_venue(" elmshire, Wessex ", "Elmshire, Wessex") is True
    # A real venue name carries more than the area, so it never matches.
    assert (
        stadiums.is_area_only_venue("Cinder Arena, Elmshire, Wessex", "Elmshire, Wessex") is False
    )
    assert stadiums.is_area_only_venue("Cinder Arena", None) is False
    assert stadiums.is_area_only_venue(None, "Elmshire, Wessex") is False


# The free key "123" caps searchteams.php at ONE result, so an ambiguous name
# can come back as only another sport's club.  That must be a miss, not a pin.
_GIANTS_BASEBALL = {
    "strTeam": "Cinder Giants",
    "strSport": "Baseball",
    "strStadium": "Ember Park",
    "strLocation": "Elmshire, Wessex",
    "idVenue": "77",
    "strDescriptionEN": "A baseball club.",
    "intFormedYear": "1883",
}


def _search_only(teams: list[dict] | None, paths: list[str]):
    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if "searchteams.php" in request.url.path:
            return httpx.Response(200, json={"teams": teams})
        return httpx.Response(200, json={"venues": None})

    return handler


async def test_lookup_stadium_rejects_a_lone_result_of_another_sport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths: list[str] = []
    install_tsdb_handler(monkeypatch, _search_only([_GIANTS_BASEBALL], paths))

    assert await stadiums.lookup_stadium("Cinder Giants", sport="football") is None
    # A definitive miss: settled and cached, so the next pass doesn't re-ask.
    assert stadiums.lookup_settled("Cinder Giants", sport="football") is True
    assert await stadiums.lookup_stadium("Cinder Giants", sport="football") is None
    # One search and no venue lookup for the wrong club's stadium.
    assert len(paths) == 1 and "searchteams.php" in paths[0]


async def test_lookup_team_info_rejects_a_lone_result_of_another_sport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths: list[str] = []
    install_tsdb_handler(monkeypatch, _search_only([_GIANTS_BASEBALL], paths))

    assert await stadiums.lookup_team_info("Cinder Giants", sport="football") is None
    assert len(paths) == 1


async def test_lookup_stadium_still_takes_the_matching_sport_from_several(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    football = {
        **_GIANTS_BASEBALL,
        "strSport": "american football",  # case drift is still the same sport
        "strStadium": "Cinder Field",
        "idVenue": "0",
    }
    install_tsdb_handler(monkeypatch, _search_only([_GIANTS_BASEBALL, football], []))

    location = await stadiums.lookup_stadium("Cinder Giants", sport="football")
    assert location is not None
    assert location.venue == "Cinder Field, Elmshire, Wessex"


@pytest.mark.parametrize(
    ("team", "sport"),
    [
        # A hit that names no sport isn't a mismatch.
        ({**_GIANTS_BASEBALL, "strSport": None}, "football"),
        # No sport, or one TheSportsDB has no label for, filters nothing.
        (_GIANTS_BASEBALL, None),
        (_GIANTS_BASEBALL, "racing"),
    ],
)
async def test_lookup_stadium_only_rejects_a_known_sport_mismatch(
    monkeypatch: pytest.MonkeyPatch, team: dict, sport: str | None
) -> None:
    install_tsdb_handler(monkeypatch, _search_only([team], []))

    location = await stadiums.lookup_stadium("Cinder Giants", sport=sport)
    assert location is not None
    assert location.venue == "Ember Park, Elmshire, Wessex"
