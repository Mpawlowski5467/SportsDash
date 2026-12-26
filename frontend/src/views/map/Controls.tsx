import {
  forwardRef,
  useState,
  type CSSProperties,
  type MouseEvent,
  type ReactNode,
} from "react";

import { Button, Icon, Segmented } from "../../components/bs";
import Select, { type SelectOption } from "../../components/Select";
import type { BasemapId } from "./basemap";
import type { MapMode } from "./model";

// ── The page head ───────────────────────────────────────────────────────

/** Preset windows for "Upcoming games"; an id is its number of days. */
const DAY_WINDOWS: SelectOption[] = [
  { id: "3", label: "Next 3 days" },
  { id: "7", label: "Next 7 days" },
  { id: "14", label: "Next 14 days" },
  { id: "30", label: "Next 30 days" },
];

export type GeoState = "idle" | "locating" | "denied";

/** One number of the head's count, set large, with what it counts. */
export interface Tally {
  value: string;
  noun: string;
}

/** The view's name, and everything that decides what the map shows. */
export function MapHeader({
  mode,
  onMode,
  days,
  onDays,
  canTour,
  touring,
  onTour,
  geo,
  onNearMe,
  tallies,
}: {
  mode: MapMode;
  onMode: (mode: MapMode) => void;
  days: number;
  onDays: (days: number) => void;
  /** There are teams of yours to visit. */
  canTour: boolean;
  touring: boolean;
  onTour: () => void;
  geo: GeoState;
  onNearMe: () => void;
  tallies: readonly Tally[];
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-8 gap-y-5">
      <h1 className="bs-title">Map</h1>
      <div className="flex flex-wrap items-center gap-2 max-sm:w-full sm:gap-3">
        <Segmented
          joined
          label="Map mode"
          value={mode}
          onChange={onMode}
          options={[
            { value: "games", label: "Upcoming games" },
            { value: "stadiums", label: "Stadiums" },
          ]}
          className="sd-map-modes max-sm:w-full"
        />
        {mode === "games" && (
          <div className="max-sm:flex-1">
            <Select
              fill
              ariaLabel="Upcoming window"
              icon={
                <Icon>
                  <path d="M4 5h16v16H4zM4 10h16M8 3v4M16 3v4" />
                </Icon>
              }
              value={String(days)}
              onChange={(id) => onDays(Number(id))}
              options={DAY_WINDOWS}
            />
          </div>
        )}
        {canTour && (
          <Button
            variant="ghost"
            aria-pressed={touring}
            onClick={onTour}
            title="Fly between your teams' stadiums"
            className="sd-map-tool"
          >
            <Icon>
              <circle cx="6" cy="18" r="2.5" />
              <circle cx="18" cy="6" r="2.5" />
              <path d="M8.5 18H15a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h6.5" />
            </Icon>
            <span>{touring ? "Stop tour" : "Tour my teams"}</span>
          </Button>
        )}
        <Button
          variant="ghost"
          onClick={onNearMe}
          disabled={geo === "locating"}
          title={
            geo === "denied"
              ? "Your location is not available. Click to try again"
              : "Go to the closest one to you"
          }
          className={"sd-map-tool" + (geo === "idle" ? "" : " is-saying")}
        >
          <Icon>
            <circle cx="12" cy="12" r="7" />
            <circle cx="12" cy="12" r="1.5" />
            <path d="M12 2v3M12 19v3M2 12h3M19 12h3" />
          </Icon>
          <span aria-live="polite">
            {geo === "locating" ? "Locating…" : geo === "denied" ? "Location off" : "Near me"}
          </span>
        </Button>
        {tallies.length > 0 && (
          <p className="sd-map-tally">
            {tallies.map((tally, index) => (
              <span key={tally.noun}>
                {index > 0 && <span aria-hidden="true">· </span>}
                <b>{tally.value}</b> {tally.noun}
              </span>
            ))}
          </p>
        )}
      </div>
    </header>
  );
}

// ── The map's own head and filters ──────────────────────────────────────

/** An option you switch on or off: a small box that fills in. */
function Chip({
  on,
  onClick,
  children,
}: {
  on: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button type="button" aria-pressed={on} onClick={onClick} className="sd-chip">
      <span>
        {on && <i aria-hidden="true" />}
        {children}
      </span>
    </button>
  );
}

export function BasemapChoice({
  value,
  onChange,
}: {
  value: BasemapId;
  onChange: (basemap: BasemapId) => void;
}) {
  return (
    <div role="group" aria-label="Basemap" className="flex items-center gap-1">
      <span aria-hidden="true" className="bs-label mr-1 max-sm:hidden">
        Basemap
      </span>
      <Chip on={value === "vector"} onClick={() => onChange("vector")}>
        Vector
      </Chip>
      <Chip on={value === "satellite"} onClick={() => onChange("satellite")}>
        Satellite
      </Chip>
    </div>
  );
}

const ALL_GROUPS = "__all__";

/**
 * What is on the map, once a competition you follow puts more on it than
 * your own teams: each source on or off, and one group of a tournament.
 */
