import { describe, expect, it } from "vitest";

import type { CatalogLeague, CatalogTeam } from "../../types";
import { everyGame, leagueGroups, picksLine, sharedNoun } from "./model";
import { EMPTY_SELECTION, toggleFollowAll, toggleLeague, toggleTeam } from "./selection";

const league = (id: string, sport: string, over: Partial<CatalogLeague> = {}) =>
  ({ id, name: id, sport, national: false, entity_noun: "team", ...over }) as CatalogLeague;
const team = (key: string) => ({ provider_key: key, name: key, abbreviation: key }) as CatalogTeam;

describe("leagueGroups", () => {
  it("lists every league once, clubs by sport and nations last", () => {
    const leagues = [
      league("world-cup", "soccer", { national: true }),
      league("epl", "soccer"),
      league("nfl", "football"),
      league("ucl", "soccer"),
    ];
    const groups = leagueGroups(leagues, 1);
    expect(groups.map((group) => group.title)).toEqual(["Football", "Soccer", "National teams"]);
    expect(groups.flatMap((group) => group.leagues)).toHaveLength(leagues.length);
  });

  it("fills each row, bringing a short group forward rather than leaving a hole", () => {
    const groups = leagueGroups(
      [
        league("nfl", "football"),
        league("ncaaf", "football"),
        league("nba", "basketball"),
        league("wnba", "basketball"),
        league("mlb", "baseball"),
        league("nhl", "hockey"),
      ],
      3,
    );
    expect(groups.map((group) => [group.title, group.span])).toEqual([
      ["Football", 2],
      ["Baseball", 1],
      ["Basketball", 2],
      ["Hockey", 1],
    ]);
  });

  it("starts a new row for a group wider than what is left, and never loses one", () => {
    const five = Array.from({ length: 5 }, (_, i) => league(`s${i}`, "soccer"));
    const groups = leagueGroups([league("nfl", "football"), ...five], 3);
    expect(groups.map((group) => [group.title, group.span])).toEqual([
      ["Football", 1],
      ["Soccer", 3],
    ]);
  });

  it("keeps a sport it has never heard of", () => {
    expect(leagueGroups([league("ipl", "cricket")], 3)[0].title).toBe("Cricket");
  });
});

describe("the words for a pick", () => {
  const byId = new Map([
    ["atp", league("atp", "tennis", { entity_noun: "player" })],
    ["wta", league("wta", "tennis", { entity_noun: "player" })],
    ["nba", league("nba", "basketball")],
  ]);
  it("uses the leagues' own noun only when they agree", () => {
    expect(sharedNoun(["atp", "wta"], byId)).toBe("player");
    expect(sharedNoun(["atp", "nba"], byId)).toBe("team");
    expect(sharedNoun([], byId)).toBe("team");
  });
  it("counts picks and whole leagues", () => {
    expect(picksLine(EMPTY_SELECTION, "team")).toBe("");
    let state = toggleTeam(toggleLeague(EMPTY_SELECTION, "nba"), "nba", team("bos"));
    expect(picksLine(state, "team")).toBe("1 team");
    state = toggleFollowAll(toggleTeam(state, "nba", team("den")), "nhl");
    expect(picksLine(state, "team")).toBe("2 teams, 1 whole league");
  });
});

describe("everyGame", () => {
  it("calls a sport's games what the app calls them, and a race a race", () => {
    expect(everyGame("football")).toBe("Every game");
    expect(everyGame("soccer")).toBe("Every match");
    expect(everyGame("racing")).toBe("Every race");
    expect(everyGame("golf")).toBe("Every tournament");
    expect(everyGame(undefined)).toBe("Every game");
  });
});
