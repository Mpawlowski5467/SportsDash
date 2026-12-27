"""Unit tests for the venue-aware geocode fallback.

``geocode_venue`` retries Nominatim with progressively-trimmed variants of a
venue string, because the service fails on an over-specified
"Stadium, Street, District, City" string yet resolves the bare stadium name.
The underlying ``geocode`` is stubbed so these tests make no network calls.
"""

from __future__ import annotations

import httpx
import pytest

from app.services import geocode


def test_venue_query_variants_trims_progressively() -> None:
    variants = geocode._venue_query_variants(
        "Tottenham Hotspur Stadium, Bill Nicholson Way, Tottenham, London"
    )
    assert variants == [
        "Tottenham Hotspur Stadium, Bill Nicholson Way, Tottenham, London",
        "Tottenham Hotspur Stadium, London",
        "Tottenham Hotspur Stadium",
    ]


def test_venue_query_variants_two_segments() -> None:
    # Two segments: the "first, last" variant equals the full string, so it
    # dedupes to [full, first].
    assert geocode._venue_query_variants("Anfield, Liverpool") == [
        "Anfield, Liverpool",
        "Anfield",
    ]


def test_venue_query_variants_single_segment() -> None:
    assert geocode._venue_query_variants("Wembley Stadium") == ["Wembley Stadium"]


def test_venue_query_variants_empty() -> None:
    assert geocode._venue_query_variants("") == []
    assert geocode._venue_query_variants("   ") == []


async def test_geocode_venue_falls_back_to_trimmed_variant(monkeypatch) -> None:
    """The full string misses; the bare stadium name resolves."""
    calls: list[str] = []

    async def fake_geocode(query: str, *, countries: tuple[str, ...] = ()):
        calls.append(query)
        return (51.6043, -0.0662) if query == "Tottenham Hotspur Stadium" else None

    monkeypatch.setattr(geocode, "geocode", fake_geocode)
    coords = await geocode.geocode_venue(
        "Tottenham Hotspur Stadium, Bill Nicholson Way, Tottenham, London"
    )
    assert coords == (51.6043, -0.0662)
    # Tried the full string first, then the trimmed ones until one resolved.
    assert calls[0].startswith("Tottenham Hotspur Stadium, Bill")
    assert calls[-1] == "Tottenham Hotspur Stadium"


async def test_geocode_venue_returns_first_hit(monkeypatch) -> None:
    """When the full string resolves we never try the trimmed variants."""
    calls: list[str] = []

    async def fake_geocode(query: str, *, countries: tuple[str, ...] = ()):
        calls.append(query)
        return (53.4308, -2.9608)

    monkeypatch.setattr(geocode, "geocode", fake_geocode)
    coords = await geocode.geocode_venue("Anfield, Liverpool")
    assert coords == (53.4308, -2.9608)
    assert calls == ["Anfield, Liverpool"]


async def test_geocode_venue_none_when_all_variants_miss(monkeypatch) -> None:
    async def fake_geocode(query: str, *, countries: tuple[str, ...] = ()):
        return None

    monkeypatch.setattr(geocode, "geocode", fake_geocode)
    assert await geocode.geocode_venue("Nowhere Stadium, Mystery City") is None


async def test_geocode_venue_can_be_limited_to_countries(monkeypatch) -> None:
    """Every variant is limited; without countries nothing is sent."""
    sent: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(dict(request.url.params))
        return httpx.Response(200, json=[])

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(geocode.http_client, "get_client", lambda *args, **kwargs: client)
    monkeypatch.setattr(geocode, "_MIN_INTERVAL", 0.0)

    await geocode.geocode_venue("Red Bull Arena, Harrison", countries=("us", "ca"))
    assert [params.get("countrycodes") for params in sent] == ["us,ca", "us,ca"]

    sent.clear()
    await geocode.geocode_venue("Red Bull Arena")
    assert len(sent) == 1 and "countrycodes" not in sent[0]


# ---------------------------------------------------------------------------
# geocode: only a sports ground is an answer
# ---------------------------------------------------------------------------


def _place(kind: str, name: str, lat: float) -> dict[str, str]:
    category, _, type_ = kind.partition("/")
    return {"class": category, "type": type_, "name": name, "lat": str(lat), "lon": "-3.5"}


def _answers(monkeypatch: pytest.MonkeyPatch, *places: dict[str, str]) -> list[dict[str, str]]:
    """Nominatim lists ``places``, best first.  Returns the requests sent."""
    sent: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(dict(request.url.params))
        return httpx.Response(200, json=list(places))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(geocode.http_client, "get_client", lambda *args, **kwargs: client)
    monkeypatch.setattr(geocode, "_MIN_INTERVAL", 0.0)
    return sent


