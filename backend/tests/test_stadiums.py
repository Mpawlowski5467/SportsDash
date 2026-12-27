"""Unit tests for the TheSportsDB ``lookup_team_info`` enrichment."""

from __future__ import annotations

import httpx
import pytest

from app.models import domain
from app.providers import espn_catalog
from app.services import club_countries, stadiums
from tests.tsdb_mock import install_tsdb_handler


@pytest.fixture(autouse=True)
def _clear_caches() -> None:
    stadiums._cache.clear()
    stadiums._info_cache.clear()
    stadiums._exact.clear()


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


async def test_a_hit_whose_grounds_record_was_refused_is_not_settled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The live fault: the search was answered and the ground's record, which
    has its position, was not.  Kept like that for the life of the process,
    the club was searched for on the map by name instead."""
    refused = True

    def handler(request: httpx.Request) -> httpx.Response:
        if "searchteams.php" in request.url.path:
            team = {"strTeam": "Cinder Foxes", "strStadium": "Cinder Arena", "idVenue": "4242"}
            return httpx.Response(200, json={"teams": [team]})
        if refused:
            return httpx.Response(429, text="<html>rate limited</html>")
        return httpx.Response(200, json={"venues": [{"strMap": "39.121667, -94.823056"}]})

    install_tsdb_handler(monkeypatch, handler)

    location = await stadiums.lookup_stadium("Cinder Foxes")
    assert location is not None and (location.venue, location.lat) == ("Cinder Arena", None)
    assert stadiums.matched_by_name("Cinder Foxes") is True
    assert stadiums.lookup_settled("Cinder Foxes") is False

    refused = False
    location = await stadiums.lookup_stadium("Cinder Foxes")
    assert location is not None and (location.lat, location.lon) == (39.12167, -94.82306)
    assert stadiums.lookup_settled("Cinder Foxes") is True


async def test_a_hit_without_a_grounds_record_is_settled(monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty body is TheSportsDB's way of saying there is none."""

    def handler(request: httpx.Request) -> httpx.Response:
        if "searchteams.php" in request.url.path:
            team = {"strTeam": "Cinder Foxes", "strStadium": "Cinder Arena", "idVenue": "4242"}
            return httpx.Response(200, json={"teams": [team]})
        return httpx.Response(200, content=b"")

    install_tsdb_handler(monkeypatch, handler)

    assert await stadiums.lookup_stadium("Cinder Foxes") is not None
    assert stadiums.lookup_settled("Cinder Foxes") is True


def test_found_by_name_tells_the_map_search_from_a_record() -> None:
    assert stadiums.found_by_name(48.2470138, 14.3264913) is True
    assert stadiums.found_by_name(56.4, -3.7788331) is True
    record = stadiums._parse_map("56.005278, -3.752778")
    assert record is not None and stadiums.found_by_name(*record) is False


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


# --- a namesake from another country --------------------------------------

_DEPORTIVO_ABROAD = {
    "strTeam": "Deportivo Ember",
    "strTeamAlternate": "Deportivo, CD Ember",
    "strSport": "Soccer",
    "strCountry": "Colombia",
    "strStadium": "Estadio Ember",
    "strLocation": "Port Ember, Colombia",
    "strDescriptionEN": "A Colombian club.",
    "idVenue": "88",
}


