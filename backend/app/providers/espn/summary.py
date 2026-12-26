"""Schedule chunking utilities + box score / game summary / plays / win probability / odds parsers.

Split out of the original single-file espn.py; see package __init__.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Iterable

import httpx

from app import timeutil
from app.models.domain import (
    Clip,
    Game,
    GameOdds,
    GamePlay,
    GameState,
    GameSummary,
    Goal,
    League,
    PeriodScore,
    Performer,
    Sport,
    TeamStat,
)

from app.providers.espn.common import (
    _build_state,
    _coerce_float,
    _coerce_int,
    _find_side,
    _hockey_label,
    _parse_espn_datetime,
    _quarter_label,
)
from app.providers.espn.individual import _athlete_name

logger = logging.getLogger(__name__)


def _merge_games(*batches: Iterable[Game]) -> list[Game]:
    """Merge game lists by game id, preserving first-seen order.

    On duplicate ids the EARLIER batch wins: callers pass the
    completed-results batch first so a game that just finished keeps its
    final state even if a stale fixtures payload still lists it as
    scheduled.
    """
    merged: dict[str, Game] = {}
    for batch in batches:
        for game in batch:
            merged.setdefault(game.id, game)
    return list(merged.values())


# A single ranged scoreboard call comfortably returns a whole tournament
# (verified: the full World Cup span — 104 matches over ~39 days — comes
# back in one ``?dates=YYYYMMDD-YYYYMMDD&limit=400`` call).  Domestic
# seasons span months, though, so ranges longer than this are split into
# month-aligned chunks to bound each payload.
_COMPETITION_CHUNK_DAYS = 45


def _add_month(day: date) -> date:
    """First day of the calendar month after ``day``'s month."""
    if day.month == 12:
        return date(day.year + 1, 1, 1)
    return date(day.year, day.month + 1, 1)


