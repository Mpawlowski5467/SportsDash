import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import type { FeatureCollection, LineString } from "geojson";

import { SectionHead, teamCode } from "../components/bs";
import GameDetailModal from "../components/GameDetailModal";
import { useMapFocus } from "../components/MapFocusContext";
import { useTopmostEsc } from "../components/modalChrome";
import { useIsActiveTab } from "../components/NavigateContext";
import StaleBanner from "../components/StaleBanner";
import {
  useCloseTeamDetail,
  useOpenNation,
  useOpenTeam,
} from "../components/TeamDetailPanel";
import { useTheme } from "../components/ThemeProvider";
import { useMap, useSchedule, useTeams, useToday } from "../hooks";
import { hasCoords, haversineKm } from "../lib/geo";
import { localDayOffset, localKeyFromDate } from "../lib/time";
import { usePrefersReducedMotion } from "../lib/usePrefersReducedMotion";
import type { Game, GameSide, MapTeam } from "../types";
import {
  ATLAS_COLORS,
  FIRST_LABEL_LAYER,
  atlasFontsLoaded,
  atlasFontsReady,
  atlasLook,
  atlasStyle,
  paintAtlas,
  showAtlasNames,
} from "./map/atlas";
import {
  readBasemap,
  setSatelliteImagery,
  writeBasemap,
  type BasemapId,
} from "./map/basemap";
import { FLIGHT_ARC, FlightCinematic } from "./map/cinematic";
import {
  clusterIndex,
  clustersInView,
  countSpec,
  openCount,
  openMembers,
} from "./map/clusters";
import {
  BasemapChoice,
  Legend,
  MapFilters,
  MapHeader,
  MapMessage,
  ZoomStack,
  type GeoState,
  type Tally,
} from "./map/Controls";
import { FanCrowd } from "./map/fans";
import { teamMarkerLabel, venueMarkerLabel } from "./map/labels";
import {
  createRoutePlaneElement,
  createTooltipElement,
  createVenueTooltipElement,
  pinSize,
} from "./map/markers";
import {
  asMapGame,
  distance,
  gamesAtStadium,
  homeTeamOf,
  leadGame,
  listTrips,
  mapUnits,
  plural,
  stadiumFace,
  venueFace,
  venueNote,
  venueParts,
  withScores,
  type MapMode,
  type Trip,
} from "./map/model";
import { screenHeading } from "./map/motion";
import { CameraOrbit } from "./map/orbit";
import type { PanelKit } from "./map/parts";
import { PinLayer, faceSpec, type AwaySpec, type PinSpec, type Scene } from "./map/pinLayer";
import { frameAll, type Box } from "./map/place";
import StadiumPanel from "./map/StadiumPanel";
import { STREET_PITCH, followTilt, pitchAt } from "./map/tilt";
import {
  DEFAULT_COLOR,
  buildLiveTeams,
  buildNextGames,
  buildTravelArcs,
  buildTravelInfo,
  findFollowedTeamForSide,
  groupGamesByVenue,
  isToday,
  teamNameKey,
  type MapVenueGroup,
} from "./map/travel";
import TravelPanel from "./map/TravelPanel";
import { useMapIdentify } from "./map/useIdentify";
import VenueList from "./map/VenueList";
import VenuePanel from "./map/VenuePanel";
import "./map/map.css";

/** Where a fly-in lands: street level, leaning back so the stadium stands. */
const STADIUM_CAMERA = { zoom: 15.5, pitch: STREET_PITCH, bearing: -10 };

/**
 * "Tour my teams" pacing. Each stop flies in, slowly orbits ("hovers")
 * around the stadium, then opens that team's page: a relaxed 12s kiosk
 * cadence. All offsets are relative to the start of each stop and must stay
 * ordered < TOUR_STOP_MS.
 */
const TOUR_STOP_MS = 12000; // total dwell on each team before the next
const TOUR_FLY_MS = 3000; // fly-in animation
const TOUR_HOVER_AT = 3200; // orbit begins (just after arrival)
const TOUR_HOVER_MS = 3800; // orbit duration
const TOUR_PAGE_AT = 7200; // the team page opens
const TOUR_PAGE_CLOSE_AT = 11400; // page closes, before the next fly-in
const TOUR_ORBIT_FROM = -28; // fly-in bearing
const TOUR_ORBIT_TO = 28; // orbit sweeps to this bearing

/** Default day-window for the "Upcoming games" mode (matches the backend). */
const DEFAULT_DAYS = 3;
// Stadiums looks this far ahead for each team's next away game, so the
// routes and planes have something to draw even off-window.
const STADIUMS_TRAVEL_DAYS = 21;
/**
 * How often the travel facts re-read the clock. `inTransit` is a purely
 * time-based predicate (a 48h window), so it has to be able to flip while
 * the payload behind it is unchanged, and so does "Tonight". A minute is far
 * finer than either needs, and costs one comparison a minute.
 */
const CLOCK_TICK_MS = 60_000;

/** Framing every pin stops here, so a few pins in one city keep their city. */
const FIT_MAX_ZOOM = 12;
/** A map narrower than this takes the phone's smaller pins and key. */
const COMPACT_REM = 34;
/** Pins are laid out again each time a zoom has moved this far. */
const LAYOUT_ZOOM_STEP = 0.5;
/** Where along a route its label hangs. */
const ROUTE_LABEL_AT = 0.4;

/** A selected pin, which decides the panel beside the map. */
type Selection =
  | { kind: "team"; team: MapTeam }
  | { kind: "venue"; venue: MapVenueGroup };

const selectionId = (selection: Selection): string =>
  selection.kind === "team"
    ? `team:${selection.team.team_id}`
    : `venue:${selection.venue.key}`;

const ARCS = "sd-travel-arcs";

function clockTick(): number {
  return Math.floor(Date.now() / CLOCK_TICK_MS);
}

/**
 * The minute as state, advanced by a timer rather than read during render:
 * a render-derived one can only move when something else renders the view,
 * so on a map nobody is touching it never would. Parked while the view is
 * hidden.
 */
function useMinute(enabled: boolean): number {
  const [tick, setTick] = useState(clockTick);
  useEffect(() => {
    if (!enabled) return;
    // Re-read on enable: the clock ran on while the timer was off.
    setTick(clockTick());
    const id = window.setInterval(() => setTick(clockTick()), CLOCK_TICK_MS);
    return () => window.clearInterval(id);
  }, [enabled]);
  return tick;
}

/** An overlay control's box in the frame, for the pins to keep clear of. */
function boxOf(el: HTMLElement | null): Box[] {
  if (el === null) return [];
  const { offsetLeft: left, offsetTop: top } = el;
  return [{ left, top, right: left + el.offsetWidth, bottom: top + el.offsetHeight }];
}

