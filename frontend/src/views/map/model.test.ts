/**
 * What the Map says about a payload: pin codes and tags, callouts, the panel
 * a venue belongs to, trips and units. TZ is America/New_York (package.json).
 */
import { describe, expect, it } from "vitest";

import type { Game, GameSide, MapGame, MapTeam, Weather } from "../../types";
import type { Identify } from "../matchup/parts";
import {
  dayWord,
  distance,
  favoriteWords,
  flightParts,
  gamesAtStadium,
  homeLine,
  homeTeamOf,
  leadGame,
  listTrips,
  mapUnits,
  scoreWords,
  sortStadiums,
  sortVenues,
  spanWords,
  stadiumFace,
  venueFace,
  venueNote,
  venueParts,
  weatherLine,
  whenTag,
  withScores,
  zoneShift,
} from "./model";
import type { MapVenueGroup, TravelInfo } from "./travel";

/** Sunday evening in New York. */
const NOW = new Date("2026-10-11T22:51:00-04:00");
const asSent: Identify = (side) => ({ color: side.color, abbreviation: side.abbreviation });

const side = (name: string, abbreviation: string, score: number | null = null): GameSide => ({
  team_id: null, name, abbreviation, logo_url: null, color: null, score,
});
const makeGame = (overrides: Partial<MapGame> = {}): MapGame => ({
  game_id: "g1",
  league_id: "mlb",
  league_name: "MLB",
  sport: "baseball",
  venue: "American Family Field",
  lat: 43.028,
  lon: -87.971,
  home: side("Milwaukee Brewers", "MIL"),
  away: side("Los Angeles Dodgers", "LAD"),
  start_time: "2026-10-13T00:00:00Z",
  phase: "scheduled",
  period_label: "",
  group: null,
  followed: true,
  source: "followed",
  ...overrides,
});
const makeTeam = (overrides: Partial<MapTeam> = {}): MapTeam => ({
  team_id: "mil",
  name: "Milwaukee Brewers",
  abbreviation: "MIL",
  league_id: "mlb",
  league_name: "MLB",
  sport: "baseball",
  color: "#12284b",
  logo_url: null,
  venue: "American Family Field, Milwaukee, Wisconsin",
  lat: 43.0282,
  lon: -87.9712,
  capacity: null,
  opened: null,
  image_url: null,
  location: null,
  surface: null,
  description: null,
  description_source: null,
  venue_description: null,
  founded_year: null,
  next_opponent: null,
  next_match_time: null,
  group: null,
  source: "followed",
  weather: null,
  ...overrides,
});
const makeGroup = (games: MapGame[], overrides: Partial<MapVenueGroup> = {}): MapVenueGroup => ({
  key: "43.0280,-87.9710",
  venue: "American Family Field",
  lat: 43.028,
  lon: -87.971,
  games,
  source: "followed",
  ...overrides,
});
const live = makeGame({
  game_id: "live",
  phase: "in_progress",
  period_label: "Mid 8th",
  start_time: "2026-10-12T00:10:00Z",
  home: side("Milwaukee Brewers", "MIL", 2),
  away: side("Los Angeles Dodgers", "LAD", 1),
});

describe("venueParts", () => {
  it("splits the name from the place and drops the country", () => {
    expect(venueParts("Ford Field, Detroit, MI, USA")).toEqual({
      title: "Ford Field", place: "Detroit, MI",
    });
  });
  it("prefers the location the payload states", () => {
    expect(venueParts("Emirates Stadium", "London").place).toBe("London");
  });
  it("never guesses a place", () => {
    expect(venueParts("Emirates Stadium").place).toBeNull();
    expect(venueParts(null)).toEqual({ title: "Venue", place: null });
  });
});

describe("leadGame", () => {
  it("is the game being played, wherever it is in the list", () => {
    expect(leadGame([makeGame(), live])).toBe(live);
  });
  it("skips a finished game for the next one", () => {
    const next = makeGame({ game_id: "next" });
    expect(leadGame([makeGame({ phase: "final" }), next])).toBe(next);
  });
  it("is nothing at an empty venue", () => {
    expect(leadGame([])).toBeUndefined();
  });
});

describe("whenTag", () => {
  const at = (start_time: string, phase: MapGame["phase"] = "scheduled") =>
    whenTag({ start_time, phase }, NOW);
  it("says live, a time today, a weekday this week, then a date", () => {
    expect(at("2026-10-12T00:10:00Z", "in_progress")).toEqual({ kind: "live", text: "Live" });
    expect(at("2026-10-12T03:10:00Z").kind).toBe("today");
    expect(at("2026-10-12T03:10:00Z").text).toMatch(/^11:10/);
    expect(at("2026-10-14T23:30:00Z")).toEqual({ kind: "later", text: "Wed" });
    expect(at("2026-10-18T23:30:00Z").text).toMatch(/Oct 18/);
  });
  it("counts days on the viewer's calendar, not UTC's", () => {
    // 02:00Z on the 13th is still Monday evening in New York.
    expect(at("2026-10-13T02:00:00Z").text).toBe("Mon");
  });
  it("does not promise a start for a game that is over or off", () => {
    expect(at("2026-10-12T00:10:00Z", "final").text).toBe("Final");
    expect(at("2026-10-12T00:10:00Z", "postponed").text).toBe("Off");
  });
});