def _chunk_date_range(
    start: date, end: date, max_days: int = _COMPETITION_CHUNK_DAYS
) -> list[tuple[date, date]]:
    """Split ``[start, end]`` into inclusive sub-ranges, by month when long.

    A range spanning at most ``max_days`` is returned unchanged as a
    single chunk.  Longer ranges are cut on calendar-month boundaries so
    each ESPN ``dates=YYYYMMDD-YYYYMMDD`` call covers at most one month —
    payloads stay small and the chunks tile ``[start, end]`` exactly with
    no gaps or overlaps.  An inverted range (``end < start``) yields no
    chunks.
    """
    if end < start:
        return []
    if (end - start).days <= max_days:
        return [(start, end)]
    chunks: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        month_end = _add_month(cursor) - timedelta(days=1)
        chunk_end = month_end if month_end < end else end
        chunks.append((cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    return chunks


# ESPN's team-sport scoreboards (soccer, basketball, hockey, baseball,
# football) stopped accepting the day-range form: every
# ``dates=YYYYMMDD-YYYYMMDD`` answers 400 ``Failed to get events endpoint.``
# (verified live 2026-10-10; tennis, golf, racing and MMA still take it).
# Whole-month buckets (``dates=YYYYMM``) work everywhere, so a rejected
# range degrades to those.  A month outgrows the ranged calls' limit=400 —
# MLB alone ran to 417 events in 2026-08 — hence the higher cap.
_MONTH_BUCKET_LIMIT = "1000"


def _range_dates(start: date, end: date) -> str:
    """The day-range scoreboard ``dates`` value for ``[start, end]``."""
    return f"{start.strftime('%Y%m%d')}-{end.strftime('%Y%m%d')}"


def _range_rejected(exc: BaseException) -> bool:
    """True when ``exc`` is ESPN refusing a day-range ``dates`` param.

    Only a plain 400 qualifies.  An access denial (401/403) surfaces as
    ``ProviderAccessError`` and a sustained outage as
    ``TransientProviderError`` — neither is an ``httpx`` status error, so
    neither is ever answered by switching to another request form.
    """
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 400


def _month_buckets(start: date, end: date) -> list[str]:
    """``YYYYMM`` scoreboard buckets covering the UTC dates ``[start, end]``.

    ESPN keys its buckets by US/Eastern, which trails UTC: a game in the
    small hours of UTC ``start`` belongs to the ET day before, so the
    bucket holding ``start - 1 day`` is included too (it only adds a month
    when ``start`` is the 1st).  The buckets are a superset of the window;
    callers filter the parsed result back down to ``[start, end]``.
    """
    if end < start:
        return []
    buckets: list[str] = []
    cursor = (start - timedelta(days=1)).replace(day=1)
    while cursor <= end:
        buckets.append(cursor.strftime("%Y%m"))
        cursor = _add_month(cursor)
    return buckets


# Sports whose ESPN team schedules are split across multiple calls; each
# entry lists the query param sets to fetch and merge (first set wins on
# duplicate game ids).  Soccer: the bare endpoint returns completed
# results only, ``?fixture=true`` the upcoming fixtures only.  Hockey,
# football, baseball and basketball: the bare endpoint defaults to the
# CURRENT season phase only (playoffs-only during the playoffs — verified
# live), so regular season (seasontype 2) and postseason (3) must both be
# requested explicitly; out of season one of them is simply empty.
# Baseball's bare call is worse than playoffs-only (verified live
# 2026-10-11): it is EMPTY for a team that missed the postseason, and with
# ``?season=`` for a past year it is the regular season alone.  Basketball
# (verified live the same day, for every NBA and WNBA team): the NBA's bare
# call in October is its preseason alone, and its play-in games are a
# season type of their own (5), listed under neither 2 nor 3 — hence a
# third call.  The WNBA has no play-in; a season type a league does not
# have answers 200 with no events, so the entry can stay per sport.
# Preseason (seasontype 1, baseball's spring training) is not requested,
# so exhibition games reach neither the schedule nor a season's results.
_SCHEDULE_PARAM_SETS: dict[Sport, tuple[dict[str, str] | None, ...]] = {
    Sport.SOCCER: (None, {"fixture": "true"}),
    Sport.HOCKEY: ({"seasontype": "2"}, {"seasontype": "3"}),
    Sport.FOOTBALL: ({"seasontype": "2"}, {"seasontype": "3"}),
    Sport.BASEBALL: ({"seasontype": "2"}, {"seasontype": "3"}),
    Sport.BASKETBALL: ({"seasontype": "2"}, {"seasontype": "5"}, {"seasontype": "3"}),
}


def _parse_summary_state(data: Any, league: League, provider_game_key: str) -> GameState | None:
    if not isinstance(data, dict):
        return None
    header = data.get("header")
    if not isinstance(header, dict):
        return None
    competitions = header.get("competitions")
    if (
        not isinstance(competitions, list)
        or not competitions
        or not isinstance(competitions[0], dict)
    ):
        return None
    try:
        return _build_state(f"espn:{provider_game_key}", league, competitions[0])
    except Exception:
        logger.warning("Failed to parse ESPN summary for game %s", provider_game_key, exc_info=True)
        return None


# ---------------------------------------------------------------------------
# Box score / game summary (on-demand drill-down, never stored)
#
# The summary endpoint already used for ``get_game_state`` also carries the
# per-period line score (``header.competitions[0].competitors[].linescores``)
# and a top-level ``leaders[]`` block (per team, per stat category).  This
# parses both, best-effort: a missing/empty boxscore yields empty
# ``periods``; missing leaders yield empty ``performers``.  Nothing here
# raises — the provider returns ``None`` on any failure (see
# ``get_game_summary``).
# ---------------------------------------------------------------------------


# A soccer shootout is always the fifth entry of the line score, after two
# halves and two periods of extra time.
_SOCCER_SHOOTOUT = 5


def _box_period_label(sport: Sport, index: int, count: int) -> str:
    """Column label for the ``index``-th period (0-based) of ``count`` total.

    Per sport: basketball/football ``Q1..Q4`` then ``OT`` (regulation is 4
    quarters), hockey ``P1..P3`` then ``OT``, soccer ``1st``/``2nd`` halves
    then ``ET``, ``ET2`` and ``Pens``, tennis/volleyball ``Set n``, baseball the inning number.
    Anything beyond regulation collapses to a single ``OT`` (or ``2OT`` …
    when several overtime columns are present), matching the live-state
    ``period_label`` convention.
    """
    number = index + 1
    if sport in (Sport.BASKETBALL, Sport.FOOTBALL):
        # _quarter_label maps period 5 -> "OT", 6 -> "2OT": reuse it so the
        # box score and the live header agree.
        return _quarter_label(number)
    if sport is Sport.HOCKEY:
        return _hockey_label(number)
    if sport is Sport.SOCCER:
        if number == 1:
            return "1st"
        if number == 2:
            return "2nd"
        if number == _SOCCER_SHOOTOUT:
            return "Pens"
        extra = number - 2
        return "ET" if extra == 1 else f"ET{extra}"
    if sport in (Sport.TENNIS, Sport.VOLLEYBALL):
        return f"Set {number}"
    if sport is Sport.BASEBALL:
        return str(number)
    # Unknown sport: generic 1-based period label.
    return str(number)


def _went_straight_to_penalties(events: Any) -> bool:
    """Whether a soccer shootout followed 90 minutes, from the ``keyEvents``.

    True only when the events cover the shootout and have none from extra
    time.  A feed too thin to list the shootout proves nothing.
    """
    if not isinstance(events, list):
        return False
    periods = {
        _coerce_int(event["period"].get("number"))
        for event in events
        if isinstance(event, dict) and isinstance(event.get("period"), dict)
    }
    return _SOCCER_SHOOTOUT in periods and not periods & {3, 4}


def _parse_period_scores(
    competition: dict[str, Any], sport: Sport, events: Any = None
) -> list[PeriodScore]:
    """Per-period line scores for both sides from the summary header.

    ESPN ships one ``linescores`` entry per period on each competitor; the
    two sides are aligned by index and zipped into a :class:`PeriodScore`
    with a per-sport column label.  A side that played fewer periods (e.g.
    a home team that skips the bottom of the 9th) is padded with 0 so the
    columns stay aligned.  Returns ``[]`` when no usable linescores exist.

    ``events`` are a soccer summary's ``keyEvents``.  In a cup that goes
    straight from 90 minutes to penalties ESPN still sends extra time, as
    zeros; those columns are left out when the events show it was not played.
    """
    competitors = competition.get("competitors")
    if not isinstance(competitors, list):
        return []
    home = _find_side(competitors, "home")
    away = _find_side(competitors, "away")
    if home is None or away is None:
        return []
    home_lines = _linescore_values(home)
    away_lines = _linescore_values(away)
    count = max(len(home_lines), len(away_lines))
    if count <= 0:
        return []
    skipped: tuple[int, ...] = ()
    if sport is Sport.SOCCER and count >= _SOCCER_SHOOTOUT:
        if _went_straight_to_penalties(events):
            skipped = (2, 3)
        # The entry is the goals and the kicks added up in some competitions;
        # ``shootoutScore`` is always the kicks alone.
        for side, lines in ((home, home_lines), (away, away_lines)):
            kicks = _coerce_int(side.get("shootoutScore"))
            if kicks is not None and len(lines) >= _SOCCER_SHOOTOUT:
                lines[_SOCCER_SHOOTOUT - 1] = kicks
    periods: list[PeriodScore] = []
    for index in range(count):
        if index in skipped:
            continue
        home_pts = home_lines[index] if index < len(home_lines) else 0
        away_pts = away_lines[index] if index < len(away_lines) else 0
        periods.append(
            PeriodScore(
                label=_box_period_label(sport, index, count),
                home=home_pts,
                away=away_pts,
            )
        )
    return periods


def _linescore_values(competitor: dict[str, Any]) -> list[int]:
    """A competitor's per-period scores as ints (``value``/``displayValue``)."""
    linescores = competitor.get("linescores")
    if not isinstance(linescores, list):
        return []
    values: list[int] = []
    for entry in linescores:
        if isinstance(entry, dict):
            points = _coerce_int(entry.get("value"))
            if points is None:
                points = _coerce_int(entry.get("displayValue"))
            values.append(points or 0)
        else:
            values.append(_coerce_int(entry) or 0)
    return values


def _leader_detail(leader: dict[str, Any], category: dict[str, Any]) -> str | None:
    """A short stat line for one leader, e.g. ``"31 PTS"`` / ``"2 Goals"``.

    Prefers ESPN's ``mainStat`` (``{value, label}`` -> "31 PTS"); falls
    back to the leader ``displayValue`` paired with the category's
    ``displayName``/``name`` ("2 Points"), then to the free-text
    ``summary``.  Returns ``None`` when nothing usable is present.
    """
    main_stat = leader.get("mainStat")
    if isinstance(main_stat, dict):
        value = main_stat.get("value")
        label = main_stat.get("label")
        value_text = str(value).strip() if value not in (None, "") else ""
        label_text = str(label).strip() if isinstance(label, str) else ""
        if value_text and label_text:
            return f"{value_text} {label_text}"
        if value_text:
            return value_text
    display_value = leader.get("displayValue")
    value_text = str(display_value).strip() if display_value not in (None, "") else ""
    if value_text:
        label = category.get("displayName") or category.get("name")
        label_text = str(label).strip() if isinstance(label, str) and label else ""
        return f"{value_text} {label_text}".strip() or None
    summary = leader.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary.strip()
    return None


def _top_performers_for_team(
    team_block: dict[str, Any], side: str, limit: int = 3
) -> list[Performer]:
    """Up to ``limit`` notable performers for one team's leaders block.

    ESPN groups a team's leaders by stat category ("points", "goals",
    "assists", …); we take the top leader of each category in order,
    deduped by athlete (a player leading two categories appears once with
    the first), up to ``limit``.  Returns ``[]`` when the block has no
    usable named leader.
    """
    categories = team_block.get("leaders")
    if not isinstance(categories, list):
        return []
    out: list[Performer] = []
    seen: set[str] = set()
    for category in categories:
        if not isinstance(category, dict):
            continue
        leaders = category.get("leaders")
        if not isinstance(leaders, list):
            continue
        for leader in leaders:
            if not isinstance(leader, dict):
                continue
            name = _athlete_name(leader)
            if not name or name in seen:
                continue
            detail = _leader_detail(leader, category)
            if detail is None:
                continue
            out.append(Performer(name=name, side=side, detail=detail))
            seen.add(name)
            break  # one (top) leader per category
        if len(out) >= limit:
            break
    return out


# Curated, ordered team box-score stats per sport: ESPN stat ``name`` ->
# display label.  Only these (when present on both sides) render as the
# comparison table, in this order; sports without an entry fall back to the
# provider's own first handful of two-sided stats.
_TEAM_STAT_SPECS: dict[Sport, list[tuple[str, str]]] = {
    Sport.SOCCER: [
        ("possessionPct", "Possession"),
        ("totalShots", "Shots"),
        ("shotsOnTarget", "Shots on Target"),
        ("wonCorners", "Corners"),
        ("foulsCommitted", "Fouls"),
        ("offsides", "Offsides"),
        ("yellowCards", "Yellow Cards"),
        ("redCards", "Red Cards"),
        ("saves", "Saves"),
    ],
}


def _team_stat_value(raw: str | None, name: str) -> str:
    """Display form for a stat value — append "%" to percentage stats."""
    if raw is None or raw == "":
        return "—"
    if name.endswith("Pct") and not raw.endswith("%"):
        return f"{raw}%"
    return raw


def _parse_team_stats(boxscore: Any, sport: Sport) -> list[TeamStat]:
    """Team-vs-team comparison stats from ``boxscore.teams[].statistics``.

    Each team block carries a ``statistics`` list of ``{name, label,
    displayValue}``; the two sides are aligned by ``homeAway`` and zipped
    into ``(label, home, away)`` rows.  Only sports with a curated spec
    (``_TEAM_STAT_SPECS`` — soccer today) produce a comparison; other sports
    nest their team stats under category groups with no flat value, so we
    emit nothing rather than empty rows.  Returns ``[]`` otherwise.
    """
    if not isinstance(boxscore, dict):
        return []
    teams = boxscore.get("teams")
    if not isinstance(teams, list):
        return []
    by_side: dict[str, dict[str, tuple[str | None, str | None]]] = {}
    for team in teams:
        if not isinstance(team, dict):
            continue
        side = team.get("homeAway")
        if side not in ("home", "away"):
            continue
        stats: dict[str, tuple[str | None, str | None]] = {}
        for stat in team.get("statistics") or []:
            if not isinstance(stat, dict) or not isinstance(stat.get("name"), str):
                continue
            value = stat.get("displayValue")
            stats[stat["name"]] = (
                stat.get("label"),
                str(value) if value is not None else None,
            )
        by_side[side] = stats
    home = by_side.get("home")
    away = by_side.get("away")
    if not home or not away:
        return []

    # Only emit the comparison for sports we have a curated spec for: other
    # sports (e.g. baseball) nest their team stats under category groups
    # ("batting"/"pitching") with no flat displayValue, which a generic pass
    # would render as empty "—" rows.  Better to show no table than garbage.
    spec = _TEAM_STAT_SPECS.get(sport)
    if not spec:
        return []
    out: list[TeamStat] = []
    for name, label in spec:
        h = home.get(name)
        a = away.get(name)
        if h is None and a is None:
            continue
        out.append(
            TeamStat(
                label=label,
                home=_team_stat_value(h[1] if h else None, name),
                away=_team_stat_value(a[1] if a else None, name),
            )
        )
    return out


def _parse_performers(data: dict[str, Any], competition: dict[str, Any]) -> list[Performer]:
    """Top performers from the summary's top-level ``leaders[]`` block.

    Each ``leaders[]`` entry is one team's leaders; the team carries no
    ``homeAway`` flag there, so its side is resolved by matching the team
    id against the header competitors.  One performer per team (the
    headline-category leader) is emitted, home first.  A block whose team
    can't be matched, or which has no usable leader, is skipped.
    """
    blocks = data.get("leaders")
    if not isinstance(blocks, list) or not blocks:
        return []
    competitors = competition.get("competitors")
    side_by_team_id: dict[str, str] = {}
    if isinstance(competitors, list):
        for competitor in competitors:
            if not isinstance(competitor, dict):
                continue
            side = competitor.get("homeAway")
            raw_team = competitor.get("team")
            team_id = str(raw_team.get("id")) if isinstance(raw_team, dict) else None
            if side in ("home", "away") and team_id:
                side_by_team_id[team_id] = side

    home_performers: list[Performer] = []
    away_performers: list[Performer] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        raw_team = block.get("team")
        team_id = str(raw_team.get("id")) if isinstance(raw_team, dict) else None
        side = side_by_team_id.get(team_id) if team_id else None
        if side not in ("home", "away"):
            continue
        performers = _top_performers_for_team(block, side)
        if side == "home" and not home_performers:
            home_performers = performers
        elif side == "away" and not away_performers:
            away_performers = performers
    return home_performers + away_performers


def _parse_goals(data: Any) -> list[Goal]:
    """Goal events from a soccer summary's ``keyEvents`` (scorer + team).

    Every scoring play is a goal, whatever its type: ESPN has one for plain
    goals ("goal") and others for headers, volleys, free kicks, penalties
    and own goals.  The scorer is in ``participants[0].athlete``; ``team`` is
    the side the goal counts for, also for an own goal.  Own goals and
    penalties are told by the type, never by the text: "Archie Brown Goal"
    contains "own goal".  Shootout kicks are not goals.  Returns ``[]`` for
    sports/payloads without goal events.
    """
    if not isinstance(data, dict):
        return []
    events = data.get("keyEvents")
    if not isinstance(events, list):
        return []
    goals: list[Goal] = []
    for event in events:
        if not isinstance(event, dict) or not event.get("scoringPlay"):
            continue
        if event.get("shootout"):
            continue
        type_obj = event.get("type")
        kind = type_obj.get("type") if isinstance(type_obj, dict) else None
        participants = event.get("participants")
        player: str | None = None
        if isinstance(participants, list) and participants:
            athlete = participants[0].get("athlete") if isinstance(participants[0], dict) else None
            if isinstance(athlete, dict):
                name = athlete.get("displayName")
                if isinstance(name, str) and name:
                    player = name
        if not player:
            continue
        team_obj = event.get("team")
        team = team_obj.get("displayName") if isinstance(team_obj, dict) else None
        if not (isinstance(team, str) and team):
            continue
        clock = event.get("clock")
        minute = clock.get("displayValue") if isinstance(clock, dict) else None
        goals.append(
            Goal(
                player=player,
                team=team,
                minute=minute if isinstance(minute, str) and minute else None,
                own_goal=kind == "own-goal",
                penalty=kind == "penalty---scored",
            )
        )
    return goals


# Bound the win-probability series + play-by-play so a long game can't bloat
# the summary payload (the chart/timeline only need a readable resolution).
_WIN_PROB_MAX_POINTS = 160
_PLAYS_MAX = 50


def _parse_win_probability(data: Any) -> tuple[float, ...]:
    """Home-side win-probability series (0–100) from a summary payload.

    ESPN ships an inline ``winprobability`` array (one entry per play, in
    chronological order) with ``homeWinPercentage`` as a 0–1 fraction.
    Converted to 0–100 and evenly downsampled so a long game stays a
    readable chart.  ``()`` when the feed has no series.
    """
    if not isinstance(data, dict):
        return ()
    series = data.get("winprobability")
    if not isinstance(series, list) or not series:
        return ()
    points: list[float] = []
    for entry in series:
        if not isinstance(entry, dict):
            continue
        pct = _coerce_float(entry.get("homeWinPercentage"))
        if pct is None:
            continue
        points.append(round(pct * 100.0, 1))
    if len(points) <= _WIN_PROB_MAX_POINTS:
        return tuple(points)
    # Evenly downsample, always keeping the first and last point.
    step = len(points) / _WIN_PROB_MAX_POINTS
    sampled = [points[int(i * step)] for i in range(_WIN_PROB_MAX_POINTS)]
    sampled[-1] = points[-1]
    return tuple(sampled)


def _play_period_label(period: Any) -> str:
    """Human period label from a play/keyEvent ``period`` object."""
    if not isinstance(period, dict):
        return ""
    display = period.get("displayValue")
    if isinstance(display, str) and display:
        return display
    type_value = period.get("type")
    number = period.get("number")
    parts = [str(p) for p in (type_value, number) if p not in (None, "")]
    return " ".join(parts)


def _parse_plays(data: Any, sport: Sport) -> list[GamePlay]:
    """Condensed key-moment play-by-play from a summary payload.

    Soccer reads ``keyEvents`` (goals, cards, subs); other sports read the
    ``scoringPlays`` list (falling back to scoring entries in ``plays``).
    Capped to the most recent ``_PLAYS_MAX`` moments so the timeline stays
    glanceable.  ``[]`` when the feed exposes none.
    """
    if not isinstance(data, dict):
        return []
    plays: list[GamePlay] = []
    if sport is Sport.SOCCER:
        events = data.get("keyEvents")
        if isinstance(events, list):
            for event in events:
                if not isinstance(event, dict):
                    continue
                text = event.get("text") or event.get("shortText")
                type_obj = event.get("type")
                label = type_obj.get("text") if isinstance(type_obj, dict) else None
                if not (isinstance(text, str) and text):
                    text = label
                if not (isinstance(text, str) and text):
                    continue
                clock = event.get("clock")
                team_obj = event.get("team")
                plays.append(
                    GamePlay(
                        text=text,
                        period_label=_play_period_label(event.get("period")),
                        clock=(clock.get("displayValue") if isinstance(clock, dict) else None),
                        team=(team_obj.get("displayName") if isinstance(team_obj, dict) else None),
                        scoring=bool(event.get("scoringPlay")),
                    )
                )
    else:
        raw = data.get("scoringPlays")
        if not (isinstance(raw, list) and raw):
            all_plays = data.get("plays")
            raw = (
                [p for p in all_plays if isinstance(p, dict) and p.get("scoringPlay")]
                if isinstance(all_plays, list)
                else []
            )
        for play in raw if isinstance(raw, list) else []:
            if not isinstance(play, dict):
                continue
            text = play.get("text")
            if not (isinstance(text, str) and text):
                continue
            team_obj = play.get("team")
            plays.append(
                GamePlay(
                    text=text,
                    period_label=_play_period_label(play.get("period")),
                    clock=(
                        play.get("clock", {}).get("displayValue")
                        if isinstance(play.get("clock"), dict)
                        else None
                    ),
                    team=(team_obj.get("displayName") if isinstance(team_obj, dict) else None),
                    home_score=_coerce_int(play.get("homeScore")),
                    away_score=_coerce_int(play.get("awayScore")),
                    scoring=bool(play.get("scoringPlay")),
                )
            )
    return plays[-_PLAYS_MAX:]


def _parse_pickcenter(
    data: Any,
) -> tuple[str | None, str | None, int | None, int | None, float | None, float | None]:
    """Read a sportsbook line off a summary payload's ``pickcenter``.

    Returns ``(provider, details, home_moneyline, away_moneyline, spread,
    over_under)`` — each element independently ``None``.  ESPN fills
    ``pickcenter`` for US sports; soccer typically leaves it empty/null, so
    every lookup is defensive.  ``spread`` is ESPN's home-relative point
    spread (negative = home favored); ``details`` (e.g. ``"ATL -175"``) is
    the unambiguous display line.
    """
    none6 = (None, None, None, None, None, None)
    if not isinstance(data, dict):
        return none6
    pickcenter = data.get("pickcenter")
    if not isinstance(pickcenter, list):
        return none6
    entry = next((p for p in pickcenter if isinstance(p, dict)), None)
    if entry is None:
        return none6
    provider_obj = entry.get("provider")
    provider = provider_obj.get("name") if isinstance(provider_obj, dict) else None
    details = entry.get("details")
    home_odds = entry.get("homeTeamOdds")
    away_odds = entry.get("awayTeamOdds")
    return (
        provider if isinstance(provider, str) else None,
        details if isinstance(details, str) else None,
        _coerce_int(home_odds.get("moneyLine")) if isinstance(home_odds, dict) else None,
        _coerce_int(away_odds.get("moneyLine")) if isinstance(away_odds, dict) else None,
        _coerce_float(entry.get("spread")),
        _coerce_float(entry.get("overUnder")),
    )


def _gameprojection(side: Any) -> float | None:
    """Win-probability percentage from one side of the predictor feed."""
    if not isinstance(side, dict):
        return None
    stats = side.get("statistics")
    if not isinstance(stats, list):
        return None
    for stat in stats:
        if isinstance(stat, dict) and stat.get("name") == "gameProjection":
            return _coerce_float(stat.get("displayValue"))
    return None


def _parse_predictor(data: Any) -> tuple[float | None, float | None]:
    """``(home_win_pct, away_win_pct)`` from the core predictor payload."""
    if not isinstance(data, dict):
        return (None, None)
    return (
        _gameprojection(data.get("homeTeam")),
        _gameprojection(data.get("awayTeam")),
    )


def _core_event_path(provider_key: str) -> str:
    """Core-API ``{sport}/leagues/{league}`` path for a ``{sport}/{league}`` key.

    The site API addresses a league as ``{sport}/{league}`` (e.g.
    ``baseball/mlb``), but the core API inserts a ``leagues`` segment
    (``baseball/leagues/mlb``).  ``provider_key`` carries the site form, so
    the predictor URL has to re-insert it or the endpoint 404s.
    """
    sport, _, league = provider_key.partition("/")
    return f"{sport}/leagues/{league}" if league else provider_key


def _odds_has_signal(odds: GameOdds) -> bool:
    """Whether any odds/win-prob field carries a value worth returning."""
    return any(
        value is not None
        for value in (
            odds.provider,
            odds.details,
            odds.home_moneyline,
            odds.away_moneyline,
            odds.spread,
            odds.over_under,
            odds.home_win_pct,
            odds.away_win_pct,
        )
    )


_CLIPS_MAX = 12


def _parse_clips(data: Any) -> list[Clip]:
    """Highlight clips from a summary payload's top-level ``videos[]``.

    A clip is only worth keeping with a headline and a web link (the raw
    media URLs are unreliable), and clips whose
    ``timeRestrictions.expirationDate`` has already passed are dropped —
    the provider pulls them, so linking one would 404.  An absent or
    unparseable expiry keeps the clip.  Capped so a per-play-clip feed
    stays a highlight reel; malformed entries are skipped, never fatal.
    """
    if not isinstance(data, dict):
        return []
    videos = data.get("videos")
    if not isinstance(videos, list):
        return []
    clips: list[Clip] = []
    for video in videos:
        try:
            if not isinstance(video, dict):
                continue
            headline = video.get("headline")
            if not (isinstance(headline, str) and headline):
                continue
            links = video.get("links")
            web = links.get("web") if isinstance(links, dict) else None
            url = web.get("href") if isinstance(web, dict) else None
            if not (isinstance(url, str) and url):
                continue
            restrictions = video.get("timeRestrictions")
            if isinstance(restrictions, dict):
                expires = _parse_espn_datetime(restrictions.get("expirationDate"))
                if expires is not None and expires <= timeutil.utcnow():
                    continue
            description = video.get("description")
            thumbnail = video.get("thumbnail")
            clips.append(
                Clip(
                    headline=headline,
                    url=url,
                    description=description
                    if isinstance(description, str) and description
                    else None,
                    duration_seconds=_coerce_int(video.get("duration")),
                    thumbnail_url=thumbnail if isinstance(thumbnail, str) and thumbnail else None,
                )
            )
        except Exception:
            logger.warning("Skipping malformed ESPN video clip", exc_info=True)
            continue
        if len(clips) >= _CLIPS_MAX:
            break
    return clips


def _parse_game_summary(data: Any, league: League, provider_game_key: str) -> GameSummary | None:
    """Build a :class:`GameSummary` from a fetched ESPN summary payload.

    Period lines come from the header competitors' linescores; totals from
    the competitors' final score (the live-state score), and best-effort
    performers from the top-level ``leaders``.  Returns ``None`` only when
    the payload has no usable header competition at all; an otherwise-valid
    payload with no boxscore yields a summary with empty ``periods``.
    """
    if not isinstance(data, dict):
        return None
    header = data.get("header")
    if not isinstance(header, dict):
        return None
    competitions = header.get("competitions")
    if (
        not isinstance(competitions, list)
        or not competitions
        or not isinstance(competitions[0], dict)
    ):
        return None
    competition = competitions[0]
    try:
        competitors = competition.get("competitors")
        home = away = None
        if isinstance(competitors, list):
            home = _find_side(competitors, "home")
            away = _find_side(competitors, "away")
        if home is None or away is None:
            return None
        periods = _parse_period_scores(competition, league.sport, data.get("keyEvents"))
        performers = _parse_performers(data, competition)
        team_stats = _parse_team_stats(data.get("boxscore"), league.sport)
        goals = _parse_goals(data) if league.sport is Sport.SOCCER else []
        return GameSummary(
            game_id=f"espn:{provider_game_key}",
            periods=tuple(periods),
            performers=tuple(performers),
            team_stats=tuple(team_stats),
            goals=tuple(goals),
            home_total=_coerce_int(home.get("score")),
            away_total=_coerce_int(away.get("score")),
            win_probability=_parse_win_probability(data),
            plays=tuple(_parse_plays(data, league.sport)),
            clips=tuple(_parse_clips(data)),
        )
    except Exception:
        logger.warning(
            "Failed to parse ESPN game summary for game %s",
            provider_game_key,
            exc_info=True,
        )
        return None
