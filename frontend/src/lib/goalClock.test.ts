import { describe, expect, it } from "vitest";

import type { Game, Goal } from "../types";
import { goalClock, goalsBySide, minuteText, scorerLines } from "./goalClock";

const goal = (minute: string | null, more: Partial<Goal> = {}): Goal => ({
  player: "Ada Frost",
  team: "Larkmoor Albion",
  minute,
  own_goal: false,
  penalty: false,
  ...more,
});

describe("goalClock", () => {
  it("draws ninety minutes with room for added time after each half", () => {
    const clock = goalClock([goal("7'"), goal("73'")], false);
    // 45 + 10 + 45 + 10 minutes.
    expect(clock.marks.map(({ label }) => label)).toEqual(["0'", "45'", "90'"]);
    expect(clock.marks[2].left).toBeCloseTo((100 * 100) / 110);
    expect(clock.added).toHaveLength(2);
    expect(clock.place("7'")).toBeCloseTo((100 * 7) / 110);
    expect(clock.place("73'")).toBeCloseTo((100 * 83) / 110);
  });

  it("puts added time between the halves, in the order it was played", () => {
    const minutes = ["45'", "45'+5'", "46'", "90'", "90'+8'"];
    const clock = goalClock(minutes.map((minute) => goal(minute)), false);
    const places = minutes.map((minute) => clock.place(minute) as number);
    expect(places).toEqual([...places].sort((a, b) => a - b));
    expect(new Set(places).size).toBe(minutes.length);
    const [half] = clock.added;
    expect(places[1]).toBeGreaterThan(half.left);
    expect(places[1]).toBeLessThan(half.left + half.width);
    expect(places[2]).toBeGreaterThan(half.left + half.width);
  });

  it("makes room for a goal later than the usual added time", () => {
    const clock = goalClock([goal("90'+14'"), goal("12'")], false);
    // 45 + 10 + 45 + 15: the goal is a minute short of the end, not on it.
    expect(clock.place("90'+14'")).toBeCloseTo((100 * 114) / 115);
    expect(clock.place("12'")).toBeCloseTo((100 * 12) / 115);
  });

  it("adds extra time when a goal was scored in it", () => {
    const minutes = ["29'", "59'", "92'", "103'", "111'", "120'+5'"];
    const clock = goalClock(minutes.map((minute) => goal(minute)), false);
    expect(clock.marks.map(({ label }) => label)).toEqual(["0'", "45'", "90'", "105'", "120'"]);
    const places = minutes.map((minute) => clock.place(minute) as number);
    expect(places).toEqual([...places].sort((a, b) => a - b));
    expect(places[5]).toBeLessThan(100);
  });

  it("adds extra time when it was played without a goal", () => {
    expect(goalClock([goal("42'")], true).marks).toHaveLength(5);
    expect(goalClock([goal("42'")], false).marks).toHaveLength(3);
  });

  it("does not place a minute it cannot read", () => {
    const clock = goalClock([goal(null), goal("HT")], false);
    expect(clock.place(null)).toBeNull();
    expect(clock.place("HT")).toBeNull();
    expect(clock.place("12")).toBeCloseTo((100 * 12) / 110);
  });
});

describe("scorerLines", () => {
  it("gives a player one line, with a note on the goals that need one", () => {
    const goals = [
      goal("37'", { player: "Sam Reed" }),
      goal("45'+1'"),
      goal("87'", { player: "Sam Reed", penalty: true }),
    ];
    expect(scorerLines(goals)).toEqual([
      {
        player: "Sam Reed",
        goals: [
          { minute: "37'", note: null },
          { minute: "87'", note: "pen" },
        ],
      },
      { player: "Ada Frost", goals: [{ minute: "45+1'", note: null }] },
    ]);
  });

  it("keeps an own goal apart from the player's goals", () => {
    const lines = scorerLines([goal("7'", { own_goal: true }), goal("31'")]);
    expect(lines.map((line) => line.goals[0].note)).toEqual(["own goal", null]);
  });

  it("writes nothing for a missing minute", () => {
    expect(minuteText(null)).toBe("");
  });
});

describe("goalsBySide", () => {
  const game = {
    away: { name: "Pellwick Rangers" },
    home: { name: "Larkmoor Albion" },
  } as Pick<Game, "home" | "away">;

  it("splits the goals by the team they count for", () => {
    const own = goal("7'", { player: "Sam Reed", own_goal: true });
    const reply = goal("73'", { team: "Pellwick Rangers" });
    expect(goalsBySide([own, reply], game)).toEqual({ home: [own], away: [reply] });
  });

  it("is null without goals, and with a goal for neither team", () => {
    expect(goalsBySide([], game)).toBeNull();
    expect(goalsBySide([goal("7'"), goal("9'", { team: "Someone Else" })], game)).toBeNull();
  });
});
