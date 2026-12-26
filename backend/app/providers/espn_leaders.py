"""League-wide player stat leaders from ESPN's per-athlete stats API.

The standard scoreboard/standings feeds carry no league leaders, but
``site.web.api.espn.com/.../statistics/byathlete`` ranks every qualified
athlete by a sortable stat.  We pull one headline stat per sport (NBA
points, MLB home runs, NHL points).  Soccer has no athletes there; its season
scorers come from another feed (:func:`fetch_season_scorers`).

The response shape: a top-level ``categories[]`` defines each category's
ordered ``labels`` (e.g. offensive → PTS, FGM, …); each athlete's
``categories[].totals`` is a positional array aligned to those labels.
So we find the headline label's index once, then read each athlete's
value at that index.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

import httpx

from app import useragent
from app.models.domain import Sport

logger = logging.getLogger(__name__)

_WEB_BASE = "https://site.web.api.espn.com/apis/common/v3/sports"
_SITE_BASE = "https://site.api.espn.com/apis/site/v2/sports"

# sport -> (sort key, category name, display label, unit shown on the board)
_SPECS: dict[Sport, tuple[str, str, str, str]] = {
    Sport.BASKETBALL: ("offensive.avgPoints:desc", "offensive", "PTS", "PPG"),
    Sport.BASEBALL: ("batting.homeRuns:desc", "batting", "HR", "HR"),
    Sport.HOCKEY: ("offensive.points:desc", "offensive", "PTS", "PTS"),
}


@dataclass(frozen=True)
class LeaderEntry:
    athlete_id: str
    player: str
    team: str  # ESPN short team name (e.g. "CHI")
    position: str | None
    value: float
    stat_label: str  # unit shown (e.g. "PPG", "HR")
    photo_url: str | None = None


@dataclass(frozen=True)
class SeasonScorer:
    player: str
    team: str  # ESPN full team name, as the standings spell it
    goals: int
    team_logo_url: str | None = None


@dataclass(frozen=True)
class SeasonScorers:
    season: str | None  # ESPN's CURRENT season, whichever one was asked for
    rows: list[SeasonScorer]


class EspnLeadersError(Exception):
    """Raised when the athlete-stats feed cannot be fetched/decoded.

    Kept apart from an empty board: "ESPN did not answer" is not "the feed
    has no leaders", and the route treats the two differently.
    """


def supports(sport: Sport) -> bool:
    return sport in _SPECS


def _label_index(categories_def, category: str, label: str) -> int | None:
    if not isinstance(categories_def, list):
        return None
    for cat in categories_def:
        if isinstance(cat, dict) and cat.get("name") == category:
            labels = cat.get("labels")
            if isinstance(labels, list) and label in labels:
                return labels.index(label)
    return None


def _value_at(athlete_block, category: str, index: int) -> float | None:
    categories = athlete_block.get("categories")
    if not isinstance(categories, list) or index < 0:
        return None
    for cat in categories:
        if isinstance(cat, dict) and cat.get("name") == category:
            totals = cat.get("totals")
            if isinstance(totals, list) and index < len(totals):
                try:
                    value = float(str(totals[index]).replace(",", ""))
                    return value if math.isfinite(value) else None
                except (ValueError, TypeError):
                    return None
            return None
    return None


async def _get_json(url: str, params: dict[str, str], provider_key: str) -> object:
    """The decoded reply; :class:`EspnLeadersError` when there is none."""
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(15.0),
            headers=useragent.headers(),
            follow_redirects=True,
        ) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("espn_leaders: fetch failed for %s", provider_key, exc_info=True)
        raise EspnLeadersError(f"Failed to fetch ESPN leaders for {provider_key!r}: {exc}") from exc


async def fetch_season_scorers(
    provider_key: str, season: int | None = None, limit: int = 30
) -> SeasonScorers:
    """A soccer competition's top ``limit`` scorers over a whole season.

    ESPN's current season, or the one keyed ``season``: the year it starts
    in.  No rows means nobody has scored in it yet, or ESPN keeps no list for
    the competition; a failed fetch raises :class:`EspnLeadersError`.
    """
    params = {"region": "us", "lang": "en"}
    if season is not None:
        params["season"] = str(season)
    data = await _get_json(f"{_SITE_BASE}/{provider_key}/statistics", params, provider_key)
    if not isinstance(data, dict):
        return SeasonScorers(None, [])
    current = data.get("season")
    label = current.get("displayName") if isinstance(current, dict) else None

    stats = data.get("stats")
    entries: object = None
    for stat in stats if isinstance(stats, list) else ():
        if isinstance(stat, dict) and stat.get("name") == "goalsLeaders":
            entries = stat.get("leaders")
            break
    rows = [
        row
        for entry in (entries if isinstance(entries, list) else ())
        if (row := _parse_scorer(entry)) is not None
    ]
    return SeasonScorers(label if isinstance(label, str) and label else None, rows[:limit])


def _parse_scorer(entry: object) -> SeasonScorer | None:
    """One ``goalsLeaders`` entry; None without a name, or without a goal."""
    athlete = entry.get("athlete") if isinstance(entry, dict) else None
    if not isinstance(entry, dict) or not isinstance(athlete, dict):
        return None
    name = athlete.get("displayName")
    value = entry.get("value")
    if not (isinstance(name, str) and name) or isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 1:
        return None
    team = athlete.get("team")
    team = team if isinstance(team, dict) else {}
    team_name = team.get("displayName")
    logos = team.get("logos")
    logo = (
        logos[0].get("href")
        if isinstance(logos, list) and logos and isinstance(logos[0], dict)
        else None
    )
    return SeasonScorer(
        player=name,
        team=team_name if isinstance(team_name, str) else "",
        goals=int(value),
        team_logo_url=logo if isinstance(logo, str) and logo.startswith("https://") else None,
    )


async def fetch_league_leaders(
    provider_key: str, sport: Sport, limit: int = 30
) -> list[LeaderEntry]:
    """Top ``limit`` athletes by the sport's headline stat; ``[]`` on miss.

    ``provider_key`` is the ESPN ``sport/league`` fragment (e.g.
    ``"basketball/nba"``).  ``[]`` means ESPN answered with nothing usable;
    a network/parse failure logs and raises :class:`EspnLeadersError`, so
    the leaders route can tell an outage from an empty feed.
    """
    spec = _SPECS.get(sport)
    if spec is None:
        return []
    sort_key, category, label, unit = spec
    url = f"{_WEB_BASE}/{provider_key}/statistics/byathlete"
    params = {"limit": str(limit), "sort": sort_key, "region": "us", "lang": "en"}
    data = await _get_json(url, params, provider_key)
    if not isinstance(data, dict):
        return []

    index = _label_index(data.get("categories"), category, label)
    if index is None:
        return []

    out: list[LeaderEntry] = []
    athletes = data.get("athletes")
    if not isinstance(athletes, list):
        return []
    for block in athletes:
        if not isinstance(block, dict):
            continue
        athlete = block.get("athlete")
        if not isinstance(athlete, dict):
            continue
        athlete_id = str(athlete.get("id") or "").strip()
        name = athlete.get("displayName")
        if not athlete_id or not (isinstance(name, str) and name):
            continue
        value = _value_at(block, category, index)
        if value is None:
            continue
        position = athlete.get("position")
        pos_abbr = position.get("abbreviation") if isinstance(position, dict) else None
        team = athlete.get("teamShortName")
        headshot = athlete.get("headshot")
        photo = headshot.get("href") if isinstance(headshot, dict) else headshot
        out.append(
            LeaderEntry(
                athlete_id=athlete_id,
                player=name,
                team=team if isinstance(team, str) else "",
                position=pos_abbr if isinstance(pos_abbr, str) else None,
                value=value,
                stat_label=unit,
                photo_url=photo
                if isinstance(photo, str) and photo.startswith("https://")
                else None,
            )
        )
    return out
