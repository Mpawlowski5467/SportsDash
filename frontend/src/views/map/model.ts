/**
 * What the Map says, worked out from its payload: the code and the tag on a
 * pin, the words in a callout, who a venue is home to, the order of the
 * lists, the units. Pure functions, unit-tested in model.test.ts.
 */
import { teamCode } from "../../components/bs/TeamBlock";
import { haversineKm } from "../../lib/geo";
import { isIndividualSport, sideLabel } from "../../lib/labels";
import { periodLabel } from "../../lib/periodLabel";
import {
  formatShortDate,
  formatTime,
  localDateKey,
  localKeyFromDate,
  weekdayShort,
} from "../../lib/time";
import type {
  Game,
  GameOdds,
  GameSide,
  MapGame,
  MapTeam,
  Weather,
} from "../../types";
import type { Identify } from "../matchup/parts";
import type { MapVenueGroup, TravelInfo } from "./travel";

export type MapMode = "games" | "stadiums";

// ── Venues ──────────────────────────────────────────────────────────────

/**
 * A venue's name and where it is. A followed team's venue often arrives as
 * one string, "Ford Field, Detroit, MI, USA": the first part is the name.
 * Null when nothing says where it is; that is never guessed from the name.
 */
export function venueParts(
  venue: string | null,
  location: string | null = null,
): { title: string; place: string | null } {
  const [title, ...rest] = (venue ?? "").split(",").map((part) => part.trim());
  const place = rest
    .filter((part) => part !== "" && !/^(usa|united states)$/i.test(part))
    .join(", ");
  return { title: title || "Venue", place: location || place || null };
}

/** Two payloads can place one ground a few hundred metres apart. */
const SAME_GROUND_KM = 0.6;

const nameKey = (name: string): string => name.trim().toLowerCase();

function atGround(
  team: MapTeam,
  place: { lat: number; lon: number; venue: string | null },
): boolean {
  return (
    haversineKm(team.lat, team.lon, place.lat, place.lon) < SAME_GROUND_KM ||
    (place.venue !== null &&
      nameKey(venueParts(team.venue).title) === nameKey(venueParts(place.venue).title))
  );
}

/** A competition team is plotted where its next match is, not at home. */
export function isAtHome(team: MapTeam): boolean {
  return team.next_opponent === null;
}

/**
 * The plotted team a venue is home to. An arena can have two: the one
 * hosting the game the panel opens on comes first, then one you follow.
 */
export function homeTeamOf(
  group: MapVenueGroup,
  teams: readonly MapTeam[],
): MapTeam | null {
  const here = teams.filter((team) => isAtHome(team) && atGround(team, group));
  const host = leadGame(group.games)?.home;
  return (
    here.find((team) => host !== undefined && nameKey(team.name) === nameKey(host.name)) ??
    here.find((team) => team.source === "followed") ??
    here[0] ??
    null
  );
}

/** "Home of the Milwaukee Brewers", "Home of Arsenal". */
export function homeLine(team: MapTeam): string {
  if (!isAtHome(team)) return `${team.name} play here next`;
  return team.sport === "soccer"
    ? `Home of ${team.name}`
    : `Home of the ${team.name}`;
}

// ── Games ───────────────────────────────────────────────────────────────

/** The game a pin speaks for: the one being played, else the next one. */
export function leadGame(games: readonly MapGame[]): MapGame | undefined {
  return (
    games.find((game) => game.phase === "in_progress") ??
    games.find((game) => game.phase === "scheduled") ??
    games[0]
  );
}

/**
 * The map's games with the scores the rest of the page shows. The score
 * line and the map read two payloads that refresh apart, and one page must
 * not give one game two scores.
 */
