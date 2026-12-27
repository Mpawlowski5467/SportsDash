import { useId, useState, type ReactNode } from "react";

import { fightMethodLabel, fightRoundLabel } from "../../lib/fight";
import { showsScore } from "../../lib/labels";
import { THEME_SURFACES } from "../../lib/theme";
import type {
  Clip,
  FightResult,
  Game,
  GamePlay,
  Performer,
  TeamStat,
} from "../../types";
import {
  barFills,
  favoredLine,
  sideTone,
  type ProbabilityRow,
} from "../../views/matchup/model";
import { SideBlock, useIdentity } from "../../views/matchup/parts";
import { ShareBar } from "../../views/matchup/WinProbability";
import { isFollowedSide, isIndividualSport, type SideKey } from "../../views/today/model";
import {
  FollowMark,
  Icon,
  MarkedName,
  PanelBand,
  ScoreFigure,
  teamFill,
} from "../bs";
import { useTheme } from "../ThemeProvider";
import {
  MOMENTS_CUT_PAST,
  clipLength,
  momentGroups,
  shortMoments,
  statShares,
} from "./model";

/** One part of the panel: its band, and what it heads. */
export function Part({
  title,
  summary,
  children,
}: {
  title: string;
  summary?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title}>
      <PanelBand title={title} summary={summary} />
      {children}
    </section>
  );
}

/** A side, large: its block, its name and its score. */
export function SideRow({ game, side: key }: { game: Game; side: SideKey }) {
  const side = game[key];
  const strong = sideTone(game, key) !== "trail";
  return (
    <div
      className={
        "flex items-center gap-3 px-5 py-3.5 sm:gap-4" +
        (key === "home" ? " border-t border-hair" : "")
      }
    >
      <SideBlock
        side={side}
        leagueId={game.league_id}
        size={52}
        className="max-sm:h-11 max-sm:w-11 max-sm:text-lg"
      />
      <div className="min-w-0 flex-1">
        <div
          className={
            "font-condensed text-[1.625rem] uppercase leading-none [overflow-wrap:anywhere] sm:text-[1.875rem] " +
            (strong ? "font-bold text-ink" : "font-semibold text-ink-2")
          }
        >
          <MarkedName
            name={side.name}
            mark={
              isFollowedSide(game, side) && (
                <FollowMark size="lg" className="ml-2.5 align-middle" />
              )
            }
          />
        </div>
        {/* People have no home. */}
        {!isIndividualSport(game.sport) && (
          <div className="mt-1 text-sm leading-tight text-muted">
            {key === "home" ? "Home" : "Away"}
          </div>
        )}
      </div>
      {showsScore(game) && (
        <div
          className={
            "flex-none font-condensed text-[3rem] leading-[0.8] tabular-nums sm:text-[3.5rem] " +
            (strong ? "font-bold text-ink" : "font-semibold text-muted")
          }
        >
          <ScoreFigure of={game.id} value={side.score} />
        </div>
      )}
    </div>
  );
}

/**
 * How a finished fight ended, where another sport has its line score: for a
 * fight this is the result.
 */
export function FightOutcome({ result }: { result: FightResult }) {
  const detail = [result.detail, fightRoundLabel(result)]
    .filter((part): part is string => part !== null && part !== "")
    .join(" · ");
  return (
    <div className="px-5 py-4">
      <p className="m-0 font-condensed text-[1.625rem] font-bold uppercase leading-none">
        {fightMethodLabel(result.method)}
      </p>
      {detail !== "" && (
        <p className="m-0 mt-1.5 text-sm text-ink-2 tabular-nums">{detail}</p>
      )}
    </div>
  );
}

// ── Win probability ─────────────────────────────────────────────────────

/** The two sides' fills where they can be told apart on this sheet, else null. */
function usePairFills(game: Game): { away: string; home: string } | null {
  const { theme } = useTheme();
  const away = useIdentity(game.away, game.league_id).color;
  const home = useIdentity(game.home, game.league_id).color;
  // The fills the blocks beside the bars are drawn in, so the two agree.
  const ratio = theme === "contrast" ? 7 : 4.5;
  return barFills(
    teamFill(away, ratio)?.fill,
    teamFill(home, ratio)?.fill,
    THEME_SURFACES[theme].sheet,
  );
}

/**
 * Each side's chance over the game: the away side above the middle line and
 * the home side below it, as the score rows are ordered. The further from
 * the line, the surer.
 */
