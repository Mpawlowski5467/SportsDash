"""A soccer competition's top scorers: the Golden Boot.

ESPN keeps the list for the whole season (``espn_leaders``), so this is one
request, whatever part of the season the app has stored matches for.

The list is of the season the league's stored table shows, because the two
stand side by side.  ESPN's own idea of the current season is normally the
same; when one of them has moved on to the next season first, the table's is
asked for by year.  Before a season's first goal the board is empty.

A list that cannot be fetched is a 503, never an empty board: the one already
on screen stays, and nothing is cached.
"""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import domain
from app.providers import espn_leaders
from app.schemas import ScorerOut, ScorersOut
from app.services import cache, repository

router = APIRouter()

_CACHE_TTL_SECONDS = 1800  # 30 min — the list only moves as matches finish

# "2026-27" of "2026-27 English Premier League", "2027" of "2027 Swedish
# Allsvenskan": what two labels of one season have in common.
_SEASON_RE = re.compile(r"\s*(\d{4})(?:[-/–]\d{2,4})?")


@router.get("/scorers/{league_id}", response_model=ScorersOut)
async def scorers(league_id: str, session: AsyncSession = Depends(get_session)) -> ScorersOut:
    league = await repository.get_league(session, league_id)
    if league is None:
        raise HTTPException(status_code=404, detail="Unknown league")
    if league.sport != domain.Sport.SOCCER.value or league.provider != "espn":
        return ScorersOut(league_id=league.id, league_name=league.name)

    table = await repository.get_standings(session, league_id)
    shown = _SEASON_RE.match(table.season) if table is not None else None

    cache_key = f"scorers:v2:{league_id}:{shown[0].strip() if shown else 'current'}"
    cached = await cache.cache_get_json(cache_key)
    if cached is not None:
        return ScorersOut(**cached)

    try:
        board = await espn_leaders.fetch_season_scorers(league.provider_key)
        season = board.season
        current = _SEASON_RE.match(season or "")
        if table is not None and shown and current and shown[0].strip() != current[0].strip():
            board = await espn_leaders.fetch_season_scorers(league.provider_key, int(shown[1]))
            # The reply names ESPN's current season even when asked for another.
            season = table.season
    except espn_leaders.EspnLeadersError as exc:
        # Already logged by the provider.
        raise HTTPException(status_code=503, detail="Upstream provider unavailable") from exc

    # Teams you follow in this league, so their scorers stand out.
    followed_names = {
        team.name.strip().casefold()
        for team in await repository.list_teams(session)
        if team.league_id == league_id
    }
    result = ScorersOut(
        league_id=league.id,
        league_name=league.name,
        season=season,
        rows=[
            ScorerOut(
                rank=index + 1,
                player=entry.player,
                team=entry.team,
                team_logo_url=entry.team_logo_url,
                goals=entry.goals,
                highlighted=entry.team.strip().casefold() in followed_names,
            )
            for index, entry in enumerate(board.rows)
        ],
    )
    await cache.cache_set_json(cache_key, result.model_dump(), _CACHE_TTL_SECONDS)
    return result