export function withScores(
  games: readonly MapGame[],
  today: readonly Game[] | undefined,
): MapGame[] {
  const byId = new Map((today ?? []).map((game) => [game.id, game]));
  return games.map((game) => {
    const now = byId.get(game.game_id);
    if (now === undefined || now.phase === "scheduled") return game;
    return {
      ...game,
      phase: now.phase,
      period_label: periodLabel(now, "short"),
      home: { ...game.home, score: now.home.score },
      away: { ...game.away, score: now.away.score },
    };
  });
}

/** A schedule game in the shape the panels list, at a ground already known. */
export function asMapGame(
  game: Game,
  team: Pick<MapTeam, "lat" | "lon" | "league_name" | "source">,
): MapGame {
  return {
    game_id: game.id,
    league_id: game.league_id,
    league_name: team.league_name,
    sport: game.sport,
    venue: game.venue,
    lat: team.lat,
    lon: team.lon,
    home: game.home,
    away: game.away,
    start_time: game.start_time,
    phase: game.phase,
    period_label: periodLabel(game, "short"),
    group: null,
    followed: game.followed_team_ids.length > 0,
    source: team.source,
  };
}

/** What a stadium still has on, soonest first. */
export function gamesAtStadium(
  team: MapTeam,
  games: readonly MapGame[],
): MapGame[] {
  return games
    .filter((game) => game.phase !== "final" && atGround(team, game))
    .sort((a, b) => a.start_time.localeCompare(b.start_time));
}

/** A fight's "score" counts rounds, so it is never shown as one. */
export function hasScore(game: MapGame): boolean {
  return (
    game.sport !== "mma" &&
    (game.phase === "in_progress" || game.phase === "final") &&
    game.home.score !== null &&
    game.away.score !== null
  );
}

function shortName(game: MapGame, side: GameSide): string {
  if (!isIndividualSport(game.sport)) return sideLabel(side).toUpperCase();
  return side.name.trim().split(/\s+/).pop() ?? side.name;
}

/** "at" between teams; "vs" between people, who have no home. */
export function joiner(game: MapGame): "at" | "vs" {
  return isIndividualSport(game.sport) ? "vs" : "at";
}

export function matchup(game: MapGame): string {
  return `${game.away.name} ${joiner(game)} ${game.home.name}`;
}

const EVENING = 17;

/** "Tonight", "Tomorrow", "Mon Oct 12", in the viewer's own days. */
export function dayWord(iso: string, now: Date): string {
  const key = localDateKey(iso);
  if (key === localKeyFromDate(now)) {
    return new Date(iso).getHours() >= EVENING ? "Tonight" : "Today";
  }
  const next = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  if (key === localKeyFromDate(next)) return "Tomorrow";
  return `${weekdayShort(iso)} ${formatShortDate(iso)}`;
}

/** "Tonight to Mon Oct 12": the span of a venue's games. */
export function spanWords(games: readonly MapGame[], now: Date): string {
  if (games.length === 0) return "";
  const first = games[0].start_time;
  const last = games[games.length - 1].start_time;
  return localDateKey(first) === localDateKey(last)
    ? dayWord(first, now)
    : `${dayWord(first, now)} to ${weekdayShort(last)} ${formatShortDate(last)}`;
}

export const plural = (count: number, one: string, many = `${one}s`): string =>
  `${count} ${count === 1 ? one : many}`;

// ── Pins ────────────────────────────────────────────────────────────────

export interface PinTag {
  /** `live` the spot, `today` ink, `later` plain. */
  kind: "live" | "today" | "later";
  text: string;
}

/** What a pin draws. */
export interface PinFace {
  code: string;
  color: string | null;
  tag: PinTag | null;
  /** A team in a league you follow, not one of yours: set back. */
  quiet: boolean;
  /** Its team is on the way to an away game. */
  away: boolean;
}

/** Beyond a week a weekday no longer says which day it is. */
const WEEK_MS = 6.5 * 24 * 3600 * 1000;