export default function MapView() {
  const active = useIsActiveTab("map");
  const minute = useMinute(active);
  const reducedMotion = usePrefersReducedMotion();
  const [mode, setMode] = useState<MapMode>("games");
  const [days, setDays] = useState<number>(DEFAULT_DAYS);
  const [touring, setTouring] = useState(false);
  const [geoState, setGeoState] = useState<GeoState>("idle");

  // ── Data ────────────────────────────────────────────────────────────

  // Stadiums only uses `games` to find each team's next away game, so it
  // looks further ahead than the window chosen for the games.
  const effectiveDays =
    mode === "stadiums" ? Math.max(days, STADIUMS_TRAVEL_DAYS) : days;
  const mapQuery = useMap(effectiveDays);
  const teamsQuery = useTeams();
  const todayQuery = useToday();
  const followedTeams = teamsQuery.data?.teams;
  const leagues = teamsQuery.data?.leagues;
  const todayGames = todayQuery.data?.games;

  // `hasCoords` as well: a mid-geocode null/NaN must never reach
  // `setLngLat`, which throws on it.
  const teams = useMemo(
    () => (mapQuery.data?.teams ?? []).filter(hasCoords),
    [mapQuery.data],
  );
  const games = useMemo(
    () => withScores((mapQuery.data?.games ?? []).filter(hasCoords), todayGames),
    [mapQuery.data, todayGames],
  );

  // The day, not the instant: what is drawn says "Tonight" and "Tue", and
  // must not be redrawn every minute for it.
  const dayKey = localKeyFromDate(new Date());
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const now = useMemo(() => new Date(), [dayKey]);

  // ── What is shown (shared across both modes) ────────────────────────

  const [followedHidden, setFollowedHidden] = useState(false);
  const [hiddenComps, setHiddenComps] = useState<ReadonlySet<string>>(() => new Set());
  const [activeGroup, setActiveGroup] = useState<string | null>(null);
  const passesFilters = useCallback(
    (item: { source: string; league_id: string; group: string | null }) => {
      if (item.source === "followed") return !followedHidden;
      if (hiddenComps.has(item.league_id)) return false;
      return activeGroup === null || item.group === activeGroup;
    },
    [followedHidden, hiddenComps, activeGroup],
  );
  const visibleTeams = useMemo(() => teams.filter(passesFilters), [teams, passesFilters]);
  const visibleGames = useMemo(() => games.filter(passesFilters), [games, passesFilters]);

  const leagueName = useCallback(
    (item: { league_id: string; league_name: string | null }): string =>
      item.league_name ??
      leagues?.find((league) => league.id === item.league_id)?.name ??
      item.league_id,
    [leagues],
  );
  const sources = useMemo(() => {
    const items = mode === "games" ? games : teams;
    const competitions = new Map<string, string>();
    const groups = new Set<string>();
    for (const item of items) {
      if (item.source !== "competition") continue;
      competitions.set(item.league_id, leagueName(item));
      if (item.group) groups.add(item.group);
    }
    return {
      mine: items.some((item) => item.source === "followed"),
      competitions: [...competitions].map(([id, name]) => ({ id, name })),
      groups: [...groups].sort(),
    };
  }, [mode, games, teams, leagueName]);

  const venueGroups = useMemo(
    () => (mode === "games" ? groupGamesByVenue(visibleGames) : []),
    [mode, visibleGames],
  );

  const identify = useMapIdentify({
    games, teams, followed: followedTeams, leagues, today: todayGames,
  });
  const follows = useMemo(() => {
    const ids = new Set((followedTeams ?? []).map((team) => team.id));
    const names = new Set((followedTeams ?? []).map((team) => teamNameKey(team.name)));
    return (side: GameSide) =>
      (side.team_id !== null && ids.has(side.team_id)) || names.has(teamNameKey(side.name));
  }, [followedTeams]);
  const kit = useMemo<PanelKit>(
    () => ({ identify, follows, now, leagueName }),
    [identify, follows, now, leagueName],
  );

  // ── Travel ──────────────────────────────────────────────────────────

  // Among the games only your own teams' trips are drawn; Stadiums draws
  // every plotted team's.
  const travellers = useMemo(
    () =>
      mode === "games"
        ? visibleTeams.filter((team) => team.source === "followed")
        : visibleTeams,
    [mode, visibleTeams],
  );
  const nextByTeam = useMemo(() => buildNextGames(teams, games), [teams, games]);

  // A content signature of the travel inputs. The 30s refetch hands back
  // fresh arrays even when nothing in them changed; keying what is derived
  // on this keeps its identity across polls, so the planes do not start
  // over every 30 seconds.
  const travelSig = useMemo(
    () =>
      travellers
        .map((team) => {
          const next = nextByTeam.get(team.team_id);
          if (next === undefined) return team.team_id;
          const { game, isHome } = next;
          const at = `${game.lat.toFixed(3)},${game.lon.toFixed(3)}`;
          return (
            `${team.team_id}@${team.lat.toFixed(3)},${team.lon.toFixed(3)}#` +
            `${isHome ? "H" : "A"}:${game.game_id}:${game.phase}:${game.start_time}:${at}`
          );
        })
        .sort()
        .join("|"),
    [travellers, nextByTeam],
  );
  const travelArcs = useMemo(
    () => buildTravelArcs(travellers, nextByTeam),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [travelSig],
  );
  const travelByTeam = useMemo(
    () => buildTravelInfo(travellers, nextByTeam, Date.now()),
    // travelSig is the content of both; the minute is the clock that
    // `inTransit` is read against.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [travelSig, minute],
  );
  const trips = useMemo(
    () => listTrips(travellers, nextByTeam, travelByTeam),
    [travellers, nextByTeam, travelByTeam],
  );
  // Which pins wear the plane, as content rather than the Map above: that
  // gets a fresh identity every minute, and the pins must not.
  const inTransitSig = [...travelByTeam]
    .filter(([, info]) => info.inTransit)
    .map(([id]) => id)
    .sort()
    .join("|");
  const inTransitIds = useMemo(
    () => new Set(inTransitSig === "" ? [] : inTransitSig.split("|")),
    [inTransitSig],
  );
  // Teams with a game live or today: going to one's ground brings its fans.
  const liveTeams = useMemo(() => buildLiveTeams(teams, games), [teams, games]);

  // ── Selection ───────────────────────────────────────────────────────

  const [selected, setSelected] = useState<Selection | null>(null);
  const [tripTeam, setTripTeam] = useState<string | null>(null);
  const [openGameId, setOpenGameId] = useState<string | null>(null);
  // Switching modes closes the panel (its pin no longer exists).
  useEffect(() => {
    setSelected(null);
  }, [mode]);
  // The panel shows the CURRENT payload for the selected pin, not the one it
  // was picked from. A selection that has left the payload (its last game
  // went final, or a filter hid it) keeps what it had rather than emptying
  // the panel mid-read.
  const shown = useMemo<Selection | null>(() => {
    if (selected === null) return null;
    if (selected.kind === "venue") {
      const venue = venueGroups.find((group) => group.key === selected.venue.key);
      return venue === undefined ? selected : { kind: "venue", venue };
    }
    const team = visibleTeams.find((item) => item.team_id === selected.team.team_id);
    return team === undefined ? selected : { kind: "team", team };
  }, [selected, venueGroups, visibleTeams]);
  const selectedId = selected === null ? null : selectionId(selected);

  // A stadium's panel shows its own team's trip; otherwise the reader picks.
  const offered = useMemo(
    () =>
      selected?.kind === "team"
        ? trips.filter((trip) => trip.team.team_id === selected.team.team_id)
        : trips,
    [selected, trips],
  );
  const trip = offered.find((item) => item.team.team_id === tripTeam) ?? offered[0] ?? null;
  const units = mapUnits(teams);

  // Every match at a competition's ground, played or not: the map's own
  // window is too short to hold a tournament.
  const scheduleQuery = useSchedule(localDayOffset(-21), localDayOffset(60));
  const matchesByVenue = useMemo(() => {
    const competitions = new Set(
      teams.filter((team) => team.source === "competition").map((team) => team.league_id),
    );
    const byVenue: Record<string, Game[]> = {};
    for (const game of scheduleQuery.data ?? []) {
      if (!game.venue || !competitions.has(game.league_id)) continue;
      (byVenue[game.venue] ??= []).push(game);
    }
    for (const list of Object.values(byVenue)) {
      list.sort((a, b) => a.start_time.localeCompare(b.start_time));
    }
    return byVenue;
  }, [scheduleQuery.data, teams]);
  const stadiumGames = useMemo(() => {
    if (shown?.kind !== "team") return [];
    const { team } = shown;
    const matches = team.source === "competition" ? matchesByVenue[team.venue ?? ""] : undefined;
    return matches === undefined
      ? gamesAtStadium(team, games)
      : matches.map((game) => asMapGame(game, team));
  }, [shown, matchesByVenue, games]);

  // ── The frame ───────────────────────────────────────────────────────

  const frameRef = useRef<HTMLDivElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const zoomRef = useRef<HTMLDivElement | null>(null);
  const legendRef = useRef<HTMLDivElement | null>(null);
  const colsRef = useRef<HTMLDivElement | null>(null);
  const panelRef = useRef<HTMLElement | null>(null);
  // Pins are laid out in px and drawn in rem, which the kiosk scale moves.
  const [stage, setStage] = useState({ rem: 16, compact: false });
  const { rem, compact } = stage;
  useLayoutEffect(() => {
    const frame = frameRef.current;
    if (frame === null) return;
    const measure = () => {
      if (frame.clientWidth === 0) return; // the view is hidden
      const root = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      const narrow = frame.clientWidth < COMPACT_REM * root;
      setStage((was) =>
        was.rem === root && was.compact === narrow ? was : { rem: root, compact: narrow },
      );
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(frame);
    return () => observer.disconnect();
  }, []);

  const [basemap, setBasemap] = useState<BasemapId>(readBasemap);
  const { theme } = useTheme();
  const look = atlasLook(theme, basemap);

  // ── Pins ────────────────────────────────────────────────────────────

  // The handlers a pin keeps for its whole life read the latest through this.
  const pickRef = useRef<(selection: Selection, from: "map" | "list") => void>(() => {});
  const pins = useMemo<PinSpec[]>(() => {
    if (mode === "games") {
      return venueGroups.map((venue) => {
        const face = venueFace(venue, identify, now);
        const label = venueMarkerLabel(venue, now);
        return {
          id: `venue:${venue.key}`,
          lat: venue.lat,
          lon: venue.lon,
          label,
          sig: `${label}|${JSON.stringify(venue)}`,
          followed: venue.source === "followed",
          count: 1,
          ...faceSpec(face, compact, pinSize(face, compact, rem)),
          tip: () => createVenueTooltipElement(venue),
          note: compact ? null : venueNote(venue, "open", now),
          selectedNote: venueNote(venue, compact ? "short" : "selected", now),
          onPick: () => pickRef.current({ kind: "venue", venue }, "map"),
        };
      });
    }
    return visibleTeams.map((team) => {
      const away = inTransitIds.has(team.team_id);
      const face = stadiumFace(team, away, now);
      const label = teamMarkerLabel(team, isToday(team.next_match_time), away);
      return {
        id: `team:${team.team_id}`,
        lat: team.lat,
        lon: team.lon,
        label,
        sig: `${label}|${JSON.stringify(team)}`,
        followed: team.source === "followed",
        count: 1,
        ...faceSpec(face, compact, pinSize(face, compact, rem)),
        tip: () => createTooltipElement(team),
        note: null,
        selectedNote: {
          kind: "name",
          head: venueParts(team.venue).title,
          sub: compact ? "" : team.name,
        },
        onPick: () => pickRef.current({ kind: "team", team }, "map"),
      };
    });
  }, [mode, venueGroups, visibleTeams, inTransitIds, identify, now, compact, rem]);
  const pinIndex = useMemo(() => clusterIndex(pins), [pins]);
  const pinById = useMemo(() => new Map(pins.map((pin) => [pin.id, pin])), [pins]);

  // Where your team lives while it is away, unless that ground has a pin.
  const aways = useMemo<AwaySpec[]>(() => {
    if (mode !== "games") return [];
    return trips
      .filter(
        ({ team }) =>
          !venueGroups.some(
            (venue) => haversineKm(venue.lat, venue.lon, team.lat, team.lon) < 1,
          ),
      )
      .map(({ team, info }) => {
        const venue = venueParts(info.destVenue).title;
        return {
          id: team.team_id,
          lat: team.lat,
          lon: team.lon,
          code: teamCode(team.name, team.abbreviation),
          color: team.color,
          team: team.name,
          venue,
          label: `${team.name}, away at ${venue}. Show the trip`,
          onPick: () => setTripTeam(team.team_id),
        };
      });
  }, [mode, trips, venueGroups]);

  // The label on the route the travel panel is about.
  const route = useMemo<Scene["route"]>(() => {
    if (mode !== "games" || compact || trip === null) return null;
    const line = travelArcs.features.find(
      (feature) => feature.properties?.team_id === trip.team.team_id,
    )?.geometry.coordinates;
    if (line === undefined) return null;
    const [lon, lat] = line[Math.round((line.length - 1) * ROUTE_LABEL_AT)];
    const { value, unit } = distance(trip.info.distanceKm, units);
    return {
      lat,
      lon,
      note: {
        kind: "name",
        head: `${teamCode(trip.team.name, trip.team.abbreviation)} to ${venueParts(trip.info.destVenue).title}`,
        sub: `${value} ${unit}`,
      },
    };
  }, [mode, compact, trip, travelArcs, units]);

  // ── The live map ────────────────────────────────────────────────────

  const mapRef = useRef<maplibregl.Map | null>(null);
  const layerRef = useRef<PinLayer | null>(null);
  const cinematicRef = useRef<FlightCinematic | null>(null);
  // The slow orbit after a fly-in lands (and after the flight's dive).
  const orbitRef = useRef<CameraOrbit | null>(null);
  const crowdRef = useRef<FanCrowd | null>(null);
  const tourTimersRef = useRef<number[]>([]);
  // False while the view is mounted but hidden, so crowds and planes park
  // instead of animating for nobody.
  const mapVisibleRef = useRef(true);

  const openTeam = useOpenTeam();
  const openNation = useOpenNation();
  const closeTeamDetail = useCloseTeamDetail();

  const cancelCinematic = useCallback((): void => {
    cinematicRef.current?.stop();
    orbitRef.current?.stop();
  }, []);
  const stopCelebrate = useCallback((): void => {
    crowdRef.current?.stop();
    crowdRef.current = null;
  }, []);
  const stopTour = useCallback((): void => {
    if (tourTimersRef.current.length === 0) return;
    tourTimersRef.current.forEach((id) => window.clearTimeout(id));
    tourTimersRef.current = [];
    closeTeamDetail(); // drop any team page the tour had opened
    setTouring(false);
  }, [closeTeamDetail]);
  /** Every show gives the camera up before something else moves it. */
  const takeCamera = useCallback((): void => {
    stopTour();
    cancelCinematic();
    stopCelebrate();
  }, [stopTour, cancelCinematic, stopCelebrate]);

  /** Draw the pins for the camera as it stands. */
  const drawPins = (): void => {
    const map = mapRef.current;
    const layer = layerRef.current;
    if (map === null || layer === null) return;
    const inView =
      pinIndex === null
        ? pins
        : clustersInView(map, pinIndex, pinById, {
            mode,
            rem,
            open: (center, zoom) => {
              takeCamera();
              openCount(map, center, zoom, reducedMotion);
            },
          });
    layer.render({
      pins: inView,
      selected: selectedId,
      aways,
      route,
      keepOut: [...boxOf(zoomRef.current), ...boxOf(legendRef.current)],
      cap: compact ? 2 : 3,
      rem,
      countFor: (members, lat, lon) =>
        countSpec({
          id: `fold:${members.map((pin) => pin.id).sort().join("+")}`,
          count: members.reduce((sum, pin) => sum + pin.count, 0),
          followed: members.some((pin) => pin.followed),
          lat, lon, mode, rem,
          onPick: () => {
            takeCamera();
            openMembers(map, members, reducedMotion);
          },
        }),
    });
  };

  /** Flat, north up, every pin in the frame and clear of the controls. */
  const fitAll = (animate: boolean): void => {
    const map = mapRef.current;
    const frame = containerRef.current;
    if (map === null || frame === null || pins.length === 0) return;
    if (pins.length === 1) {
      map.jumpTo({ center: [pins[0].lon, pins[0].lat], ...STADIUM_CAMERA });
      return;
    }
    const pin = { w: 2.875 * rem, h: 3.9 * rem };
    const camera = frameAll(
      [...pins, ...aways],
      { w: frame.clientWidth, h: frame.clientHeight },
      {
        top: pin.h + (compact ? 0.75 : 2) * rem,
        // Two pins of one city stand side by side at the edge.
        right: (compact ? 2.75 : 3.5) * rem,
        bottom: (compact ? 2 : 3.5) * rem,
        left: (compact ? 2.75 : 3.5) * rem,
      },
      [...boxOf(zoomRef.current), ...boxOf(legendRef.current)],
      pin,
      FIT_MAX_ZOOM,
    );
    if (camera === null) return;
    map.easeTo({
      ...camera,
      pitch: 0,
      bearing: 0,
      duration: animate && !reducedMotion ? 700 : 0,
      essential: false,
    });
  };

  // Frame the pins once for each set of them (a mode, a window), so data
  // arriving within one never moves the reader's camera. It counts as done
  // only once there was a visible map and the set itself to frame.
  const frameKey = mode === "games" ? `games:${days}` : "stadiums";
  const framedKeyRef = useRef<string | null>(null);
  const settled = mode === "stadiums" || !mapQuery.isPlaceholderData;
  const syncPins = (): void => {
    const due =
      framedKeyRef.current !== frameKey &&
      settled &&
      pins.length > 0 &&
      mapRef.current !== null &&
      (containerRef.current?.clientWidth ?? 0) > 0;
    if (due) {
      framedKeyRef.current = frameKey;
      layerRef.current?.hideTip();
      fitAll(false);
    }
    drawPins();
  };
  // What the once-made map calls: always the latest render's version.
  const liveRef = useRef({ drawPins, syncPins, reducedMotion, look, travelArcs });
  liveRef.current = { drawPins, syncPins, reducedMotion, look, travelArcs };

  /** Assigned with the map: put the current look, or the routes, on it. */
  const applyLookRef = useRef<(() => void) | null>(null);
  const syncArcsRef = useRef<(() => void) | null>(null);

  // The map is made once there is something to plot, and then kept: a wider
  // window or a failed poll changes what is on it, never the map itself.
  const readyRef = useRef(false);
  if (teams.length > 0 || games.length > 0) readyRef.current = true;
  const ready = readyRef.current;

  useEffect(() => {
    const container = containerRef.current;
    if (!ready || container === null) return;

    const fontsLoaded = atlasFontsLoaded();
    const map = new maplibregl.Map({
      container,
      style: atlasStyle(liveRef.current.look, fontsLoaded),
      center: [0, 20],
      zoom: 1,
      attributionControl: { compact: false },
    });
    mapRef.current = map;
    const layer = new PinLayer(map);
    layerRef.current = layer;
    framedKeyRef.current = null;
    const stopFollowingTilt = followTilt(map);
    const orbit = new CameraOrbit(map);
    orbitRef.current = orbit;
    const cinematic = new FlightCinematic({
      map,
      orbit,
      isVisible: () => mapVisibleRef.current && !document.hidden,
      reducedMotion: () => liveRef.current.reducedMotion,
      routeColor: () => ATLAS_COLORS[liveRef.current.look].route,
      stadiumZoom: STADIUM_CAMERA.zoom,
      stadiumPitch: STADIUM_CAMERA.pitch,
    });
    cinematicRef.current = cinematic;

    // App.tsx keeps visited views mounted but hidden, so unmount never fires
    // on a tab switch: every show stops when the map leaves the screen.
    const hideObserver = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        mapVisibleRef.current = entry.isIntersecting;
        if (entry.isIntersecting) {
          map.resize();
          liveRef.current.syncPins();
        } else {
          cancelCinematic();
          stopTour();
        }
      }
    });
    hideObserver.observe(container);
    const onVisibilityChange = () => {
      if (document.hidden) cancelCinematic();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    const onUserMove = (event: maplibregl.MapLibreEvent) => {
      if (event.originalEvent) cancelCinematic();
    };
    const onKeyDown = () => cancelCinematic();
    map.on("movestart", onUserMove);
    map.getCanvas().addEventListener("keydown", onKeyDown);

    // Everything below adds to or repaints the live style, which may happen
    // as soon as the style itself is in. `map.isStyleLoaded()` is a stricter
    // question (it also waits for every tile on screen), so asking it here
    // would drop a change made while tiles are still arriving.
    let styleReady = false;

    // Put the current look (theme or satellite) on the live style: imagery
    // in or out, then every colour. Never a setStyle swap, so the routes
    // survive it. The style.load handler covers earlier calls.
    const applyLook = (): void => {
      if (!styleReady) return;
      const current = liveRef.current.look;
      setSatelliteImagery(map, current === "satellite");
      paintAtlas(map, current);
      for (const layerId of [ARCS, FLIGHT_ARC]) {
        if (map.getLayer(layerId) !== undefined) {
          map.setPaintProperty(layerId, "line-color", ATLAS_COLORS[current].route);
        }
      }
    };
    applyLookRef.current = applyLook;

    // Keep the routes' source and layer in step. A call before the style is
    // in does nothing; the style.load handler makes it again.
    const syncArcs = (): void => {
      if (!styleReady) return;
      const data: FeatureCollection<LineString> = liveRef.current.travelArcs;
      const source = map.getSource(ARCS) as maplibregl.GeoJSONSource | undefined;
      if (source !== undefined) {
        source.setData(data);
        return;
      }
      map.addSource(ARCS, { type: "geojson", data });
      map.addLayer(
        {
          id: ARCS,
          type: "line",
          source: ARCS,
          layout: { "line-join": "round" },
          paint: {
            "line-color": ATLAS_COLORS[liveRef.current.look].route,
            "line-width": 2,
            "line-dasharray": [3, 3],
          },
        },
        FIRST_LABEL_LAYER,
      );
    };
    syncArcsRef.current = syncArcs;

    map.on("style.load", () => {
      styleReady = true;
      applyLook();
      syncArcs();
      if (!fontsLoaded) {
        void atlasFontsReady().then(() => {
          if (mapRef.current === map) showAtlasNames(map);
        });
      }
    });

    // Lay the pins out again as they come apart, in steps: a fly-in and the
    // flight move the zoom every frame.
    let laidOutAt = map.getZoom();
    const layOut = () => {
      laidOutAt = map.getZoom();
      liveRef.current.drawPins();
    };
    map.on("zoom", () => {
      if (Math.abs(map.getZoom() - laidOutAt) >= LAYOUT_ZOOM_STEP) layOut();
    });
    // The flight and the orbit end a move every frame; neither one changes
    // which pins share a frame between two zoom steps.
    map.on("moveend", () => {
      if (!cinematic.flying && !orbit.orbiting) layOut();
    });

    // Pins are page elements placed by lng/lat, so they do not wait for the
    // (sometimes slow) style.
    liveRef.current.syncPins();

    return () => {
      hideObserver.disconnect();
      stopFollowingTilt();
      document.removeEventListener("visibilitychange", onVisibilityChange);
      map.getCanvas().removeEventListener("keydown", onKeyDown);
      // Stop every show BEFORE removing the map, so its frames do not call
      // into a destroyed MapLibre instance.
      cancelCinematic();
      stopCelebrate();
      cinematicRef.current = null;
      orbitRef.current = null;
      layer.destroy();
      layerRef.current = null;
      syncArcsRef.current = null;
      applyLookRef.current = null;
      mapRef.current = null;
      map.remove();
    };
  }, [ready, cancelCinematic, stopCelebrate, stopTour]);

  useEffect(() => {
    liveRef.current.syncPins();
  }, [pins, aways, route, selectedId, frameKey, settled]);
  useEffect(() => {
    applyLookRef.current?.();
  }, [look]);
  useEffect(() => {
    syncArcsRef.current?.();
  }, [travelArcs]);

  // Planes gliding along the routes: one for each trip still ahead,
  // advancing along its great circle on a staggered loop. Reduced motion
  // parks each one mid-route.
  useEffect(() => {
    const map = mapRef.current;
    if (map === null) return;
    const planes = travelArcs.features
      .filter((feature) => feature.properties?.flying === true)
      .map((feature) => feature.geometry.coordinates as [number, number][])
      .filter((coords) => coords.length > 1)
      .map((coords) => {
        const { el, glyph } = createRoutePlaneElement();
        const marker = new maplibregl.Marker({ element: el }).setLngLat(coords[0]).addTo(map);
        return { coords, glyph, marker };
      });
    if (planes.length === 0) return;

    const cleanup = () => {
      for (const p of planes) p.marker.remove();
    };

    if (reducedMotion) {
      for (const p of planes) {
        const mid = Math.floor((p.coords.length - 1) / 2);
        p.marker.setLngLat(p.coords[mid]);
        p.glyph.style.transform = `rotate(${screenHeading((point) => map.project(point), p.coords[mid], p.coords[mid + 1])}deg)`;
      }
      return cleanup;
    }

    let raf = 0;
    let startTs = 0;
    let parkedTimer = 0;
    const DURATION = 8000; // ms to traverse a whole arc
    const tick = (ts: number) => {
      if (!mapVisibleRef.current || document.hidden) {
        const parkedAt = performance.now();
        parkedTimer = window.setTimeout(() => {
          if (startTs !== 0) startTs += performance.now() - parkedAt;
          raf = requestAnimationFrame(tick);
        }, 500);
        return;
      }
      if (startTs === 0) startTs = ts;
      const base = (ts - startTs) / DURATION;
      planes.forEach((p, i) => {
        const prog = (base + i * 0.17) % 1; // stagger the fleet
        const fi = prog * (p.coords.length - 1);
        const idx = Math.floor(fi);
        const frac = fi - idx;
        const a = p.coords[idx];
        const b = p.coords[Math.min(idx + 1, p.coords.length - 1)];
        const lng = a[0] + (b[0] - a[0]) * frac;
        const lat = a[1] + (b[1] - a[1]) * frac;
        p.marker.setLngLat([lng, lat]);
        // Rotate the glyph to the compass bearing (SVG points north at 0°).
        const ang = screenHeading((point) => map.project(point), a, b, [lng, lat]);
        p.glyph.style.transform = `rotate(${ang}deg)`;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf);
      window.clearTimeout(parkedTimer);
      cleanup();
    };
  }, [travelArcs, reducedMotion, ready]);


  // ── Shows ───────────────────────────────────────────────────────────

  // A one-shot crowd walking into a stadium: the same crowd as the flight's
  // arrival (map/fans.ts), held here so a second one replaces the first.
  const celebrateAt = (lon: number, lat: number, color: string): void => {
    const map = mapRef.current;
    if (map === null || reducedMotion) return;
    stopCelebrate();
    crowdRef.current = new FanCrowd({
      map,
      lon,
      lat,
      color,
      isVisible: () => mapVisibleRef.current && !document.hidden,
    }).start();
  };

  /** Fly a team's plane from its ground to its game; plain fly-to without motion. */
  const flyTrip = (team: MapTeam, dest: [number, number]): void => {
    const map = mapRef.current;
    if (map === null) return;
    takeCamera();
    if (reducedMotion) {
      map.flyTo({ center: dest, ...STADIUM_CAMERA, essential: false });
    } else {
      cinematicRef.current?.start([team.lon, team.lat], dest, team.color ?? DEFAULT_COLOR);
    }
  };

  const followFlight = ({ team, game }: Trip): void => {
    keepMapInView();
    flyTrip(team, [game.lon, game.lat]);
  };

  // A change of preference stops whatever is moving.
  useEffect(() => {
    if (!reducedMotion) return;
    cancelCinematic();
    stopCelebrate();
  }, [reducedMotion, cancelCinematic, stopCelebrate]);

  // "Tour my teams": the camera visits each followed stadium in turn.
  const startTour = (): void => {
    const map = mapRef.current;
    const stops = teams.filter((team) => team.source === "followed");
    if (map === null || stops.length === 0) return;
    takeCamera();
    setSelected(null);
    closeTeamDetail();
    setTouring(true);
    const at = (fn: () => void, delay: number) =>
      tourTimersRef.current.push(window.setTimeout(fn, delay));

    stops.forEach((team, i) => {
      const base = i * TOUR_STOP_MS;
      const last = i === stops.length - 1;
      // 1) Fly in (page closed so the stadium is visible).
      at(() => {
        closeTeamDetail();
        map.flyTo({
          center: [team.lon, team.lat],
          ...STADIUM_CAMERA,
          bearing: TOUR_ORBIT_FROM,
          duration: reducedMotion ? 0 : TOUR_FLY_MS,
          essential: false,
        });
      }, base);
      // 2) Hover: a slow orbit around the stadium (skipped if reduced motion).
      if (!reducedMotion) {
        at(() => {
          map.easeTo({
            bearing: TOUR_ORBIT_TO,
            duration: TOUR_HOVER_MS,
            essential: false,
          });
        }, base + TOUR_HOVER_AT);
      }
      // 3) Open the team's page.
      at(() => openTeam(team.team_id), base + TOUR_PAGE_AT);
      // 4) Close it before the next fly-in, and end the tour after the last.
      at(() => {
        closeTeamDetail();
        if (last) {
          tourTimersRef.current = [];
          setTouring(false);
        }
      }, base + TOUR_PAGE_CLOSE_AT);
    });
  };
  const startTourRef = useRef(startTour);
  startTourRef.current = startTour;
  const tourPendingRef = useRef(false);
  const onTour = (): void => {
    if (touring) {
      stopTour();
      orbitRef.current?.stop();
    } else if (mode === "stadiums") {
      startTour();
    } else {
      // The tour is of the stadiums: go there, then set off.
      tourPendingRef.current = true;
      setMode("stadiums");
    }
  };

  // Either change of mode swaps every pin and closes the panel, so any show
  // ends with it; a tour ends when its stadiums leave the map.
  useEffect(() => {
    if (mode !== "stadiums") stopTour();
    cancelCinematic();
    stopCelebrate();
    if (!tourPendingRef.current) return;
    tourPendingRef.current = false;
    // The tour moves the camera itself; do not frame the pins under it.
    if (mapRef.current !== null) framedKeyRef.current = "stadiums";
    startTourRef.current();
  }, [mode, cancelCinematic, stopCelebrate, stopTour]);
  useEffect(
    () => () => {
      tourTimersRef.current.forEach((id) => window.clearTimeout(id));
      closeTeamDetail(); // don't leave a tour's team page open after unmount
    },
    // closeTeamDetail is stable (provider useCallback); capture once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  // ── Picking a place ─────────────────────────────────────────────────

  /** Bring the map back under the masthead when most of it is out of view. */
  const keepMapInView = (): void => {
    const cols = colsRef.current;
    const frame = frameRef.current;
    if (cols === null || frame === null) return;
    const room = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    const box = frame.getBoundingClientRect();
    if (box.bottom > room + box.height / 2 && box.top < window.innerHeight - box.height / 2) {
      return;
    }
    cols.scrollIntoView({ block: "start", behavior: reducedMotion ? "auto" : "smooth" });
  };

  // How the current selection was made, until its panel has been shown.
  const pickedFromRef = useRef<"map" | "list" | null>(null);
  const select = (next: Selection, from: "map" | "list"): void => {
    pickedFromRef.current = from;
    setSelected(next);
  };
  const pick = (next: Selection, from: "map" | "list"): void => {
    takeCamera();
    select(next, from);
    const map = mapRef.current;
    if (map === null) return;
    const { lat, lon } = next.kind === "team" ? next.team : next.venue;
    map.flyTo({ center: [lon, lat], ...STADIUM_CAMERA, essential: false });
    // Once the fly-in lands, ease into the slow orbit around the stadium.
    orbitRef.current?.startAfterSettled(() => !liveRef.current.reducedMotion);
    // A game there today (or now) brings the home fans in.
    const host =
      next.kind === "team"
        ? next.team
        : (() => {
            const game = leadGame(next.venue.games);
            return game === undefined ? undefined : findFollowedTeamForSide(teams, game.home);
          })();
    const color = host === undefined ? undefined : liveTeams.get(host.team_id);
    if (color !== undefined) celebrateAt(lon, lat, color);
  };
  pickRef.current = pick;

  // A pick from the list takes its row away, so the keyboard follows it to
  // the panel; a pick on the map leaves the pin focused. Either way the
  // panel's head has to be on screen.
  useEffect(() => {
    const from = pickedFromRef.current;
    pickedFromRef.current = null;
    const panel = panelRef.current;
    if (from === null || selectedId === null || panel === null) return;
    if (from === "list") panel.focus({ preventScroll: true });
    const room = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    const top = panel.getBoundingClientRect().top;
    if (top < room || top > window.innerHeight - 96) {
      colsRef.current?.scrollIntoView({
        block: "start",
        behavior: liveRef.current.reducedMotion ? "auto" : "smooth",
      });
    }
  }, [selectedId]);

  const returnToRef = useRef<string | null>(null);
  const closePanel = useCallback((): void => {
    // The show belongs to the open place.
    orbitRef.current?.stop();
    const inside = panelRef.current?.contains(document.activeElement) ?? false;
    setSelected((was) => {
      returnToRef.current = inside && was !== null ? selectionId(was) : null;
      return null;
    });
  }, []);
  useEffect(() => {
    const id = returnToRef.current;
    if (selectedId !== null || id === null) return;
    returnToRef.current = null;
    const side = panelRef.current;
    const row = side?.querySelector<HTMLElement>(`[data-pin=${JSON.stringify(id)}]`) ?? side;
    row?.focus({ preventScroll: true });
  }, [selectedId]);
  // Views stay mounted behind the other tabs: Escape is this one's only
  // while it is on screen.
  useTopmostEsc(closePanel, selected !== null && active);

  // "Near me": the closest place to the browser's location.
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const goNear = ({ latitude, longitude }: GeolocationCoordinates): void => {
    const map = mapRef.current;
    if (map === null) return;
    const places: { lat: number; lon: number; selection: Selection }[] =
      mode === "games"
        ? venueGroups.map((venue) => ({
            lat: venue.lat, lon: venue.lon, selection: { kind: "venue", venue },
          }))
        : visibleTeams.map((team) => ({
            lat: team.lat, lon: team.lon, selection: { kind: "team", team },
          }));
    if (places.length === 0) return;
    const km = (place: { lat: number; lon: number }) =>
      haversineKm(latitude, longitude, place.lat, place.lon);
    const best = places.reduce((a, b) => (km(b) < km(a) ? b : a));
    takeCamera();
    map.flyTo({ center: [best.lon, best.lat], zoom: 9, pitch: pitchAt(9), essential: false });
    select(best.selection, "map");
  };
  const goNearRef = useRef(goNear);
  goNearRef.current = goNear;
  const onNearMe = (): void => {
    if (!navigator.geolocation) {
      setGeoState("denied");
      return;
    }
    setGeoState("locating");
    // Geolocation cannot be cancelled: its answer may come after unmount,
    // and long after the pins it was asked about have changed.
    navigator.geolocation.getCurrentPosition(
      (position) => {
        if (!mountedRef.current) return;
        setGeoState("idle");
        goNearRef.current(position.coords);
      },
      () => {
        if (mountedRef.current) setGeoState("denied");
      },
      { timeout: 8000 },
    );
  };

  // ── Going to a game from elsewhere (a team page's "Next match") ─────

  const { target: focusTarget, clear: clearFocus } = useMapFocus();
  // What the resolver reads: it runs from timers, not from a render.
  const focusDataRef = useRef({ games, teams, flyTrip, celebrateAt, takeCamera });
  focusDataRef.current = { games, teams, flyTrip, celebrateAt, takeCamera };
  const pendingFocusRef = useRef<typeof focusTarget>(null);
  const focusTimersRef = useRef<number[]>([]);
  useEffect(
    () => () => focusTimersRef.current.forEach((id) => window.clearTimeout(id)),
    [],
  );
  useEffect(() => {
    if (!focusTarget) return;
    // Capture THIS request's target; the identity checks below stop a stale
    // timer from an earlier request acting on a newer one (and vice versa).
    const target = focusTarget;
    focusTimersRef.current.forEach((id) => window.clearTimeout(id));
    pendingFocusRef.current = target;
    // Stadiums is where every route is, and the wider window holds the game
    // whose venue the plane has to fly to.
    setMode("stadiums");
    setDays(30);
    // The camera is about to be sent somewhere; framing would fight it.
    if (mapRef.current !== null) framedKeyRef.current = "stadiums";

    const flyTo = (center: [number, number]) =>
      mapRef.current?.flyTo({ center, ...STADIUM_CAMERA, essential: false });

    const tryResolve = (): void => {
      if (pendingFocusRef.current !== target || mapRef.current === null) return;
      const data = focusDataRef.current;
      const game = data.games.find((item) => item.game_id === target.gameId);
      if (game === undefined) return;
      pendingFocusRef.current = null;
      const dest: [number, number] = [game.lon, game.lat];
      const team = data.teams.find((item) => item.team_id === target.teamId);
      // An away game with a known home: fly the plane there, and the fans
      // pour in on arrival. Otherwise just go there, with the home crowd.
      if (!target.isHome && team !== undefined) {
        data.flyTrip(team, dest);
        return;
      }
      data.takeCamera();
      flyTo(dest);
      data.celebrateAt(dest[0], dest[1], team?.color ?? DEFAULT_COLOR);
    };

    // The game's venue is not on the map (not geocoded, or outside the
    // window): the team's own ground instead.
    const fallback = (): void => {
      if (pendingFocusRef.current !== target) return;
      pendingFocusRef.current = null;
      const { teams: plotted, takeCamera: take } = focusDataRef.current;
      const team = plotted.find((item) => item.team_id === target.teamId);
      if (team === undefined || mapRef.current === null) return;
      take();
      flyTo([team.lon, team.lat]);
    };

    // Try a few times while the wider window loads, then fall back. The
    // timers live in a ref so clearing the target does not cancel them.
    focusTimersRef.current = [
      window.setTimeout(tryResolve, 400),
      window.setTimeout(tryResolve, 1100),
      window.setTimeout(tryResolve, 2200),
      window.setTimeout(fallback, 3400),
    ];
    clearFocus();
  }, [focusTarget, clearFocus]);

  // ── The page ────────────────────────────────────────────────────────

  const onBasemapChange = (next: BasemapId): void => {
    setBasemap(next);
    writeBasemap(next);
  };
  const known = mapQuery.data !== undefined;
  const tallies: Tally[] = useMemo(() => {
    // Not loaded is not zero.
    if (!known) return [];
    const tally = (value: string, count: number, noun: string): Tally => ({
      value,
      noun: count === 1 ? noun : `${noun}s`,
    });
    if (mode === "games") {
      return [
        tally(String(venueGroups.length), venueGroups.length, "venue"),
        tally(String(visibleGames.length), visibleGames.length, "game"),
      ];
    }
    const all = teams.length;
    return [
      tally(
        visibleTeams.length === all ? String(all) : `${visibleTeams.length} of ${all}`,
        all,
        "stadium",
      ),
    ];
  }, [known, mode, venueGroups, visibleGames, visibleTeams, teams]);

  const { data, error, isError, isPending, isPlaceholderData, refetch } = mapQuery;
  const retry = () => void refetch();
  const message = ((): ReactNode => {
    // A failed poll keeps the last payload, and the map with it: that is the
    // banner's business. This is a failure with nothing to show.
    if (data === undefined && isError) {
      return (
        <MapMessage alert onRetry={retry}>
          The map could not be loaded: {error?.message ?? "unknown error"}
        </MapMessage>
      );
    }
    if (isPending) return <MapMessage>Loading the map…</MapMessage>;
    if (teams.length === 0 && games.length === 0) {
      return (
        <MapMessage headline="No locations yet">
          Venues are located in the background. Your teams' stadiums and the venues of
          their next games appear here once they are found.
        </MapMessage>
      );
    }
    if (mode === "games" && games.length === 0 && !isPlaceholderData) {
      return (
        <MapMessage>
          No games in the next {plural(days, "day")}. Try a wider window.
        </MapMessage>
      );
    }
    return null;
  })();

  const showTeamPage = (team: MapTeam): void => {
    orbitRef.current?.stop();
    if (team.source === "followed") openTeam(team.team_id);
    else openNation(team.league_id, team.name);
  };
  // With nothing to list and no trip to show, the map takes the whole width.
  const listed = mode === "games" ? venueGroups.length : visibleTeams.length;
  const bare = !isPending && shown === null && trip === null && listed === 0;
  const panelLabel =
    shown === null ? undefined : shown.kind === "venue" ? "Selected venue" : "Selected stadium";

  return (
    <div className="flex flex-col gap-7">
      {isError && data !== undefined && (
        <StaleBanner
          message="Connection lost — showing the last loaded map."
          onRetry={retry}
        />
      )}
      <MapHeader
        mode={mode}
        onMode={setMode}
        days={days}
        onDays={setDays}
        canTour={teams.some((team) => team.source === "followed")}
        touring={touring}
        onTour={onTour}
        geo={geoState}
        onNearMe={onNearMe}
        tallies={tallies}
      />

      <div className="sd-map-page">
        <div ref={colsRef} className={"sd-map-cols" + (bare ? " is-bare" : "")}>
          <section
            aria-label={mode === "games" ? "Venue map" : "Stadium map"}
            className="sd-map-main"
          >
            <SectionHead
              title={mode === "games" ? "Venue map" : "Stadium map"}
              note={
                compact
                  ? undefined
                  : mode === "games"
                    ? "Where your teams play next"
                    : "Where your teams play at home"
              }
              aside={<BasemapChoice value={basemap} onChange={onBasemapChange} />}
              asideAlign="start"
            />
            {sources.competitions.length > 0 && (
              <MapFilters
                mine={
                  sources.mine
                    ? {
                        shown: !followedHidden,
                        onToggle: () => setFollowedHidden((hidden) => !hidden),
                      }
                    : null
                }
                competitions={sources.competitions}
                hidden={hiddenComps}
                onToggle={(id) =>
                  setHiddenComps((was) => {
                    const next = new Set(was);
                    if (!next.delete(id)) next.add(id);
                    return next;
                  })
                }
                groups={sources.groups}
                group={activeGroup}
                onGroup={setActiveGroup}
              />
            )}
            <div
              ref={frameRef}
              aria-busy={isPending || isPlaceholderData}
              className={"sd-map-frame" + (compact ? " is-compact" : "")}
            >
              <div ref={containerRef} className="sd-map-gl" />
              {ready && (
                <>
                  <ZoomStack
                    ref={zoomRef}
                    onZoom={(way, event) => {
                      // Marked as the reader's own move, which is what ends a
                      // show and lets the camera's tilt follow the zoom.
                      const by = { originalEvent: event.nativeEvent };
                      const how = { duration: reducedMotion ? 0 : 300 };
                      if (way > 0) mapRef.current?.zoomIn(how, by);
                      else mapRef.current?.zoomOut(how, by);
                    }}
                    onFitAll={() => {
                      takeCamera();
                      fitAll(true);
                    }}
                  />
                  <Legend
                    ref={legendRef}
                    mode={mode}
                    compact={compact}
                    color={trip?.team.color ?? followedTeams?.[0]?.color ?? null}
                  />
                </>
              )}
              {message}
            </div>
          </section>

          <div className="sd-map-side" hidden={bare}>
            <section
              ref={panelRef}
              tabIndex={-1}
              aria-label={panelLabel}
              className={
                "sd-map-panel" + (mode === "games" && trip !== null ? " is-filling" : "")
              }
            >
              {shown === null ? (
                <VenueList
                  mode={mode}
                  venues={venueGroups}
                  stadiums={visibleTeams}
                  kit={kit}
                  onPickVenue={(venue) => pick({ kind: "venue", venue }, "list")}
                  onPickStadium={(team) => pick({ kind: "team", team }, "list")}
                />
              ) : shown.kind === "venue" ? (
                <VenuePanel
                  key={shown.venue.key}
                  venue={shown.venue}
                  home={homeTeamOf(shown.venue, teams)}
                  kit={kit}
                  onClose={closePanel}
                  onOpenGame={setOpenGameId}
                />
              ) : (
                <StadiumPanel
                  key={shown.team.team_id}
                  team={shown.team}
                  games={stadiumGames}
                  kit={kit}
                  onClose={closePanel}
                  onOpenGame={setOpenGameId}
                  onOpenTeam={() => showTeamPage(shown.team)}
                />
              )}
            </section>
            {trip !== null && (
              <TravelPanel
                trips={offered}
                trip={trip}
                units={units}
                kit={kit}
                onChoose={setTripTeam}
                onFollow={() => followFlight(trip)}
              />
            )}
          </div>
        </div>
      </div>

      {openGameId !== null && (
        <GameDetailModal gameId={openGameId} onClose={() => setOpenGameId(null)} />
      )}
    </div>
  );
}