export function WinChart({ game, series }: { game: Game; series: readonly number[] }) {
  const fills = usePairFills(game);
  const id = useId();
  const points = series.map((value, index) => ({
    x: (index / (series.length - 1)) * 300,
    // `series` is the home side's chance, so 100 is the bottom edge.
    y: Math.max(0, Math.min(100, value)),
  }));
  const area = `M0,50 ${points.map(({ x, y }) => `L${x},${y}`).join(" ")} L300,50 Z`;
  const last = points[points.length - 1].y;
  const leader = last >= 50 ? game.home : game.away;
  const over = game.phase === "final";
  return (
    <div className="px-5 pb-3 pt-4">
      <div className="flex gap-2.5">
        <div className="flex flex-none flex-col justify-between py-0.5">
          <SideBlock side={game.away} leagueId={game.league_id} />
          <SideBlock side={game.home} leagueId={game.league_id} />
        </div>
        <div className="h-[6.5rem] min-w-0 flex-1 border border-rule bg-sheet">
          <svg
            viewBox="0 0 300 100"
            preserveAspectRatio="none"
            className="block h-full w-full"
            role="img"
            aria-label={`Win probability over the game, ${over ? "ending" : "now"} at ${leader.name} ${Math.round(Math.max(last, 100 - last))} percent`}
          >
            <defs>
              <clipPath id={`${id}-away`}>
                <rect width="300" height="50" />
              </clipPath>
              <clipPath id={`${id}-home`}>
                <rect y="50" width="300" height="50" />
              </clipPath>
            </defs>
            <path
              d={area}
              fill={fills?.away ?? "var(--bs-muted)"}
              clipPath={`url(#${id}-away)`}
            />
            <path
              d={area}
              fill={fills?.home ?? "var(--bs-rule)"}
              clipPath={`url(#${id}-home)`}
            />
            <line
              x1="0"
              x2="300"
              y1="50"
              y2="50"
              stroke="var(--bs-ink)"
              vectorEffect="non-scaling-stroke"
            />
            <polyline
              points={points.map(({ x, y }) => `${x},${y}`).join(" ")}
              fill="none"
              stroke="var(--bs-ink)"
              strokeWidth="1.5"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
        </div>
      </div>
      <div
        aria-hidden="true"
        className="mt-1 flex justify-between pl-[2.75rem] text-sm text-muted"
      >
        <span>Start</span>
        <span>{over ? "End" : "Now"}</span>
      </div>
    </div>
  );
}

/** What was projected before the start: both sides' chances, and the bar. */
export function Projection({ game, row }: { game: Game; row: ProbabilityRow }) {
  const figure = (side: SideKey) =>
    "font-condensed text-[2rem] leading-none tabular-nums " +
    (row.favored === null || row.favored === side
      ? "font-bold text-ink"
      : "font-semibold text-muted");
  return (
    <div className="px-5 py-4">
      {/* The bar under them says the same figures aloud, once. */}
      <div aria-hidden="true" className="flex items-center justify-between gap-3">
        <span className="flex items-center gap-2.5">
          <SideBlock side={game.away} leagueId={game.league_id} />
          <span className={figure("away")}>{row.percent.away}%</span>
        </span>
        <span className="flex items-center gap-2.5">
          <span className={figure("home")}>{row.percent.home}%</span>
          <SideBlock side={game.home} leagueId={game.league_id} />
        </span>
      </div>
      <ShareBar game={game} row={row} />
      <p className="m-0 mt-2 text-sm text-ink-2">
        {row.title}: {favoredLine(game, row)}
      </p>
    </div>
  );
}

// ── Lists ───────────────────────────────────────────────────────────────

