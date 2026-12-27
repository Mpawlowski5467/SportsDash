import type { Game, GameSide, Sport, StandingRow, Standings } from "../../types";
import { hasSeasonRecord } from "../../views/results/model";
import {
  ordinal,
  outcomeFor,
  recordText,
  resultFor,
  tableName,
  type Outcome,
  type SideKey,
} from "../../views/today/model";

/**
 * Sports whose "teams" are individual athletes (or, for golf, events): they
 * have no squad to follow anyone in.
 */
export const NO_PLAYER_FOLLOW_SPORTS: ReadonlySet<Sport> = new Set([
  "tennis",
  "mma",
  "golf",
  "racing",
]);

/** Roster ids are provider-prefixed ("espn:4711294"); follows key on the bare id. */
export function bareAthleteId(playerId: string): string {
  return playerId.startsWith("espn:") ? playerId.slice(5) : playerId;
}

/**
 * Which side of a game the page's team is on. By name, since a nation has
 * no id of its own; where the two payloads spell the name differently, it
 * is the side that is followed, and with nothing to go on the away side.
 */
export function ownSide(game: Game, name: string): SideKey {
  if (game.home.name === name) return "home";
  if (game.away.name === name) return "away";
  const id = game.home.team_id;
  return id !== null && game.followed_team_ids.includes(id) ? "home" : "away";
}

export function opponentOf(game: Game, name: string): GameSide {
  return game[ownSide(game, name) === "home" ? "away" : "home"];
}

/** How a game went for the page's team; null when it has no result to tell. */
export function resultOf(game: Game, name: string): Outcome | null {
  const side = ownSide(game, name);
  const id = game[side].team_id;
  // By id where there is one: it knows a fight's round count from a draw.
  return id === null ? outcomeFor(game, side) : resultFor(game, id);
}

/**
 * A run of results as a record, each sport's way: W–D–L in soccer, and
 * elsewhere W–L with the draws after it only when there are any.
 */
export function runRecord(results: readonly Outcome[], sport: Sport | null): string {
  const count = (letter: Outcome) => results.filter((result) => result === letter).length;
  const [w, d, l] = [count("W"), count("D"), count("L")];
  if (sport === "soccer") return `${w}–${d}–${l}`;
  return d > 0 ? `${w}–${l}–${d}` : `${w}–${l}`;
}

/** What a team's row in its league's table says about its season. */
export interface SeasonLine {
  /** Written the sport's own way; null where wins and losses mean nothing. */
  record: string | null;
  /** What the record covers. */
  span: string;
  /** "1st in Atlantic". */
  place: string;
  /** Points, in soccer, where they are what the place is decided on. */
  points: number | null;
}

/** The season as the table has it; null without a table or a row in it. */
export function seasonLine(
  standings: Standings | undefined,
  isTeam: (row: StandingRow) => boolean,
): SeasonLine | null {
  const row = standings?.rows.find(isTeam);
  if (standings === undefined || row === undefined) return null;
  const table = tableName(row, standings);
  return {
    record: hasSeasonRecord(standings.sport) ? recordText(row, standings.sport) : null,
    // A tournament's group is a few games, not a season.
    span: /^group\b/i.test(table) ? "in the group" : "this season",
    place: `${ordinal(row.rank)} in ${table}`,
    points: standings.sport === "soccer" ? row.points : null,
  };
}