@pytest.mark.parametrize(
    "kind",
    ["leisure/stadium", "leisure/pitch", "building/stadium", "amenity/music_venue"],
)
async def test_geocode_takes_a_ground(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """Whatever it is called there: a sponsor's name is on the map as an
    alternative one.  Fenway Park is filed as a music venue."""
    _answers(monkeypatch, _place(kind, "Sponsor Arena", 56.0))
    assert await geocode.geocode("Harbour Park") == (56.0, -3.5)


@pytest.mark.parametrize(
    "kind", ["landuse/brownfield", "highway/service", "place/town", "building/residential"]
)
async def test_geocode_takes_nothing_else(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """The live fault: the site of a demolished ground, 1.6 km from the real one."""
    _answers(monkeypatch, _place(kind, "Harbour Stadium", 56.0))
    assert await geocode.geocode("Harbour Stadium") is None


async def test_geocode_looks_below_the_best_result_for_the_same_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent = _answers(
        monkeypatch,
        _place("highway/residential", "Harbour Stadium", 56.0),
        _place("leisure/stadium", "The Harbour Stadium", 57.0),
    )
    assert await geocode.geocode("Harbour Stadium, Port Ember") == (57.0, -3.5)
    assert int(sent[0]["limit"]) > 1


async def test_geocode_does_not_take_another_ground_further_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The live fault: "Falkirk Stadium" also lists the next town's stadium, 4.5 km off, for
    the "Falkirk" in its address."""
    _answers(
        monkeypatch,
        _place("landuse/brownfield", "Former Dock Ground", 56.0),
        _place("leisure/stadium", "Quayside Stadium", 57.0),
        _place("leisure/pitch", "", 58.0),
        _place("leisure/stadium", "Harbour", 59.0),
    )
    assert await geocode.geocode("Harbour Stadium") is None


async def test_geocode_takes_a_plain_building_only_as_the_very_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The map gives UFC Apex no kind.  Further down, or under another name,
    a plain building is an office block as likely as not."""
    building = _place("building/yes", "Harbour Center", 56.0)
    _answers(monkeypatch, building)
    assert await geocode.geocode("Harbour Center") == (56.0, -3.5)
    assert await geocode.geocode("Quayside Center") is None

    _answers(monkeypatch, _place("highway/service", "Harbour Center", 57.0), building)
    assert await geocode.geocode("Harbour Center") is None


async def test_geocode_does_not_read_a_name_in_another_alphabet_as_any_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ground = _place("leisure/stadium", "Quayside Stadium", 57.0)
    _answers(monkeypatch, _place("highway/service", "", 56.0), ground)
    assert await geocode.geocode("Στάδιο") is None

    _answers(monkeypatch, ground)
    assert await geocode.geocode("Στάδιο") == (57.0, -3.5)


async def test_geocode_ignores_a_malformed_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    _answers(monkeypatch, {"class": "leisure", "type": "stadium", "name": "Harbour Stadium"})
    assert await geocode.geocode("Harbour Stadium") is None


async def test_geocode_venue_asks_for_the_name_the_map_has(monkeypatch) -> None:
    """The map finds neither ground under the name TheSportsDB or ESPN gives."""
    calls: list[str] = []

    async def fake_geocode(query: str, *, countries: tuple[str, ...] = ()):
        calls.append(query)
        return None

    monkeypatch.setattr(geocode, "geocode", fake_geocode)
    await geocode.geocode_venue("Östgötaporten, Norrköping, Sweden", countries=("se",))
    await geocode.geocode_venue("Dimotiko Stadio Kalamatas", countries=("gr",))
    await geocode.geocode_venue("Het Kuipje")
    assert calls == ["PlatinumCars Arena", "Δημοτικό Στάδιο Καλαμάτας", "Het Kuipje"]


def test_a_ground_named_in_another_alphabet_counts_as_the_best_result() -> None:
    ground = {
        "class": "leisure",
        "type": "pitch",
        "name": "Δημοτικό Στάδιο Καλαμάτας",
        "lat": "37.0271",
        "lon": "22.12446",
    }
    stop = {"class": "highway", "type": "bus_stop", "name": "ΓΗΠΕΔΟ", "lat": "1", "lon": "2"}
    query = "Δημοτικό Στάδιο Καλαμάτας"
    assert geocode._ground_coords([ground, stop], query) == (37.0271, 22.12446)
    assert geocode._ground_coords([stop, ground], query) is None