describe("dayWord and spanWords", () => {
  it("names today, tonight and tomorrow", () => {
    expect(dayWord("2026-10-11T17:00:00Z", NOW)).toBe("Today");
    expect(dayWord("2026-10-12T00:10:00Z", NOW)).toBe("Tonight");
    expect(dayWord("2026-10-12T20:00:00Z", NOW)).toBe("Tomorrow");
  });
  it("spans the first game to the last", () => {
    expect(spanWords([live, makeGame()], NOW)).toBe("Tonight to Mon Oct 12");
    expect(spanWords([live], NOW)).toBe("Tonight");
    expect(spanWords([], NOW)).toBe("");
  });
});

describe("withScores", () => {
  const today = {
    id: "live", league_id: "mlb", sport: "baseball",
    home: side("Milwaukee Brewers", "MIL", 5), away: side("Los Angeles Dodgers", "LAD", 1),
    start_time: live.start_time, venue: null, series: null, fight_result: null,
    broadcasts: [], phase: "in_progress", period: 8, period_label: "Bottom 8th",
    clock: null, is_intermission: false, followed_team_ids: [],
  } satisfies Game;
  it("takes the score the rest of the page shows", () => {
    expect(withScores([live], [today])[0].home.score).toBe(5);
  });
  it("leaves a game alone that Today has not started or does not have", () => {
    expect(withScores([live], [{ ...today, phase: "scheduled" }])[0]).toBe(live);
    expect(withScores([live], undefined)[0]).toBe(live);
  });
});

describe("pins", () => {
  it("carry the home side's code and when it plays", () => {
    expect(venueFace(makeGroup([live]), asSent, NOW)).toMatchObject({
      code: "MIL", tag: { kind: "live" }, quiet: false,
    });
  });
  it("carry the competition's code when people, not clubs, play there", () => {
    const fight = makeGame({
      sport: "mma", league_id: "ufc", league_name: "UFC",
      home: side("Ana Reyes", "A. Reyes"), away: side("Bea Holt", "B. Holt"),
    });
    expect(venueFace(makeGroup([fight]), asSent, NOW)).toMatchObject({ code: "UFC", color: null });
  });
  it("set back a team that is not yours, without its colour", () => {
    expect(stadiumFace(makeTeam(), false, NOW)).toMatchObject({ quiet: false, color: "#12284b" });
    expect(stadiumFace(makeTeam({ source: "competition" }), false, NOW)).toMatchObject({
      quiet: true, color: null,
    });
  });
  it("tag a stadium only on a day it is used", () => {
    expect(stadiumFace(makeTeam(), true, NOW)).toMatchObject({ tag: null, away: true });
    expect(
      stadiumFace(makeTeam({ next_match_time: "2026-10-12T03:00:00Z" }), false, NOW).tag?.kind,
    ).toBe("today");
  });
});

describe("callouts", () => {
  it("put whoever leads first, the home side when level", () => {
    expect(scoreWords(live)).toBe("MIL 2, LAD 1");
    expect(scoreWords({ ...live, away: side("Los Angeles Dodgers", "LAD", 6) })).toBe("LAD 6, MIL 2");
    expect(scoreWords({ ...live, away: side("Los Angeles Dodgers", "LAD", 2) })).toBe("MIL 2, LAD 2");
  });
  it("stay open for a game in progress only", () => {
    expect(venueNote(makeGroup([live]), "open", NOW)).toMatchObject({ head: "MIL 2, LAD 1", sub: "Mid 8th" });
    expect(venueNote(makeGroup([makeGame()]), "open", NOW)).toBeNull();
  });
  it("name the ground on the selected pin, except on a phone", () => {
    const group = makeGroup([live]);
    expect(venueNote(group, "selected", NOW)?.sub).toBe("American Family Field · Mid 8th");
    expect(venueNote(group, "short", NOW)?.sub).toBe("Mid 8th");
  });
  it("say who plays before there is a score", () => {
    expect(venueNote(makeGroup([makeGame()]), "selected", NOW)?.head).toBe("LAD at MIL");
  });
  it("never show a fight's rounds as a score", () => {
    const fight = { ...live, sport: "mma" as const };
    expect(venueNote(makeGroup([fight]), "open", NOW)?.head).not.toMatch(/\d/);
  });
});