/** The strip under a pin's code: when, not only that. */
export function whenTag(
  game: Pick<MapGame, "phase" | "start_time">,
  now: Date,
): PinTag {
  if (game.phase === "in_progress") return { kind: "live", text: "Live" };
  if (game.phase === "final") return { kind: "later", text: "Final" };
  if (game.phase !== "scheduled") return { kind: "later", text: "Off" };
  if (localDateKey(game.start_time) === localKeyFromDate(now)) {
    return { kind: "today", text: formatTime(game.start_time) };
  }
  const ahead = new Date(game.start_time).getTime() - now.getTime();
  return {
    kind: "later",
    text:
      ahead > WEEK_MS
        ? formatShortDate(game.start_time)
        : weekdayShort(game.start_time),
  };
}

export function venueFace(
  group: MapVenueGroup,
  identify: Identify,
  now: Date,
): PinFace {
  const game = leadGame(group.games);
  if (game === undefined) {
    return { code: "", color: null, tag: null, quiet: true, away: false };
  }
  const tag = whenTag(game, now);
  // People have no ground: their venue carries the competition's code.
  if (isIndividualSport(game.sport)) {
    const code = teamCode(game.league_name ?? game.league_id);
    return { code, color: null, tag, quiet: false, away: false };
  }
  const host = identify(game.home, game.league_id);
  return {
    code: teamCode(game.home.name, host.abbreviation),
    color: host.color,
    tag,
    quiet: false,
    away: false,
  };
}

export function stadiumFace(team: MapTeam, away: boolean, now: Date): PinFace {
  const mine = team.source === "followed";
  const next = team.next_match_time;
  const today = next !== null && localDateKey(next) === localKeyFromDate(now);
  return {
    code: teamCode(team.name, team.abbreviation),
    color: mine ? team.color : null,
    tag: today ? { kind: "today", text: formatTime(next) } : null,
    quiet: !mine,
    away,
  };
}

/** The callout beside a pin. */
export interface PinNote {
  head: string;
  sub: string;
  /** `score` is set large; `name` is one quiet line. */
  kind: "score" | "name";
}

/** "MIL 2, LAD 1": whoever is ahead first, the home side when level. */
export function scoreWords(game: MapGame): string {
  const home = `${shortName(game, game.home)} ${game.home.score}`;
  const away = `${shortName(game, game.away)} ${game.away.score}`;
  return (game.away.score ?? 0) > (game.home.score ?? 0)
    ? `${away}, ${home}`
    : `${home}, ${away}`;
}

/**
 * A venue's callout. `open` is the one a game in progress keeps, and is
 * null for any other. The selected pin always has one, with the ground's
 * name on it; `short` leaves that name out, for a phone's map.
 */
export function venueNote(
  group: MapVenueGroup,
  form: "open" | "selected" | "short",
  now: Date,
): PinNote | null {
  const game = leadGame(group.games);
  if (game === undefined) return null;
  const live = game.phase === "in_progress";
  if (!live && form === "open") return null;
  const when = live
    ? game.period_label || "Live"
    : `${dayWord(game.start_time, now)}, ${formatTime(game.start_time)}`;
  return {
    kind: "score",
    head: hasScore(game)
      ? scoreWords(game)
      : `${shortName(game, game.away)} ${joiner(game)} ${shortName(game, game.home)}`,
    sub: form === "selected" ? `${venueParts(group.venue).title} · ${when}` : when,
  };
}

// ── Lists ───────────────────────────────────────────────────────────────

/** Live venues first, then by the next start. */
export function sortVenues(groups: readonly MapVenueGroup[]): MapVenueGroup[] {
  const rank = (group: MapVenueGroup) =>
    leadGame(group.games)?.phase === "in_progress" ? 0 : 1;
  const start = (group: MapVenueGroup) => leadGame(group.games)?.start_time ?? "";
  return [...groups].sort(
    (a, b) => rank(a) - rank(b) || start(a).localeCompare(start(b)),
  );
}

