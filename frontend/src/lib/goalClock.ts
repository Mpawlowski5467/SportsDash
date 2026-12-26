import type { Game, Goal } from "../types";

/**
 * The match clock in a soccer box score: where each goal falls on a strip
 * running from kick-off to the end of added time, and who scored for whom.
 */

interface Minute {
  /** The minute on the clock: 45 for "45'+5'". */
  base: number;
  /** Minutes into added time: 5 for "45'+5'", otherwise 0. */
  added: number;
}

/** The provider writes "28'" and "45'+5'". */
function parseMinute(minute: string | null): Minute | null {
  const match = /^(\d{1,3})'?(?:\+(\d{1,2})'?)?$/.exec((minute ?? "").trim());
  if (match === null) return null;
  return { base: Number(match[1]), added: Number(match[2] ?? 0) };
}

/** "45+5'" from the provider's "45'+5'". */
export function minuteText(minute: string | null): string {
  return (minute ?? "").replace("'+", "+");
}

/** The minute each half ends on, and the room its added time always gets. */
const HALVES = [
  { end: 45, room: 10 },
  { end: 90, room: 10 },
];
const EXTRA_TIME = [
  { end: 105, room: 5 },
  { end: 120, room: 10 },
];

export interface GoalClock {
  /** The minutes written under the strip, at a percentage along it. */
  marks: { label: string; left: number }[];
  /** Added time after each half, as shaded parts of the strip. */
  added: { left: number; width: number }[];
  /** How far along the strip a goal is, in percent; null when unreadable. */
  place: (minute: string | null) => number | null;
}

/**
 * The strip for a match. Each half is as long as its minutes, with added
 * time after it: a fixed amount, or more when a goal came later than that,
 * so no goal is ever drawn earlier than it was scored. Extra time is drawn
 * only when it was played.
 */
export function goalClock(goals: Goal[], extraTimePlayed: boolean): GoalClock {
  const minutes = goals
    .map((goal) => parseMinute(goal.minute))
    .filter((minute) => minute !== null);
  const extraTime = extraTimePlayed || minutes.some(({ base }) => base > 90);

  let shift = 0; // the added time drawn before this half
  const halves = (extraTime ? [...HALVES, ...EXTRA_TIME] : HALVES).map(
    ({ end, room }) => {
      const latest = minutes.reduce(
        (most, { base, added }) => (base === end ? Math.max(most, added) : most),
        0,
      );
      const half = { end, shift, room: Math.max(room, latest + 1) };
      shift += half.room;
      return half;
    },
  );
  const last = halves[halves.length - 1];
  const percent = (at: number) => (100 * at) / (last.end + shift);

  return {
    marks: [
      { label: "0'", left: 0 },
      ...halves.map((half) => ({
        label: `${half.end}'`,
        left: percent(half.end + half.shift),
      })),
    ],
    added: halves.map((half) => ({
      left: percent(half.end + half.shift),
      width: percent(half.room),
    })),
    place: (minute) => {
      const parsed = parseMinute(minute);
      if (parsed === null) return null;
      const half = halves.find(({ end }) => parsed.base <= end) ?? last;
      return Math.min(100, percent(parsed.base + half.shift + parsed.added));
    },
  };
}

export interface ScorerLine {
  player: string;
  goals: { minute: string; note: "own goal" | "pen" | null }[];
}

/** One line a player, in the order of their first goal. */
export function scorerLines(goals: Goal[]): ScorerLine[] {
  const lines = new Map<string, ScorerLine>();
  for (const goal of goals) {
    // An own goal is a line of its own: it is not one of the player's goals.
    const key = `${goal.player}|${goal.own_goal}`;
    const line = lines.get(key) ?? { player: goal.player, goals: [] };
    line.goals.push({
      minute: minuteText(goal.minute),
      note: goal.own_goal ? "own goal" : goal.penalty ? "pen" : null,
    });
    lines.set(key, line);
  }
  return [...lines.values()];
}

/**
 * The goals counted for each side. Null when there are none, or when one is
 * for a team that is neither side by name: a list with a goal missing, or
 * under the wrong team, would be worse than no list.
 */
export function goalsBySide(
  goals: Goal[],
  game: Pick<Game, "home" | "away">,
): { away: Goal[]; home: Goal[] } | null {
  const away = goals.filter((goal) => goal.team === game.away.name);
  const home = goals.filter((goal) => goal.team === game.home.name);
  if (goals.length === 0 || away.length + home.length !== goals.length) return null;
  return { away, home };
}
