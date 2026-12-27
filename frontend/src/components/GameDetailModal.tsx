import { useMemo } from "react";

import { useGameDetail, useTeams } from "../hooks";
import { fightResultOf } from "../lib/fight";
import { goalsBySide } from "../lib/goalClock";
import { formatTime, longDay } from "../lib/time";
import type { Game, GameDetail } from "../types";
import {
  bettingLines,
  forecastFact,
  gameStatus,
  matchupNames,
  probabilityRows,
  sideCode,
} from "../views/matchup/model";
import { IdentityContext } from "../views/matchup/parts";
import { SideLineup } from "../views/matchup/Squads";
import { lineScoreOf } from "../views/today/model";
import { Loading, PanelFacts, PanelNote, SidePanel, SpotChip } from "./bs";
import { hasSummary } from "./boxscore/model";
import {
  Clips,
  FightOutcome,
  Leaders,
  Moments,
  Part,
  Projection,
  SideRow,
  TeamStats,
  WinChart,
} from "./boxscore/parts";
import GoalClock from "./GoalClock";
import LineScoreTable from "./LineScoreTable";
import { useLeagueIdentify } from "./useLeagueIdentify";

/**
 * The box score: a panel down the right edge with the game at the top and
 * whatever else the provider has for it under that. The detail is fetched
 * on opening and kept fresh while the game is live (`useGameDetail`).
 *
 * The caller owns the open state and simply mounts this with the target
 * `gameId`. `fallbackGame` is the row's already-loaded `Game`, so the sides
 * and the score are there at once while the rest is on its way.
 */
export default function GameDetailModal({
  gameId,
  fallbackGame,
  onClose,
}: {
  gameId: string;
  fallbackGame?: Game;
  onClose: () => void;
}) {
  const { data, isError, refetch } = useGameDetail(gameId);
  const game = data?.game ?? fallbackGame;
  const leagues = useTeams().data?.leagues;
  const league = leagues?.find((entry) => entry.id === game?.league_id)?.name;
  const identify = useLeagueIdentify(game?.league_id);

  return (
    <SidePanel
      label={game === undefined ? "Box score" : `Box score, ${matchupNames(game)}`}
      title="Box score"
      note={[league, game?.series].filter(Boolean).join(" · ") || undefined}
      onClose={onClose}
    >
      <IdentityContext.Provider value={identify}>
        {game !== undefined && <Head game={game} />}
        {data !== undefined ? (
          <Body detail={data} />
        ) : isError ? (
          <PanelNote onRetry={() => void refetch()}>
            Couldn’t load this game.
          </PanelNote>
        ) : (
          <Loading label="Loading the box score" className="border-t-2 border-ink">
            <div className="h-28 bg-tint" />
            {Array.from({ length: 6 }, (_, index) => (
              <div key={index} className="h-11 border-t border-hair" />
            ))}
          </Loading>
        )}
      </IdentityContext.Provider>
    </SidePanel>
  );
}

/** Where the game stands, and the two sides with the score. */
function Head({ game }: { game: Game }) {
  const status = gameStatus(game, new Date());
  const day = longDay(game.start_time);
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 bg-tint px-5 py-2">
        <span className="inline-flex items-center gap-2.5 font-condensed text-[1.375rem] font-bold uppercase leading-none">
          {status.live && <SpotChip>Live</SpotChip>}
          {status.headline}
          {status.detail !== null && (
            <span className="font-sans text-base font-normal normal-case tabular-nums">
              {status.detail}
            </span>
          )}
        </span>
        <span className="text-sm text-ink-2">
          {/* The headline of a game to come is already its time. */}
          {game.phase === "scheduled" ? day : `${day}, ${formatTime(game.start_time)}`}
        </span>
      </div>
      <SideRow game={game} side="away" />
      <SideRow game={game} side="home" />
    </>
  );
}

/**
 * Everything under the score, each part only when there is something for it.
 * The order is fixed, so the same thing is always in the same place.
 */