describe("homeTeamOf", () => {
  const rangers = makeTeam({ team_id: "nyr", name: "New York Rangers", source: "competition" });
  const knicks = makeTeam({ team_id: "nyk", name: "New York Knicks" });
  it("finds the club by the ground, a few hundred metres apart", () => {
    expect(homeTeamOf(makeGroup([live]), [makeTeam()])?.team_id).toBe("mil");
  });
  it("prefers the host of the game shown, then your own team", () => {
    const hosts = [makeGame({ home: side("New York Rangers", "NYR") })];
    expect(homeTeamOf(makeGroup(hosts), [knicks, rangers])?.team_id).toBe("nyr");
    expect(homeTeamOf(makeGroup([live]), [rangers, knicks])?.team_id).toBe("nyk");
  });
  it("is nobody at a neutral ground", () => {
    expect(homeTeamOf(makeGroup([live], { lat: 0, lon: 0, venue: "Neutral Park" }), [makeTeam()])).toBeNull();
    // Plotted at its next match, which is not where it lives.
    expect(homeTeamOf(makeGroup([live]), [makeTeam({ next_opponent: "Ghana" })])).toBeNull();
  });
  it("reads as a sentence for clubs with and without an article", () => {
    expect(homeLine(makeTeam())).toBe("Home of the Milwaukee Brewers");
    expect(homeLine(makeTeam({ name: "Arsenal", sport: "soccer" }))).toBe("Home of Arsenal");
  });
});

describe("lists", () => {
  it("put live venues first, then the next start", () => {
    const later = makeGroup([makeGame({ start_time: "2026-10-15T00:00:00Z" })], { key: "later" });
    const soon = makeGroup([makeGame()], { key: "soon" });
    const now = makeGroup([live], { key: "now" });
    expect(sortVenues([later, soon, now]).map((group) => group.key)).toEqual(["now", "soon", "later"]);
  });
  it("put your stadiums first, by name", () => {
    const names = sortStadiums([
      makeTeam({ name: "Ajax", source: "competition" }), makeTeam({ name: "Zed" }), makeTeam({ name: "Bay" }),
    ]).map((team) => team.name);
    expect(names).toEqual(["Bay", "Zed", "Ajax"]);
  });
  it("list what a stadium still has on", () => {
    const over = makeGame({ game_id: "over", phase: "final" });
    const elsewhere = makeGame({ game_id: "far", lat: 34, lon: -118, venue: "Dodger Stadium" });
    const ids = gamesAtStadium(makeTeam(), [over, elsewhere, makeGame(), live]).map((game) => game.game_id);
    expect(ids).toEqual(["live", "g1"]);
  });
});

describe("favoriteWords", () => {
  const odds = {
    provider: null, details: null, home_moneyline: null, away_moneyline: null,
    spread: null, over_under: null, home_win_pct: null, away_win_pct: null,
  };
  it("reads the chance first, the line when only that is priced", () => {
    expect(favoriteWords(live, { ...odds, home_win_pct: 38.4, away_win_pct: 61.6 })).toBe("LAD favored, 62%");
    expect(favoriteWords(live, { ...odds, home_moneyline: -150, away_moneyline: 130 })).toBe("MIL favored, -150");
    expect(favoriteWords(live, { ...odds, away_moneyline: 105 })).toBe("LAD favored, +105");
  });
  it("says nothing without a price", () => {
    expect(favoriteWords(live, undefined)).toBeNull();
    expect(favoriteWords(live, odds)).toBeNull();
  });
});

describe("travel", () => {
  const weather: Weather = {
    temperature: 62, condition: "Clear sky", code: 0, wind_speed: 4.4, units: "imperial",
    high: 84.2, low: 61, precip_chance: 6,
  };
  it("uses the server's units, and metric when nothing says", () => {
    expect(mapUnits([makeTeam(), makeTeam({ weather })])).toBe("imperial");
    expect(mapUnits([makeTeam()])).toBe("metric");
    expect(distance(3548.6, "imperial")).toEqual({ value: "2,205", unit: "mi" });
    expect(distance(3548.6, "metric")).toEqual({ value: "3,549", unit: "km" });
  });
  it("never reads as sixty minutes", () => {
    expect(flightParts(119.7)).toEqual({ hours: 2, minutes: 0 });
    expect(flightParts(306)).toEqual({ hours: 5, minutes: 6 });
  });
  it("signs a change of time zone", () => {
    expect([zoneShift(-3), zoneShift(0), zoneShift(2)]).toEqual(["−3", "Same", "+2"]);
  });
  it("offers your own trips first, those still ahead before those under way", () => {
    const info = {} as TravelInfo;
    const teams = [
      makeTeam({ team_id: "other", source: "competition" }),
      makeTeam({ team_id: "there" }),
      makeTeam({ team_id: "ahead" }),
      makeTeam({ team_id: "home" }),
    ];
    const next = new Map([
      ["other", { game: makeGame(), isHome: false }],
      ["there", { game: live, isHome: false }],
      ["ahead", { game: makeGame(), isHome: false }],
      ["home", { game: makeGame(), isHome: true }],
    ]);
    // Only an away game has travel facts.
    const facts = new Map([["other", info], ["there", info], ["ahead", info]]);
    expect(listTrips(teams, next, facts).map((trip) => trip.team.team_id)).toEqual(["ahead", "there", "other"]);
  });
  it("leaves out weather it was not given", () => {
    expect(weatherLine(weather)).toBe("High 84°, low 61° · Wind 4 mph · Rain 6%");
    expect(weatherLine({ ...weather, high: null, precip_chance: null, units: "metric" })).toBe("Wind 4 km/h");
  });
});