export function MapFilters({
  mine,
  competitions,
  hidden,
  onToggle,
  groups,
  group,
  onGroup,
}: {
  /** Null when no team of yours is on the map. */
  mine: { shown: boolean; onToggle: () => void } | null;
  competitions: readonly { id: string; name: string }[];
  hidden: ReadonlySet<string>;
  onToggle: (leagueId: string) => void;
  groups: readonly string[];
  group: string | null;
  onGroup: (group: string | null) => void;
}) {
  return (
    <div
      role="group"
      aria-label="Show on the map"
      className="sd-map-filters flex flex-wrap items-center gap-x-1 gap-y-0.5 border border-b-0 border-ink bg-tint px-3 py-1"
    >
      <span aria-hidden="true" className="bs-label mr-1">
        Show
      </span>
      {mine !== null && (
        <Chip on={mine.shown} onClick={mine.onToggle}>
          Your teams
        </Chip>
      )}
      {competitions.map(({ id, name }) => (
        <Chip key={id} on={!hidden.has(id)} onClick={() => onToggle(id)}>
          {name}
        </Chip>
      ))}
      {groups.length > 1 && (
        <div className="ml-auto">
          <Select
            ariaLabel="Filter by group"
            value={group ?? ALL_GROUPS}
            onChange={(id) => onGroup(id === ALL_GROUPS ? null : id)}
            options={[
              { id: ALL_GROUPS, label: "All groups" },
              ...groups.map((name): SelectOption => ({ id: name, label: name })),
            ]}
          />
        </div>
      )}
    </div>
  );
}

// ── Over the map ────────────────────────────────────────────────────────

export const ZoomStack = forwardRef<
  HTMLDivElement,
  { onZoom: (way: 1 | -1, event: MouseEvent) => void; onFitAll: () => void }
>(function ZoomStack({ onZoom, onFitAll }, ref) {
  return (
    <div ref={ref} role="group" aria-label="Map view" className="sd-map-zoom">
      <button type="button" aria-label="Zoom in" onClick={(event) => onZoom(1, event)}>
        <Icon size={20}>
          <path d="M12 5v14M5 12h14" />
        </Icon>
      </button>
      <button type="button" aria-label="Zoom out" onClick={(event) => onZoom(-1, event)}>
        <Icon size={20}>
          <path d="M5 12h14" />
        </Icon>
      </button>
      <button type="button" onClick={onFitAll}>
        Fit
        <br />
        all
      </button>
    </div>
  );
});

const GAMES_KEY: [ReactNode, string][] = [
  [<span className="sd-pin__tag is-live">Live</span>, "Live now"],
  [<span className="sd-pin__tag is-today">7:10</span>, "Later today"],
  [<span className="sd-pin__tag is-later">Tue</span>, "Another day"],
  [<span className="sd-key-block is-away" />, "Your team, away"],
  [<span className="sd-key-route" />, "Team travel"],
];
const STADIUMS_KEY: [ReactNode, string][] = [
  [<span className="sd-key-block" />, "Your team"],
  [<span className="sd-key-block is-quiet" />, "Another team in a league you follow"],
  [<span className="sd-key-route" />, "Team travel"],
];

/** What the marks on the map mean. On a phone's map it waits behind a button. */
export const Legend = forwardRef<
  HTMLDivElement,
  {
    mode: MapMode;
    compact: boolean;
    /** One of your teams' colours, for the block that stands for them all. */
    color: string | null;
  }
>(function Legend({ mode, compact, color }, ref) {
  const [open, setOpen] = useState(false);
  const rows = mode === "games" ? GAMES_KEY : STADIUMS_KEY;
  return (
    <div
      ref={ref}
      className={"sd-map-legend" + (compact ? " is-compact" : "")}
      style={color === null ? undefined : ({ "--sd-key-color": color } as CSSProperties)}
    >
      {compact ? (
        <button type="button" aria-expanded={open} onClick={() => setOpen((on) => !on)}>
          Legend
        </button>
      ) : (
        <p className="sd-map-legend__title">Legend</p>
      )}
      {(!compact || open) && (
        <ul>
          {rows.map(([mark, words]) => (
            <li key={words}>
              <span aria-hidden="true">{mark}</span>
              {words}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
});

/** One message in place of pins: loading, nothing to show, or a failure. */
export function MapMessage({
  headline,
  children,
  onRetry,
  alert = false,
}: {
  headline?: string;
  children: ReactNode;
  onRetry?: () => void;
  alert?: boolean;
}) {
  return (
    <div className="sd-map-message">
      <div role={alert ? "alert" : "status"} className="bs-sheet border-ink px-5 py-4">
        {headline !== undefined && (
          <p className="m-0 font-condensed text-2xl font-bold uppercase leading-none">
            {headline}
          </p>
        )}
        <p className={"m-0 " + (headline !== undefined ? "mt-2 text-ink-2" : "font-medium")}>
          {children}
        </p>
        {onRetry !== undefined && (
          <Button variant="solid" className="mt-3" onClick={onRetry}>
            Retry
          </Button>
        )}
      </div>
    </div>
  );
}