function Body({ detail }: { detail: GameDetail }) {
  const { game, summary, lineup, weather, odds } = detail;
  const identify = useLeagueIdentify(game.league_id);
  // The goals strip draws a side in the colour it is given.
  const coloured = useMemo<Game>(
    () => ({
      ...game,
      away: { ...game.away, ...identify(game.away, game.league_id) },
      home: { ...game.home, ...identify(game.home, game.league_id) },
    }),
    [game, identify],
  );

  const fight = fightResultOf(game);
  const line = lineScoreOf(game, summary);
  const series = summary?.win_probability ?? [];
  // Lines and the projection are about a game still open: once it is over
  // the score has answered them.
  const open = game.phase === "scheduled" || game.phase === "in_progress";
  const before = open
    ? probabilityRows(game, odds, null).find((row) => row.key === "before")
    : undefined;
  const lines = open ? bettingLines(game, odds) : [];
  const forecast =
    game.phase === "scheduled" && weather !== null ? forecastFact(weather) : null;
  const facts = [
    { label: "Venue", value: game.venue },
    { label: "Watch", value: game.broadcasts.join(" · ") },
    { label: "Forecast", value: forecast },
  ].filter((fact) => fact.value !== null && fact.value !== "");
  const lineups = lineup !== null && (lineup.away !== null || lineup.home !== null);
  const scored = hasSummary(summary);
  const live = game.phase === "in_progress" && series.length > 1;
  const now = series[series.length - 1] ?? 50;
  const ahead = now >= 50 ? game.home : game.away;

  return (
    <>
      {fight !== null && (
        <Part title="Result">
          <FightOutcome result={fight} />
        </Part>
      )}
      {line !== null && <LineScoreTable game={game} line={line} inset="px-5" />}
      {facts.length > 0 && (
        <div className="border-t-2 border-ink">
          <PanelFacts rows={facts} />
        </div>
      )}
      {summary !== null && goalsBySide(summary.goals, game) !== null && (
        <Part title="Goals">
          <div className="px-5 py-4">
            <GoalClock game={coloured} summary={summary} />
          </div>
        </Part>
      )}
      {(series.length > 1 || before !== undefined) && (
        <Part
          title="Win probability"
          summary={
            live
              ? `${sideCode(ahead)} ${Math.round(Math.max(now, 100 - now))}% now`
              : undefined
          }
        >
          {series.length > 1 && <WinChart game={game} series={series} />}
          {before !== undefined && (
            <div className={series.length > 1 ? "border-t border-hair" : undefined}>
              <Projection game={game} row={before} />
            </div>
          )}
        </Part>
      )}
      {lines.length > 0 && (
        <Part
          title="Betting lines"
          summary={game.phase === "scheduled" ? undefined : "Priced before the start"}
        >
          <PanelFacts rows={lines} />
        </Part>
      )}
      {summary !== null && summary.performers.length > 0 && (
        <Part title="Leaders">
          <Leaders game={game} performers={summary.performers} />
        </Part>
      )}
      {summary !== null && summary.plays.length > 0 && (
        <Part title="Key moments" summary={`${summary.plays.length} in all`}>
          <Moments game={game} plays={summary.plays} />
        </Part>
      )}
      {summary !== null && summary.team_stats.length > 0 && (
        <Part title="Team stats">
          <TeamStats game={game} stats={summary.team_stats} />
        </Part>
      )}
      {summary !== null && summary.clips.length > 0 && (
        <Part
          title="Highlights"
          summary={summary.clips.length === 1 ? "1 clip" : `${summary.clips.length} clips`}
        >
          <Clips clips={summary.clips} />
        </Part>
      )}
      {lineups && (
        <Part title="Projected lineups" summary="By position, not confirmed">
          <SideLineup game={game} side="away" lineup={lineup.away} />
          <div className="border-t-2 border-ink">
            <SideLineup game={game} side="home" lineup={lineup.home} />
          </div>
        </Part>
      )}
      {!scored && fight === null && (
        <PanelNote>
          {game.phase === "scheduled"
            ? "The box score starts when the game does."
            : "There is no box score for this game."}
        </PanelNote>
      )}
    </>
  );
}
