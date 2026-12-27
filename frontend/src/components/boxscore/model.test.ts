import { describe, expect, it } from "vitest";

import type { Game, GamePlay, GameSummary } from "../../types";
import {
  clipLength,
  hasSummary,
  momentGroups,
  periodName,
  shortMoments,
  statShares,
} from "./model";

const side = (name: string) => ({
  name,
  team_id: null,
  abbreviation: null,
  logo_url: null,
  color: null,
  score: null,
});
const game = (sport: Game["sport"]): Game =>
  ({ id: "g", sport, away: side("Miami Heat"), home: side("Boston Celtics") }) as unknown as Game;
const play = (over: Partial<GamePlay>): GamePlay => ({
  text: "A play",
  period_label: "1",
  clock: null,
  team: null,
  home_score: null,
  away_score: null,
  scoring: false,
  ...over,
});
const sides = (sport: Game["sport"], plays: GamePlay[]) =>
  momentGroups(game(sport), plays).flatMap((g) => g.moments.map((m) => m.side));

describe("periodName", () => {
  it("writes a bare number out in the sport's own word", () => {
    expect(periodName("football", "3")).toBe("3rd quarter");
    expect(periodName("hockey", "2")).toBe("2nd period");
    expect(periodName("soccer", "1")).toBe("1st half");
  });
  it("names what comes after regulation no closer than it knows", () => {
    expect(periodName("football", "5")).toBe("Overtime");
    expect(periodName("hockey", "5")).toBe("Overtime");
    expect(periodName("soccer", "4")).toBe("Extra time");
    expect(periodName("soccer", "5")).toBe("Penalties");
  });
  it("leaves a label that is already words alone", () => {
    expect(periodName("basketball", "3rd Quarter")).toBe("3rd Quarter");
    expect(periodName("baseball", "2nd Inning")).toBe("2nd Inning");
  });
});

describe("momentGroups", () => {
  it("groups by period, in order, and trims the text", () => {
    const groups = momentGroups(game("football"), [
      play({ text: "Field goal ", period_label: "1" }),
      play({ period_label: "1" }),
      play({ period_label: "2" }),
    ]);
    expect(groups.map((g) => [g.period, g.moments.length])).toEqual([
      ["1st quarter", 2],
      ["2nd quarter", 1],
    ]);
    expect(groups[0].moments[0].text).toBe("Field goal");
  });

  it("tells whose play it was from the score that went up", () => {
    expect(
      sides("baseball", [
        play({ away_score: 1, home_score: 0 }),
        play({ away_score: 1, home_score: 1 }),
        play({ away_score: 1, home_score: 2 }),
      ]),
    ).toEqual(["away", "home", "home"]);
  });

  it("does not credit the first play of a list that starts mid-game", () => {
    // Basketball sends its last fifty plays: this one was Boston's, at 70-41.
    const groups = momentGroups(game("basketball"), [
      play({ away_score: 41, home_score: 70, scoring: true }),
      play({ away_score: 41, home_score: 73, scoring: true }),
    ]);
    expect(groups[0].moments.map((m) => m.side)).toEqual([null, "home"]);
    expect(groups[0].moments[0].scored).toBe(true);
  });

  it("prefers the team the provider names", () => {
    expect(
      sides("soccer", [
        play({ team: "Boston Celtics", scoring: true }),
        play({ team: "Someone else" }),
      ]),
    ).toEqual(["home", null]);
  });

  it("marks a moment as scored by the flag or by the score, and no other", () => {
    // Football sends its scoring plays with the flag off.
    const moments = momentGroups(game("football"), [
      play({ away_score: 3, home_score: 0 }),
      play({ away_score: 3, home_score: 0 }),
      play({ text: "Yellow card", team: "Miami Heat" }),
      play({ scoring: true }),
    ]).flatMap((g) => g.moments);
    expect(moments.map((m) => m.scored)).toEqual([true, false, false, true]);
  });

  it("reads an empty clock as none", () => {
    expect(momentGroups(game("soccer"), [play({ clock: "" })])[0].moments[0].clock).toBeNull();
  });
});

describe("shortMoments", () => {
  const groups = momentGroups(
    game("football"),
    ["1", "1", "2", "2", "3"].map((period_label, i) =>
      play({ period_label, text: String(i) }),
    ),
  );
  const texts = (live: boolean, max: number) =>
    shortMoments(groups, live, max).map((g) => [g.period, g.moments.map((m) => m.text).join("")]);

  it("opens a finished game at its start", () => {
    expect(texts(false, 3)).toEqual([["1st quarter", "01"], ["2nd quarter", "2"]]);
  });
  it("opens a live game at its newest", () => {
    expect(texts(true, 2)).toEqual([["2nd quarter", "3"], ["3rd quarter", "4"]]);
  });
  it("keeps everything when there is room", () => {
    expect(shortMoments(groups, true, 9)).toEqual(groups);
  });
});

describe("statShares", () => {
  const stat = (away: string, home: string) => ({ label: "x", away, home });
  it("reads plain numbers and percentages", () => {
    expect(statShares(stat("67.5%", "32.5%"))).toEqual({ away: 67.5, home: 32.5 });
    expect(statShares(stat("6", "0"))).toEqual({ away: 6, home: 0 });
  });
  it("draws no bar for made-attempted, times, or nothing at all", () => {
    expect(statShares(stat("12-31", "9-28"))).toBeNull();
    expect(statShares(stat("31:20", "28:40"))).toBeNull();
    expect(statShares(stat("0", "0"))).toBeNull();
    expect(statShares(stat("", "4"))).toBeNull();
  });
});

describe("clipLength", () => {
  it("is minutes and seconds", () => {
    expect(clipLength(73)).toBe("1:13");
    expect(clipLength(9.8)).toBe("0:09");
    expect(clipLength(59.9)).toBe("0:59");
  });
});

describe("hasSummary", () => {
  const empty = {
    game_id: "g",
    periods: [],
    performers: [],
    team_stats: [],
    goals: [],
    plays: [],
    clips: [],
    win_probability: [],
    home_total: null,
    away_total: null,
  } as unknown as GameSummary;
  it("needs something in it", () => {
    expect(hasSummary(null)).toBe(false);
    expect(hasSummary(empty)).toBe(false);
    expect(hasSummary({ ...empty, home_total: 0 })).toBe(true);
    // One point is not a series.
    expect(hasSummary({ ...empty, win_probability: [50] })).toBe(false);
  });
});
