"""Which countries a league's clubs can come from.

A club is looked up by name, and names repeat across borders: "Deportivo" is
a club in Colombia as well as one in Spain, and TheSportsDB's free search
returns only one of them.  A league's own country tells them apart, both for
the search result and for geocoding a ground's bare name.

Keyed by ESPN's league-code prefix, which is what
``espn_catalog.league_country_code`` returns.  A league without one (a
confederation's cup, a US league) has no entry and is not checked.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ClubCountries:
    names: tuple[str, ...]  # as TheSportsDB writes ``strCountry``
    iso_codes: tuple[str, ...]  # ISO 3166-1 alpha-2, for the geocoder


# A league is not a border: Welsh clubs play in England's, Canadian ones in
# the USA's, Monaco in France's.
_BY_LEAGUE_COUNTRY: dict[str, ClubCountries] = {
    "eng": ClubCountries(("England", "Wales"), ("gb",)),
    "sco": ClubCountries(("Scotland", "England"), ("gb",)),
    "esp": ClubCountries(("Spain", "Andorra"), ("es", "ad")),
    "ger": ClubCountries(("Germany",), ("de",)),
    "ita": ClubCountries(("Italy", "San Marino"), ("it", "sm")),
    "fra": ClubCountries(("France", "Monaco"), ("fr", "mc")),
    "ned": ClubCountries(("The Netherlands", "Netherlands"), ("nl",)),
    "por": ClubCountries(("Portugal",), ("pt",)),
    "bel": ClubCountries(("Belgium",), ("be",)),
    "tur": ClubCountries(("Turkey", "Türkiye"), ("tr",)),
    "gre": ClubCountries(("Greece",), ("gr",)),
    "aut": ClubCountries(("Austria",), ("at",)),
    "sui": ClubCountries(("Switzerland", "Liechtenstein"), ("ch", "li")),
    "den": ClubCountries(("Denmark",), ("dk",)),
    "nor": ClubCountries(("Norway",), ("no",)),
    "swe": ClubCountries(("Sweden",), ("se",)),
    "rus": ClubCountries(("Russia",), ("ru",)),
    "usa": ClubCountries(("United States", "USA", "Canada"), ("us", "ca")),
    "mex": ClubCountries(("Mexico",), ("mx",)),
    "bra": ClubCountries(("Brazil",), ("br",)),
    "arg": ClubCountries(("Argentina",), ("ar",)),
}


def club_countries(league_country: str | None) -> ClubCountries | None:
    """The countries for one league-country code; ``None`` when unknown."""
    return _BY_LEAGUE_COUNTRY.get((league_country or "").casefold())
