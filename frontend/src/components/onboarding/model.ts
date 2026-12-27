import type { CatalogLeague, Sport } from "../../types";
import { sportWords } from "../../lib/labels";
import {
  followAllIds,
  totalSelected,
  type RemovedFollow,
  type SelectionState,
} from "./selection";

/** The order the league step lists its sports in. */
const SPORT_ORDER: Sport[] = [
  "football",
  "basketball",
  "baseball",
  "hockey",
  "soccer",
  "tennis",
  "mma",
  "golf",
  "racing",
  "volleyball",
];

/** Heading for a sport; one this list has never heard of still reads right. */
function sportLabel(sport: Sport): string {
  return sport === "mma" ? "MMA" : sport.charAt(0).toUpperCase() + sport.slice(1);
}

export interface LeagueGroup {
  title: string;
  leagues: CatalogLeague[];
  /** How many of the grid's columns it takes: one for each league, up to all. */
  span: number;
}

/**
 * The league step's groups: club leagues by sport, then the national-team
 * competitions together.
 *
 * Each takes as many columns as it has leagues, so the sports with one
 * league share a row. Where the next group would not fit in what is left of
 * a row, the first later one that does is brought forward: the list itself
 * is in the order it is drawn, so Tab and a screen reader follow the eye.
 */
export function leagueGroups(
  leagues: readonly CatalogLeague[],
  columns: number,
): LeagueGroup[] {
  const clubs = leagues.filter((league) => !league.national);
  // Known sports first, then any the catalog has that this list does not:
  // a new sport must never vanish.
  const sports = [...new Set([...SPORT_ORDER, ...clubs.map((league) => league.sport)])];
  const waiting = [
    ...sports.map((sport) => ({
      title: sportLabel(sport),
      leagues: clubs.filter((league) => league.sport === sport),
    })),
    { title: "National teams", leagues: leagues.filter((league) => league.national) },
  ]
    .filter((group) => group.leagues.length > 0)
    .map((group) => ({ ...group, span: Math.min(columns, group.leagues.length) }));

  const placed: LeagueGroup[] = [];
  let left = columns;
  while (waiting.length > 0) {
    const fits = waiting.findIndex((group) => group.span <= left);
    // Nothing fits what is left of this row: the next one in turn starts a new one.
    const [next] = waiting.splice(Math.max(fits, 0), 1);
    left = fits === -1 ? columns - next.span : left - next.span;
    if (left === 0) left = columns;
    placed.push(next);
  }
  return placed;
}

/** Plain plural for the entity noun ("team" to "teams"). */
export function plural(noun: string): string {
  return noun.endsWith("s") ? noun : `${noun}s`;
}

/**
 * What a pick is called across these leagues: their shared noun when they
 * agree ("player", "fighter"), else "team".
 */
export function sharedNoun(
  leagueIds: readonly string[],
  leagues: ReadonlyMap<string, CatalogLeague>,
): string {
  const nouns = new Set(leagueIds.map((id) => leagues.get(id)?.entity_noun ?? "team"));
  return nouns.size === 1 ? [...nouns][0] : "team";
}

/** "5 teams, 1 whole league"; empty while nothing is picked. */
export function picksLine(state: SelectionState, noun: string): string {
  const picks = totalSelected(state);
  const whole = followAllIds(state).length;
  return [
    picks === 0 ? null : `${picks} ${picks === 1 ? noun : plural(noun)}`,
    whole === 0 ? null : `${whole} whole ${whole === 1 ? "league" : "leagues"}`,
  ]
    .filter(Boolean)
    .join(", ");
}

/** What a save would unfollow, counted: "2 picks, 1 whole league". */
export function removedLine(removed: readonly RemovedFollow[]): string {
  const teams = removed.reduce((sum, entry) => sum + entry.teams.length, 0);
  const whole = removed.filter((entry) => entry.followAllRemoved).length;
  return [
    teams === 0 ? null : `${teams} ${teams === 1 ? "pick" : "picks"}`,
    whole === 0 ? null : `${whole} whole ${whole === 1 ? "league" : "leagues"}`,
  ]
    .filter(Boolean)
    .join(", ");
}

/** What following a league whole brings: "Every match", "Every race". */
export function everyGame(sport: Sport | undefined): string {
  // The two whose calendar is not made of games at all.
  if (sport === "racing") return "Every race";
  if (sport === "golf") return "Every tournament";
  return `Every ${sportWords(sport).game}`;
}
