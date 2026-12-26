"""Unit tests for the venue-coords helpers (normalize + in-memory index).

The Redis-backed cache helpers (``get_cached`` / ``set_coords``) no-op
without a configured Redis, so they're exercised at the API/integration
level; here we cover the pure pieces.
"""

from __future__ import annotations

from types import SimpleNamespace

from app.services import venue_coords


def test_normalize_collapses_punctuation_and_case() -> None:
    assert venue_coords.normalize("St. James' Park") == "st james park"
    assert venue_coords.normalize("  Parc des Princes  ") == "parc des princes"
    assert venue_coords.normalize("MetLife Stadium") == "metlife stadium"
    assert venue_coords.normalize(None) == ""
    assert venue_coords.normalize("") == ""


def test_normalize_reads_a_name_in_its_own_language_or_in_english() -> None:
    """The stored ground on the left, the fixture's on the right."""
    for stored, fixture in (
        ("Brøndby Stadion", "Brondby Stadium"),
        ("Recep Tayyip Erdoğan Stadyumu", "Recep Tayyip Erdogan Stadium"),
        ("Esenyurt Necmi Kadıoğlu Stadyumu", "Esenyurt Necmi Kadioglu Stadium"),
        ("Estádio do Dragão", "Stadium do Dragao"),
    ):
        assert venue_coords.normalize(stored) == venue_coords.normalize(fixture), stored
    # A whole word only.
    assert venue_coords.normalize("Stadel Park") == "stadel park"


def test_build_index_from_teams_and_stadiums() -> None:
    teams = [
        SimpleNamespace(home_venue="Anfield", venue_lat=53.4308, venue_lon=-2.9608),
        # No coords → skipped.
        SimpleNamespace(home_venue="Ghost Park", venue_lat=None, venue_lon=None),
    ]
    stadiums = [
        SimpleNamespace(venue="Estádio do Maracanã", lat=-22.9121, lon=-43.2302),
        SimpleNamespace(venue=None, lat=1.0, lon=2.0),  # no name → skipped
    ]
    index = venue_coords.build_index(teams, stadiums)
    assert index["anfield"] == (53.4308, -2.9608)
    assert index["stadium do maracana"] == (-22.9121, -43.2302)
    assert "ghost park" not in index
    assert len(index) == 2


def test_build_index_team_wins_tie() -> None:
    """A team's own coordinates win over a stadium-cache entry for the same venue."""
    teams = [SimpleNamespace(home_venue="Shared Ground", venue_lat=1.0, venue_lon=2.0)]
    stadiums = [SimpleNamespace(venue="Shared Ground", lat=9.0, lon=9.0)]
    index = venue_coords.build_index(teams, stadiums)
    assert index["shared ground"] == (1.0, 2.0)


def _stadium(venue: str, lat: float, lon: float) -> SimpleNamespace:
    return SimpleNamespace(venue=venue, lat=lat, lon=lon)


def test_build_index_finds_a_ground_stored_with_its_place() -> None:
    """A fixture says "Villa Park"; the stored venue says where that is too.

    In the Mac app, which has no Redis to fall back to, this hid most soccer
    games from the map.
    """
    index = venue_coords.build_index(
        [SimpleNamespace(home_venue="Anfield, Liverpool", venue_lat=53.43, venue_lon=-2.96)],
        [_stadium("Villa Park, Aston, Birmingham", 52.5092, -1.8848)],
    )
    assert index[venue_coords.normalize("Villa Park")] == (52.5092, -1.8848)
    assert index[venue_coords.normalize("Anfield")] == (53.43, -2.96)


def test_build_index_leaves_out_a_ground_name_two_towns_share() -> None:
    leipzig = _stadium("Red Bull Arena, Leipzig", 51.3457, 12.3482)
    harrison = _stadium("Red Bull Arena, Harrison, New Jersey", 40.7369, -74.1503)

    index = venue_coords.build_index([], [leipzig, harrison])
    assert "red bull arena" not in index
    assert index["red bull arena leipzig"] == (51.3457, 12.3482)

    # The whole name is not a guess: a row that is just that wins.
    index = venue_coords.build_index(
        [], [leipzig, _stadium("Red Bull Arena", 47.8, 13.0), harrison]
    )
    assert index["red bull arena"] == (47.8, 13.0)


def test_build_index_keeps_a_ground_two_clubs_share() -> None:
    index = venue_coords.build_index(
        [],
        [
            _stadium("Jan Breydel Stadium, Bruges", 51.1933, 3.1806),
            _stadium("Jan Breydel Stadium, Sint-Andries", 51.1941, 3.1799),
        ],
    )
    assert index["jan breydel stadium"] == (51.1941, 3.1799)


def test_same_ground_reads_past_the_place_and_a_sponsor() -> None:
    same = venue_coords.same_ground
    assert same("Villa Park", "Villa Park, Aston, Birmingham")
    assert same("The Scot Foam Stadium at Dens Park", "Dens Park, Dundee")
    assert same("Estádio do Dragão", "Estadio do Dragao, Porto")
    # A word in the middle.  Geocoded, these two came out 6.5 km apart.
    assert same("Stadium Municipal de Toulouse", "Stadium de Toulouse, Toulouse")
    assert not same("Euroborg", "MartiniPlaza, Groningen, Netherlands")
    assert not same("Denspark", "Dens Park")  # whole words only
    # The place is not the ground.
    assert not same("Bruges", "Jan Breydel Stadium, Bruges")
    assert not same(None, "Dens Park")
    assert not same("", "")


def test_contradicted_when_the_fixtures_name_another_ground() -> None:
    contradicted = venue_coords.contradicted
    assert contradicted("MartiniPlaza, Groningen", ["Euroborg"])
    assert not contradicted("Villa Park, Aston, Birmingham", ["Villa Park"])
    # Between two grounds: either one is right.
    tied = ["Esenyurt Stadium", "Recep Tayyip Erdogan Stadium"]
    assert not contradicted("Recep Tayyip Erdoğan Stadyumu, Istanbul", tied)
    # Only the town, saved as if it were the ground.
    assert contradicted("Sandefjord", ["Sandefjord Arena"])
    assert contradicted("Fredrikstad, Norway", ["Fredrikstad Stadion"])
    # Nothing to compare with.
    assert not contradicted("MartiniPlaza, Groningen", [])


def test_km_between() -> None:
    london, paris = (51.5074, -0.1278), (48.8566, 2.3522)
    assert venue_coords.km_between(london, london) == 0
    assert 340 < venue_coords.km_between(london, paris) < 347