async def test_lookup_rejects_a_namesake_from_outside_the_leagues_country(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The live fault: "Deportivo" of LaLiga was pinned at Deportivo Cali."""
    paths: list[str] = []
    install_tsdb_handler(monkeypatch, _search_only([_DEPORTIVO_ABROAD], paths))
    known = {"sport": "soccer", "country": "esp"}

    assert await stadiums.lookup_stadium("Deportivo", **known) is None
    assert stadiums.lookup_settled("Deportivo", **known) is True
    assert await stadiums.lookup_team_info("Deportivo", **known) is None
    # Two searches (the caches are separate), and no venue lookup.
    assert len(paths) == 2 and all("searchteams.php" in path for path in paths)
    # The miss belongs to that league: asked without a country, it is found.
    assert await stadiums.lookup_stadium("Deportivo", sport="soccer") is not None


@pytest.mark.parametrize(
    ("league_country", "club_country"),
    [
        ("eng", "Wales"),  # a league is not a border
        ("fra", "Monaco"),
        ("usa", "Canada"),
        ("ned", "The Netherlands"),
        ("tur", "Türkiye"),
        ("tur", "Turkey"),
        ("esp", None),  # a hit that names no country isn't a mismatch
        ("esp", ""),
    ],
)
async def test_lookup_accepts_every_country_a_leagues_clubs_come_from(
    monkeypatch: pytest.MonkeyPatch, league_country: str, club_country: str | None
) -> None:
    team = {**_DEPORTIVO_ABROAD, "strCountry": club_country}
    install_tsdb_handler(monkeypatch, _search_only([team], []))

    hit = await stadiums.lookup_stadium("Deportivo", sport="soccer", country=league_country)
    assert hit is not None and hit.venue == "Estadio Ember, Port Ember, Colombia"


async def test_lookup_takes_the_right_country_from_several(monkeypatch: pytest.MonkeyPatch) -> None:
    at_home = {**_DEPORTIVO_ABROAD, "strCountry": "Spain", "strStadium": "Riverside"}
    install_tsdb_handler(monkeypatch, _search_only([_DEPORTIVO_ABROAD, at_home], []))

    hit = await stadiums.lookup_stadium("Deportivo", sport="soccer", country="esp")
    assert hit is not None and hit.venue == "Riverside, Port Ember, Colombia"


def test_every_catalog_country_says_where_its_clubs_come_from() -> None:
    """A country added to the wizard without an entry would go unchecked."""
    for country in espn_catalog.COUNTRIES:
        known = club_countries.club_countries(country.code)
        assert known is not None and known.names and known.iso_codes, country.code
    assert club_countries.club_countries(None) is None
    assert club_countries.club_countries("uefa") is None


async def test_lookup_asks_under_the_name_tsdb_has(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ESPN says Türkiye, and the search has nothing under that."""
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["t"])
        team = {"strTeam": "Turkey", "strSport": "Soccer", "strStadium": "Ember Park"}
        return httpx.Response(200, json={"teams": [team] if asked[-1] == "Turkey" else None})

    install_tsdb_handler(monkeypatch, handler)

    hit = await stadiums.lookup_stadium("Türkiye", sport="soccer")
    assert hit is not None and hit.venue == "Ember Park"
    assert stadiums.lookup_settled("Türkiye", sport="soccer")
    assert await stadiums.lookup_stadium("Cinder Foxes", sport="soccer") is None
    # Some clubs need it too.
    await stadiums.lookup_stadium("Sønderjyske Fodbold", sport="soccer")
    await stadiums.lookup_stadium("Athletico-PR", sport="soccer")
    assert asked == ["Turkey", "Cinder Foxes", "Sonderjyske", "Athletico Paranaense"]


async def test_matched_by_name_tells_a_club_from_its_namesakes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    team = {**_DEPORTIVO_ABROAD, "strTeam": "Zürich", "strTeamAlternate": "FC Zürich, FCZ"}
    install_tsdb_handler(monkeypatch, _search_only([team], []))

    for name, exact in (("Zurich", True), ("fc zurich", True), ("FC Zürich 2", False)):
        assert stadiums.matched_by_name(name, sport="soccer") is False  # not looked up yet
        await stadiums.lookup_stadium(name, sport="soccer")
        assert stadiums.matched_by_name(name, sport="soccer") is exact, name


@pytest.mark.parametrize(
    ("hit", "venue", "location", "capacity", "stands"),
    [
        # Today's answer names the same ground, or the same place.
        (domain.TeamLocation(venue="Ember Park, Elmshire"), "Ember Park", None, None, True),
        (
            domain.TeamLocation(venue="New Ground", location="Elmshire"),
            "Ember Park",
            "Elmshire",
            9000,
            True,
        ),
        # Another place, or no such club any more.
        (
            domain.TeamLocation(venue="New Ground", location="Wessex"),
            "Ember Park",
            "Elmshire",
            9000,
            False,
        ),
        (None, "Ember Park", "Elmshire", 9000, False),
        # Never from a record: a venue name the team's own fixtures gave.
        (None, "Ember Park", None, None, True),
    ],
)
def test_saved_ground_stands(
    hit: domain.TeamLocation | None,
    venue: str,
    location: str | None,
    capacity: int | None,
    stands: bool,
) -> None:
    assert (
        stadiums.saved_ground_stands(hit, venue=venue, location=location, capacity=capacity)
        is stands
    )