/** Key moments, period by period: when, whose, what, and the score after it. */
export function Moments({ game, plays }: { game: Game; plays: readonly GamePlay[] }) {
  const [all, setAll] = useState(false);
  const groups = momentGroups(game, plays);
  const long = plays.length > MOMENTS_CUT_PAST;
  const live = game.phase === "in_progress";
  const shown = long && !all ? shortMoments(groups, live) : groups;
  const clocked = groups.some((group) => group.moments.some((m) => m.clock !== null));
  const sided = groups.some((group) => group.moments.some((m) => m.side !== null));
  const toggle = long && (
    <p className="m-0 border-t border-hair px-5 py-3">
      <button
        type="button"
        aria-expanded={all}
        onClick={() => setAll((value) => !value)}
        className="bs-link cursor-pointer"
      >
        {all ? "Show fewer" : `Show all ${plays.length}`}
      </button>
    </p>
  );
  return (
    <>
      {/* While the game is on the list opens at its newest, so what is cut
          is above it. */}
      {live && toggle}
      {shown.map((group, index) => (
        <div key={`${group.period}-${index}`}>
          <h4 className="bs-label m-0 border-t border-hair bg-tint px-5 py-1.5">
            {group.period}
          </h4>
          <ul className="m-0 list-none p-0">
            {group.moments.map((moment, nth) => (
              <li
                key={nth}
                className="flex items-start gap-3 border-t border-hair px-5 py-2.5"
              >
                {clocked && (
                  <span className="w-12 flex-none font-condensed text-lg font-semibold leading-6 text-ink-2 tabular-nums">
                    {moment.clock}
                  </span>
                )}
                {sided && (
                  <span className="w-[2.125rem] flex-none">
                    {moment.side !== null && (
                      <SideBlock
                        side={game[moment.side]}
                        leagueId={game.league_id}
                        labelled
                      />
                    )}
                  </span>
                )}
                <span
                  className={
                    "min-w-0 flex-1 leading-6 [overflow-wrap:anywhere] " +
                    (moment.scored ? "font-semibold" : "text-ink-2")
                  }
                >
                  {moment.text}
                </span>
                {moment.score !== null && moment.scored && (
                  <span className="flex-none font-condensed text-[1.375rem] leading-6 text-muted tabular-nums">
                    <span className={moment.side === "away" ? "font-bold text-ink" : ""}>
                      {moment.score.away}
                    </span>
                    –
                    <span className={moment.side === "home" ? "font-bold text-ink" : ""}>
                      {moment.score.home}
                    </span>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
      {!live && toggle}
    </>
  );
}

/** Each side's leading players, side by side where there is room. */
export function Leaders({
  game,
  performers,
}: {
  game: Game;
  performers: readonly Performer[];
}) {
  return (
    <div className="flex flex-wrap gap-px bg-hair">
      {(["away", "home"] as const).map((key) => {
        const own = performers.filter((performer) => performer.side === key);
        if (own.length === 0) return null;
        return (
          <div key={key} className="min-w-0 flex-[1_1_15rem] bg-sheet">
            <h4 className="m-0 flex items-center gap-2.5 bg-tint px-5 py-1.5 text-sm font-semibold">
              <SideBlock side={game[key]} leagueId={game.league_id} />
              <span className="min-w-0 [overflow-wrap:anywhere]">{game[key].name}</span>
            </h4>
            <ul className="m-0 list-none p-0">
              {own.map((performer, index) => (
                <li
                  key={`${performer.name}-${index}`}
                  className="flex items-baseline justify-between gap-3 border-t border-hair px-5 py-2"
                >
                  <span className="min-w-0 font-semibold [overflow-wrap:anywhere]">
                    {performer.name}
                  </span>
                  <span className="max-w-[60%] flex-none text-right font-condensed text-xl font-bold uppercase leading-none tabular-nums">
                    {performer.detail}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

/** Stat by stat, away and home, with a bar where the two make up a whole. */
export function TeamStats({ game, stats }: { game: Game; stats: readonly TeamStat[] }) {
  const fills = usePairFills(game);
  const figure = (ahead: boolean) =>
    "font-condensed text-[1.375rem] leading-none tabular-nums " +
    (ahead ? "font-bold text-ink" : "font-medium text-ink-2");
  return (
    <>
      <div className="flex items-center justify-between px-5 py-2">
        <SideBlock side={game.away} leagueId={game.league_id} labelled />
        <SideBlock side={game.home} leagueId={game.league_id} labelled />
      </div>
      <ul className="m-0 list-none p-0">
        {stats.map((stat, index) => {
          const shares = statShares(stat);
          const segment = (share: number, fill: string | undefined, solid: boolean) => (
            <span
              className={
                "block h-full min-w-0 " +
                (fill !== undefined ? "" : solid ? "bg-ink" : "border border-ink")
              }
              // A side with nothing has no segment, not an empty outline.
              style={{ flex: `${share} 1 0%`, backgroundColor: fill }}
              hidden={share === 0}
            />
          );
          return (
            <li key={`${stat.label}-${index}`} className="border-t border-hair px-5 pb-2.5 pt-2">
              <div className="flex items-baseline justify-between gap-3">
                <span className={figure(shares === null || shares.away >= shares.home)}>
                  {stat.away}
                </span>
                <span className="text-center text-sm text-ink-2">{stat.label}</span>
                <span className={figure(shares === null || shares.home >= shares.away)}>
                  {stat.home}
                </span>
              </div>
              {shares !== null && (
                <div aria-hidden="true" className="mt-1.5 flex h-2 gap-0.5">
                  {segment(shares.away, fills?.away, shares.away >= shares.home)}
                  {segment(shares.home, fills?.home, shares.home > shares.away)}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** Highlight clips: each one opens the provider's own page in a new tab. */
export function Clips({ clips }: { clips: readonly Clip[] }) {
  return (
    <ul className="m-0 list-none p-0">
      {clips.map((clip, index) => (
        <li key={`${clip.url}-${index}`} className="border-t border-hair first:border-t-0">
          <a
            href={clip.url}
            target="_blank"
            rel="noreferrer"
            className="bs-focus-inset flex items-center gap-3 px-5 py-2.5 text-ink no-underline hover:bg-tint"
          >
            {clip.thumbnail_url !== null && (
              <img
                src={clip.thumbnail_url}
                alt=""
                loading="lazy"
                className="aspect-video w-24 flex-none bg-tint object-cover"
              />
            )}
            <span className="min-w-0 flex-1 text-sm font-semibold leading-snug [overflow-wrap:anywhere]">
              {clip.headline}
              {clip.duration_seconds !== null && (
                <span className="block font-normal text-muted tabular-nums">
                  {clipLength(clip.duration_seconds)}
                </span>
              )}
            </span>
            <Icon size={18}>
              <path d="M7 17L17 7M9 7h8v8" />
            </Icon>
          </a>
        </li>
      ))}
    </ul>
  );
}
