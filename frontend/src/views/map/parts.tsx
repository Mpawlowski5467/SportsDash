import type { ReactNode } from "react";

import { FollowMark, Icon, MarkedName, SpotChip, TeamBlock } from "../../components/bs";
import { formatShortDate, formatTime, weekdayShort } from "../../lib/time";
import type { GameSide, MapGame, MapTeam, Weather } from "../../types";
import type { Identify } from "../matchup/parts";
import {
  hasScore,
  homeLine,
  joiner,
  scoreWords,
  venueParts,
  weatherLine,
  whenTag,
} from "./model";

/** What every panel needs to draw a game, provided once by MapView. */
export interface PanelKit {
  identify: Identify;
  /** Whether a side is one of the teams you follow. */
  follows: (side: GameSide) => boolean;
  /** The day it is, for "Tonight" and "Tomorrow". */
  now: Date;
  leagueName: (item: { league_id: string; league_name: string | null }) => string;
}

// ── Icons ───────────────────────────────────────────────────────────────

export const CloseIcon = () => (
  <Icon size={20}>
    <path d="M6 6l12 12M18 6L6 18" />
  </Icon>
);
/** A plane seen from above; the same drawing flies on the map. */
export const PlaneIcon = () => (
  <Icon>
    <path d="M12 3v18M12 9l-9 6M12 9l9 6M12 18l-4 3M12 18l4 3" />
  </Icon>
);

// ── Panel pieces ────────────────────────────────────────────────────────

/** The square that closes a panel, hung from the head's rule. */
export function CloseButton({ onClose }: { onClose: () => void }) {
  return (
    <button
      type="button"
      aria-label="Close"
      onClick={onClose}
      className="bs-btn bs-btn--icon border-t-0"
    >
      <CloseIcon />
    </button>
  );
}

/** A tinted band heading the rows under it. */
export function Band({ title, summary }: { title: string; summary?: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-3 border-t-2 border-ink bg-tint px-4 py-1.5">
      <h3 className="m-0 font-condensed text-base font-bold uppercase leading-snug tracking-[0.08em]">
        {title}
      </h3>
      {summary !== undefined && (
        <span className="text-sm font-medium text-ink-2">{summary}</span>
      )}
    </div>
  );
}

/** The sky in one line icon, from the WMO weather code. */
function SkyIcon({ code }: { code: number }) {
  if (code === 0) {
    return (
      <Icon size={16}>
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2" />
      </Icon>
    );
  }
  if (code === 45 || code === 48) {
    return (
      <Icon size={16}>
        <path d="M4 8h16M6 12h12M4 16h16M8 20h8" />
      </Icon>
    );
  }
  const cloud = "M7 15a4 4 0 0 1 .5-8A5.5 5.5 0 0 1 18 8.5 3.3 3.3 0 0 1 17.5 15Z";
  if (code >= 95) {
    return (
      <Icon size={16}>
        <path d={cloud} />
        <path d="M13 14l-3 4h4l-2 4" />
      </Icon>
    );
  }
  const snow = (code >= 71 && code <= 77) || code === 85 || code === 86;
  const wet = code >= 51;
  return (
    <Icon size={16}>
      <path d={cloud} />
      {snow ? <path d="M8 19h.01M12 21h.01M16 19h.01" /> : wet && <path d="M8 18v3M12 18v3M16 18v3" />}
    </Icon>
  );
}

function WeatherNow({ weather }: { weather: Weather }) {
  return (
    <div className="flex-none border-l border-hair pl-3.5 text-right">
      <p className="m-0 font-condensed text-[2.125rem] font-bold leading-[0.95]">
        {Math.round(weather.temperature)}°{weather.units === "imperial" ? "F" : "C"}
      </p>
      <p className="m-0 mt-1.5 flex items-center justify-end gap-1.5 text-sm font-medium text-ink-2">
        <SkyIcon code={weather.code} />
        {weather.condition}
      </p>
    </div>
  );
}

/** The top of a venue or stadium panel: its name, its place, its team, its sky. */
export function VenueHead({
  venue,
  team,
}: {
  venue: string | null;
  /** The plotted team it is home to, when there is one. */
  team: MapTeam | null;
}) {
  const named = venueParts(venue);
  const { place } = venueParts(team?.venue ?? venue, team?.location);
  return (
    <div className="px-4 pb-3 pt-3.5">
      <h3 className="m-0 font-condensed text-[2.125rem] font-bold uppercase leading-none [overflow-wrap:anywhere]">
        {named.title}
      </h3>
      {(place !== null || team !== null) && (
        <div className="mt-2 flex gap-3.5">
          <div className="flex min-w-0 flex-1 flex-col gap-2">
            {place !== null && <p className="m-0 font-medium text-ink-2">{place}</p>}
            {team !== null && (
              <p className="m-0 flex items-center gap-2 font-semibold leading-tight">
                <TeamBlock
                  name={team.name}
                  abbreviation={team.abbreviation}
                  color={team.color}
                />
                <span className="min-w-0">
                  <MarkedName
                    name={homeLine(team)}
                    mark={team.source === "followed" && <FollowMark className="ml-2" />}
                  />
                </span>
              </p>
            )}
          </div>
          {team?.weather && <WeatherNow weather={team.weather} />}
        </div>
      )}
      {team?.weather && (
        <p className="m-0 mt-2.5 text-sm text-ink-2">{weatherLine(team.weather)}</p>
      )}
    </div>
  );
}

