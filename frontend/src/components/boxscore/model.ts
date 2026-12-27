import { ordinal } from "../../lib/periodLabel";
import type { Game, GamePlay, GameSummary, TeamStat } from "../../types";
import type { SideKey } from "../../views/today/model";

/** Whether the provider sent anything a box score is made of. */
export function hasSummary(summary: GameSummary | null | undefined): boolean {
  return (
    summary !== null &&
    summary !== undefined &&
    (summary.periods.length > 0 ||
      summary.performers.length > 0 ||
      summary.team_stats.length > 0 ||
      summary.goals.length > 0 ||
      summary.home_total !== null ||
      summary.away_total !== null ||
      summary.win_probability.length > 1 ||
      summary.plays.length > 0 ||
      summary.clips.length > 0)
  );
}

// ── Key moments ─────────────────────────────────────────────────────────

/**
 * A moment's period in words. Football, soccer and hockey send a bare
 * number ("3"); the other sports send it written out ("3rd Quarter", "Top
 * 5th"), and that stands. Past regulation a number does not say which
 * overtime it is or whether it is a shootout, so it is not named closer
 * than what is certain.
 */
export function periodName(sport: Game["sport"], label: string): string {
  if (!/^\d+$/.test(label)) return label;
  const n = Number(label);
  if (sport === "football" || sport === "basketball") {
    return n > 4 ? "Overtime" : `${ordinal(n)} quarter`;
  }
  if (sport === "hockey") return n > 3 ? "Overtime" : `${ordinal(n)} period`;
  if (sport === "soccer") {
    if (n <= 2) return `${ordinal(n)} half`;
    return n === 5 ? "Penalties" : "Extra time";
  }
  return `Period ${n}`;
}

export interface Moment {
  text: string;
  clock: string | null;
  /** Whose moment it was, when that is known. */
  side: SideKey | null;
  /** The score moved, or the provider says this was a score. */
  scored: boolean;
  /** The score after it, away first; null when it did not come with one. */
  score: { away: number; home: number } | null;
}

export interface MomentGroup {
  period: string;
  moments: Moment[];
}

function namedSide(game: Game, team: string | null): SideKey | null {
  if (team === null) return null;
  if (team === game.away.name) return "away";
  return team === game.home.name ? "home" : null;
}

/**
 * The key moments, period by period, in the order they came.
 *
 * Basketball and baseball do not say whose play it was, but the running
 * score does: the side whose figure went up. The list is the END of a long
 * game (basketball sends its last fifty), so the first moment has no score
 * before it to compare with. 70-41 there is not two teams scoring at once;
 * its side is told only when the other has nothing yet.
 */
export function momentGroups(game: Game, plays: readonly GamePlay[]): MomentGroup[] {
  const groups: MomentGroup[] = [];
  let before: { away: number; home: number } | null = null;
  for (const play of plays) {
    const score: Moment["score"] =
      play.away_score === null || play.home_score === null
        ? null
        : { away: play.away_score, home: play.home_score };
    let side = namedSide(game, play.team);
    let moved = false;
    if (score !== null) {
      const from: { away: number; home: number } =
        before ??
        (score.away === 0 || score.home === 0 ? { away: 0, home: 0 } : score);
      const awayUp = score.away > from.away;
      const homeUp = score.home > from.home;
      moved = awayUp || homeUp;
      if (side === null && awayUp !== homeUp) side = awayUp ? "away" : "home";
      before = score;
    }
    const period = periodName(game.sport, play.period_label);
    const moment: Moment = {
      text: play.text.trim(),
      clock: play.clock === "" ? null : play.clock,
      side,
      scored: play.scoring || moved,
      score,
    };
    const last = groups[groups.length - 1];
    if (last !== undefined && last.period === period) last.moments.push(moment);
    else groups.push({ period, moments: [moment] });
  }
  return groups;
}

/** A list longer than this is cut to `MOMENTS_SHOWN` behind "Show all". */
export const MOMENTS_CUT_PAST = 20;
export const MOMENTS_SHOWN = 14;

/**
 * The part of a long list to open with: the newest moments of a game still
 * on, which are what is being followed, and otherwise the first.
 */
export function shortMoments(
  groups: readonly MomentGroup[],
  live: boolean,
  max: number = MOMENTS_SHOWN,
): MomentGroup[] {
  const total = groups.reduce((sum, group) => sum + group.moments.length, 0);
  const from = live ? Math.max(0, total - max) : 0;
  const to = from + max;
  let at = 0;
  const kept: MomentGroup[] = [];
  for (const group of groups) {
    const moments = group.moments.slice(
      Math.max(0, from - at),
      Math.max(0, to - at),
    );
    at += group.moments.length;
    if (moments.length > 0) kept.push({ period: group.period, moments });
  }
  return kept;
}

// ── Stats and clips ─────────────────────────────────────────────────────

/**
 * Two sides' figures as numbers that can share a bar, or null when the stat
 * is not one number a side ("12-31", "3:41") or there is nothing to share.
 */
export function statShares(stat: TeamStat): { away: number; home: number } | null {
  const figure = (value: string) =>
    /^\s*\d+(\.\d+)?\s*%?\s*$/.test(value) ? parseFloat(value) : Number.NaN;
  const away = figure(stat.away);
  const home = figure(stat.home);
  if (!Number.isFinite(away) || !Number.isFinite(home) || away + home <= 0) {
    return null;
  }
  return { away, home };
}

/** A clip's length as m:ss: 73 is "1:13". */
export function clipLength(seconds: number): string {
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}