/** Your teams first, each part in name order. */
export function sortStadiums(teams: readonly MapTeam[]): MapTeam[] {
  const rank = (team: MapTeam) => (team.source === "followed" ? 0 : 1);
  return [...teams].sort(
    (a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name),
  );
}

/** "LAD favored, 62%", or the moneyline when only that is priced. */
export function favoriteWords(game: MapGame, odds: GameOdds | undefined): string | null {
  if (odds === undefined) return null;
  const { home_win_pct: home, away_win_pct: away } = odds;
  if (home !== null && away !== null) {
    const side = home >= away ? game.home : game.away;
    return `${shortName(game, side)} favored, ${Math.round(Math.max(home, away))}%`;
  }
  const { home_moneyline: hm, away_moneyline: am } = odds;
  if (hm === null && am === null) return null;
  const homeFavored = hm !== null && (am === null || hm <= am);
  const line = (homeFavored ? hm : am) as number;
  const side = homeFavored ? game.home : game.away;
  return `${shortName(game, side)} favored, ${line > 0 ? "+" : ""}${line}`;
}

// ── Travel ──────────────────────────────────────────────────────────────

export type Units = Weather["units"];

/**
 * Miles or kilometres. The server has one setting for units and only the
 * weather carries it; with no weather on the map it is the server's own
 * default.
 */
export function mapUnits(teams: readonly MapTeam[]): Units {
  return teams.find((team) => team.weather !== null)?.weather?.units ?? "metric";
}

export function distance(km: number, units: Units): { value: string; unit: string } {
  const imperial = units === "imperial";
  return {
    value: Math.round(imperial ? km * 0.621371 : km).toLocaleString("en-US"),
    unit: imperial ? "mi" : "km",
  };
}

/** Rounded before it is split, so it can never read "1h 60m". */
export function flightParts(minutes: number): { hours: number; minutes: number } {
  const total = Math.max(0, Math.round(minutes));
  return { hours: Math.floor(total / 60), minutes: total % 60 };
}

/** "same", "+2", "−3" (a real minus sign). */
export function zoneShift(hours: number): string {
  if (hours === 0) return "Same";
  return `${hours > 0 ? "+" : "−"}${Math.abs(hours)}`;
}

/** A team and the away game it is going to, or is at. */
export interface Trip {
  team: MapTeam;
  game: MapGame;
  info: TravelInfo;
}

/**
 * Every trip on the map: your own teams first, those still to travel before
 * those already at the ground they went to, soonest first.
 */
export function listTrips(
  teams: readonly MapTeam[],
  next: ReadonlyMap<string, { game: MapGame; isHome: boolean }>,
  facts: ReadonlyMap<string, TravelInfo>,
): Trip[] {
  const trips: Trip[] = [];
  for (const team of teams) {
    const game = next.get(team.team_id)?.game;
    const info = facts.get(team.team_id);
    if (game !== undefined && info !== undefined) trips.push({ team, game, info });
  }
  const rank = ({ team, game }: Trip) =>
    (team.source === "followed" ? 0 : 2) + (game.phase === "scheduled" ? 0 : 1);
  return trips.sort(
    (a, b) =>
      rank(a) - rank(b) || a.game.start_time.localeCompare(b.game.start_time),
  );
}

/** "High 65°, low 51° · Wind 8 mph · Rain 10%". */
export function weatherLine(weather: Weather): string {
  const parts: string[] = [];
  const degrees = (value: number) => `${Math.round(value)}°`;
  if (weather.high !== null && weather.low !== null) {
    parts.push(`High ${degrees(weather.high)}, low ${degrees(weather.low)}`);
  }
  const speed = weather.units === "imperial" ? "mph" : "km/h";
  parts.push(`Wind ${Math.round(weather.wind_speed)} ${speed}`);
  if (weather.precip_chance !== null) parts.push(`Rain ${weather.precip_chance}%`);
  return parts.join(" · ");
}
