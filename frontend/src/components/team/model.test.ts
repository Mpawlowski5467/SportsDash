import { describe, expect, it } from "vitest";

import type { Game, StandingRow, Standings } from "../../types";
import {
  bareAthleteId,
  opponentOf,
  ownSide,
  resultOf,
  runRecord,
  seasonLine,
} from "./model";

const game = (over: {
  home?: string;
  away?: string;
  homeId?: string | null;
  awayId?: string | null;
  score?: [number | null, number | null];
  followed?: string[];
  sport?: Game["sport"];
}): Game =>
  ({
    sport: over.sport ?? "soccer",
    phase: "final",
    away: { name: over.away ?? "Spain", team_id: over.awayId ?? null, score: over.score?.[0] ?? null },
    home: { name: over.home ?? "Brazil", team_id: over.homeId ?? null, score: over.score?.[1] ?? null },
    followed_team_ids: over.followed ?? [],
    fight_result: null,
  }) as unknown as Game;

describe("ownSide", () => {
  it("goes by name", () => {
    expect(ownSide(game({}), "Brazil")).toBe("home");
    expect(ownSide(game({}), "Spain")).toBe("away");
  });
  it("falls back to the followed side when the name is spelled another way", () => {
    const g = game({ home: "Man City", homeId: "epl-man-city", followed: ["epl-man-city"] });
    expect(ownSide(g, "Manchester City")).toBe("home");
    expect(opponentOf(g, "Manchester City").name).toBe("Spain");
    expect(ownSide(game({}), "Nobody")).toBe("away");
  });
});

describe("resultOf", () => {
  it("reads the score from the team's side, with or without an id", () => {
    const g = game({ score: [1, 2], homeId: "b", followed: ["b"] });
    expect(resultOf(g, "Brazil")).toBe("W");
    expect(resultOf(g, "Spain")).toBe("L");
    expect(resultOf(game({ score: [1, 1] }), "Brazil")).toBe("D");
    expect(resultOf(game({}), "Brazil")).toBeNull();
  });
  it("does not call a fight's level rounds a draw", () => {
    const g = game({ sport: "mma", score: [0, 0], homeId: "b", followed: ["b"] });
    expect(resultOf(g, "Brazil")).toBeNull();
  });
});

describe("runRecord", () => {
  it("is written each sport's way", () => {
    expect(runRecord(["W", "D", "L", "W"], "soccer")).toBe("2–1–1");
    expect(runRecord(["W", "L", "W"], "basketball")).toBe("2–1");
    expect(runRecord(["W", "L", "D"], "football")).toBe("1–1–1");
  });
});

describe("bareAthleteId", () => {
  it("drops the provider's prefix and no other", () => {
    expect(bareAthleteId("espn:4711294")).toBe("4711294");
    expect(bareAthleteId("tsdb:12")).toBe("tsdb:12");
  });
});

describe("seasonLine", () => {
  const row = (over: Partial<StandingRow>) =>
    ({ rank: 1, team_id: null, wins: 23, losses: 8, draws: null, ot_losses: null, points: null, ...over }) as StandingRow;
  const table = (sport: Standings["sport"], rows: StandingRow[]) =>
    ({ league_name: "League", sport, rows }) as Standings;
  const line = (sport: Standings["sport"], rows: StandingRow[]) =>
    seasonLine(table(sport, rows), (entry) => entry.team_name === "Us");

  it("writes a team that is not followed its own sport's way", () => {
    const nba = row({ team_name: "Us", group: "East", subgroup: "Atlantic" });
    expect(line("basketball", [nba])).toEqual({
      record: "23–8",
      span: "this season",
      place: "1st in Atlantic",
      points: null,
    });
    const nhl = row({ team_name: "Us", ot_losses: 4, points: 50 });
    expect(line("hockey", [nhl])).toMatchObject({ record: "23–8–4", points: null });
  });
  it("calls a tournament's group a group, with its points", () => {
    const bra = row({ team_name: "Us", group: "Group C", wins: 2, draws: 1, losses: 0, points: 7 });
    const other = row({ team_name: "Them", group: "Group D" });
    expect(line("soccer", [bra, other])).toEqual({
      record: "2–1–0",
      span: "in the group",
      place: "1st in Group C",
      points: 7,
    });
  });
  it("is null without a table or a row", () => {
    expect(seasonLine(undefined, () => true)).toBeNull();
    expect(line("basketball", [row({ team_name: "Them" })])).toBeNull();
  });
});