// ── Games ───────────────────────────────────────────────────────────────

function SideBlock({ side, game, kit }: { side: GameSide; game: MapGame; kit: PanelKit }) {
  const known = kit.identify(side, game.league_id);
  return (
    <TeamBlock name={side.name} abbreviation={known.abbreviation} color={known.color} />
  );
}

/** The two sides' blocks: "LAD at MIL". */
export function Pair({ game, kit }: { game: MapGame; kit: PanelKit }) {
  return (
    <span className="flex flex-none items-center gap-1.5 text-sm text-ink-2">
      <SideBlock side={game.away} game={game} kit={kit} />
      {joiner(game)}
      <SideBlock side={game.home} game={game} kit={kit} />
    </span>
  );
}

/** One side of an opened game: block, name, and the score once there is one. */
function SideLine({
  game,
  side,
  other,
  home,
  kit,
}: {
  game: MapGame;
  side: GameSide;
  other: GameSide;
  home: boolean;
  kit: PanelKit;
}) {
  const scored = hasScore(game);
  const behind = scored && (side.score ?? 0) < (other.score ?? 0);
  const prefix = home && joiner(game) === "at" ? "at " : "";
  return (
    <div className="flex items-center gap-2.5 border-t border-hair py-1 first:border-t-0">
      <SideBlock side={side} game={game} kit={kit} />
      <span
        className={
          "min-w-0 flex-1 leading-tight " +
          (behind ? "font-medium text-ink-2" : "font-bold")
        }
      >
        <MarkedName
          name={prefix + side.name}
          mark={kit.follows(side) && <FollowMark className="ml-2" />}
        />
      </span>
      {scored && (
        <span
          className={
            "font-condensed text-[2.125rem] leading-none tabular-nums " +
            (behind ? "font-semibold text-muted" : "font-bold")
          }
        >
          {side.score}
        </span>
      )}
    </div>
  );
}

export function SideLines({ game, kit }: { game: MapGame; kit: PanelKit }) {
  return (
    <div className="mt-1.5">
      <SideLine game={game} side={game.away} other={game.home} home={false} kit={kit} />
      <SideLine game={game} side={game.home} other={game.away} home kit={kit} />
    </div>
  );
}

/** A game folded to one row: its day, its time, its two sides. */
export function GameRow({
  game,
  kit,
  label,
  onOpen,
  expands = false,
}: {
  game: MapGame;
  kit: PanelKit;
  /** What the row's button does, with the game in it. */
  label: string;
  onOpen: () => void;
  /** The row opens in place, rather than leading somewhere. */
  expands?: boolean;
}) {
  const tag = whenTag(game, kit.now);
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label={label}
      aria-expanded={expands ? false : undefined}
      className="bs-focus-inset flex min-h-12 w-full cursor-pointer items-center gap-3 border-0 bg-transparent px-4 py-1.5 text-left text-ink hover:bg-hover"
    >
      <span className="min-w-0 flex-1">
        <span className="block font-condensed text-xl font-bold uppercase leading-none">
          <span className="font-semibold text-muted">{weekdayShort(game.start_time)}</span>{" "}
          {formatShortDate(game.start_time)}
        </span>
        <span className="mt-1 block text-[0.8125rem] font-medium leading-snug text-ink-2">
          {tag.kind === "live" ? (
            <LiveWords text={game.period_label} />
          ) : hasScore(game) ? (
            `${tag.text}, ${scoreWords(game)}`
          ) : tag.text === "Final" || tag.text === "Off" ? (
            tag.text
          ) : (
            formatTime(game.start_time)
          )}
        </span>
      </span>
      <Pair game={game} kit={kit} />
    </button>
  );
}

/** The live chip and the period, for a line of small text. */
export function LiveWords({ text }: { text: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <SpotChip size="sm">Live</SpotChip>
      {text}
    </span>
  );
}

/** A row of the list, whose right side holds what plays there. */
export function PlaceRow({
  id,
  title,
  sub,
  label,
  onPick,
  children,
}: {
  /** The pin's id: where the focus goes back to when its panel closes. */
  id: string;
  title: string;
  sub: ReactNode;
  label: string;
  onPick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      data-pin={id}
      aria-label={label}
      onClick={onPick}
      className="bs-focus-inset flex min-h-12 w-full cursor-pointer items-center gap-3 border-0 bg-transparent px-4 py-1.5 text-left text-ink hover:bg-hover"
    >
      <span className="min-w-0 flex-1">
        <span className="block font-condensed text-[1.1875rem] font-bold uppercase leading-none [overflow-wrap:anywhere]">
          {title}
        </span>
        <span className="mt-1 block text-[0.8125rem] font-medium leading-snug text-ink-2">
          {sub}
        </span>
      </span>
      {children}
    </button>
  );
}

