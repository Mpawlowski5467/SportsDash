/**
 * Imperative DOM element factories for what stands on the map: the pins and
 * their callouts, the count, the hover labels, planes and fans. MapLibre DOM
 * markers take a plain element, so these are document.createElement
 * builders, not React components. Their looks are in map.css, on the theme's
 * tokens, so a change of theme repaints them without rebuilding one.
 */
import { PLANE_SVG, fanSvg } from "./figures";

import { teamFill } from "../../components/bs/TeamBlock";
import { formatDateTime, formatShortDate } from "../../lib/time";
import type { MapTeam } from "../../types";
import {
  leadGame,
  matchup,
  plural,
  venueParts,
  type MapMode,
  type PinFace,
  type PinNote,
} from "./model";
import type { Size } from "./place";
import { DEFAULT_COLOR, type MapVenueGroup } from "./travel";

function make<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className: string,
  text?: string,
): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

// ── Pins ────────────────────────────────────────────────────────────────

/** The stem a pin stands on, in rem: it keeps the city's name readable. */
export const STEM = 0.7;

interface PinBox {
  /** rem, frame included. */
  width: number;
  block: number;
  tag: number;
}

/**
 * A pin's size in rem. The layout has to know it before anything is drawn,
 * so it is decided here and handed to the stylesheet, not the other way
 * round. A pin grows for a clock time that would not fit, and is a size
 * smaller on a phone's map.
 */
function pinBox(face: PinFace, compact: boolean): PinBox {
  const text = face.tag?.text.length ?? 0;
  const tag = face.tag === null ? 0 : compact ? 0.9375 : 1.0625;
  if (face.quiet) return { width: compact ? 2.125 : 2.375, block: compact ? 1.25 : 1.375, tag };
  const block = compact ? 1.5 : 1.875;
  if (compact) return { width: text > 7 ? 3.25 : text > 5 ? 2.875 : 2.375, block, tag };
  return { width: text > 7 ? 3.5 : 2.875, block, tag };
}

const RULE = 2;

/** The pin's size in px, its 2px rules included, without the stem. */
export function pinSize(face: PinFace, compact: boolean, rem: number): Size {
  const box = pinBox(face, compact);
  const rules = RULE * (box.tag > 0 ? 3 : 2);
  return { w: box.width * rem, h: (box.block + box.tag) * rem + rules };
}

/** The Box Score team block, as `TeamBlock` draws it, from plain DOM. */
function teamBlock(code: string, color: string | null, className = ""): HTMLElement {
  const el = make("span", `bs-team ${className}`.trim(), code);
  if (code.length > 3) el.classList.add("bs-team--tight");
  const fill = teamFill(color);
  const strict = teamFill(color, 7);
  if (fill !== null && strict !== null) {
    el.style.setProperty("--bs-team-fill", fill.fill);
    el.style.setProperty("--bs-team-on", fill.on);
    el.style.setProperty("--bs-team-fill-aaa", strict.fill);
    el.style.setProperty("--bs-team-on-aaa", strict.on);
  }
  return el;
}

/** A plane seen from above, nose to the top, in the icons' 2px stroke. */
const PLANE_ICON =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
  'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
  '<path d="M12 3v18M12 9l-9 6M12 9l9 6M12 18l-4 3M12 18l4 3"/></svg>';

/** A pin: the home side's block over the strip that says when they play. */
export function createPinElement(face: PinFace, compact: boolean): HTMLElement {
  const box = pinBox(face, compact);
  const el = make("span", "sd-pin" + (face.quiet ? " is-quiet" : ""));
  el.style.width = `${box.width}rem`;
  const block = teamBlock(face.code, face.color, "sd-pin__block");
  block.style.height = `${box.block}rem`;
  el.appendChild(block);
  if (face.tag !== null) {
    const tag = make("span", `sd-pin__tag is-${face.tag.kind}`, face.tag.text);
    tag.style.height = `${box.tag}rem`;
    el.appendChild(tag);
  }
  if (face.away) {
    const badge = make("span", "sd-pin__plane");
    badge.innerHTML = PLANE_ICON;
    el.appendChild(badge);
  }
  return el;
}

/** Compact count label for a count (e.g. 1298 -> "1.3k"). */
export function abbreviateCount(count: number): string {
  return count >= 1000 ? `${(count / 1000).toFixed(1)}k` : String(count);
}

const COUNT = 2.5;

export function countSize(rem: number): Size {
  return { w: COUNT * rem, h: COUNT * rem };
}

/** Several venues as one number, with the followed square when yours are in it. */
export function createCountElement(count: number, hasFollowed: boolean): HTMLElement {
  const el = make("span", "sd-count", abbreviateCount(count));
  if (count >= 1000) el.classList.add("is-long");
  if (hasFollowed) el.appendChild(make("span", "bs-mark sd-count__mark"));
  return el;
}

/** The callout beside a pin: the score, or a name. */
export function createNoteElement(note: PinNote, selected: boolean): HTMLElement {
  const el = make(
    "div",
    `sd-note sd-note--${note.kind}` + (selected ? " is-selected" : ""),
  );
  el.appendChild(make("span", "sd-note__head", note.head));
  if (note.sub !== "") el.appendChild(make("span", "sd-note__sub", note.sub));
  return el;
}

/** A team's home while it is away: its block in a dashed frame. */
export function createAwayElement(code: string, color: string | null): HTMLElement {
  const el = make("span", "sd-away");
  el.appendChild(teamBlock(code, color));
  return el;
}

// ── Hover labels ────────────────────────────────────────────────────────

function tip(title: string, ...lines: (string | null)[]): HTMLElement {
  const root = make("div", "sd-tip");
  root.appendChild(make("div", "sd-tip__title", title));
  for (const line of lines) {
    if (line !== null && line !== "") root.appendChild(make("div", "sd-tip__line", line));
  }
  return root;
}

/** Hover label for a stadium (venue, club, next match or league). */
export function createTooltipElement(team: MapTeam): HTMLElement {
  const next =
    team.next_opponent === null
      ? team.league_name
      : `Next: vs ${team.next_opponent}` +
        (team.next_match_time ? ` · ${formatShortDate(team.next_match_time)}` : "");
  return team.venue === null
    ? tip(team.name, next)
    : tip(venueParts(team.venue).title, team.name, next);
}

/** Hover label for a venue (name, its next game, how many more). */
export function createVenueTooltipElement(group: MapVenueGroup): HTMLElement {
  const game = leadGame(group.games);
  const more = group.games.length - 1;
  return tip(
    venueParts(group.venue).title,
    game === undefined ? null : `${matchup(game)}, ${formatDateTime(game.start_time)}`,
    more > 0 ? `and ${plural(more, "more game")}` : null,
  );
}

/** Hover label for a count (how many, and what a click does). */
export function createCountTooltipElement(
  count: number,
  hasFollowed: boolean,
  mode: MapMode,
): HTMLElement {
  return tip(
    plural(count, mode === "games" ? "venue" : "stadium"),
    hasFollowed ? "Includes teams you follow" : null,
    "Click to zoom in",
  );
}

export function createAwayTooltipElement(team: string, venue: string): HTMLElement {
  return tip(team, `Away at ${venue}`);
}

// ── Planes ──────────────────────────────────────────────────────────────

/**
 * Pure decoration, and unclickable — but MapLibre files every marker it
 * adopts as a role="button", so hide it or a screen reader meets one
 * nameless button per plane in flight.
 */
function decorate(el: HTMLElement): void {
  el.style.pointerEvents = "none";
  el.setAttribute("aria-hidden", "true");
  el.setAttribute("role", "presentation");
}

/** The plane on a travel route: the printed icon in a square, turned to its heading. */
export function createRoutePlaneElement(): { el: HTMLDivElement; glyph: HTMLElement } {
  const el = make("div", "sd-route-plane");
  decorate(el);
  el.innerHTML = PLANE_ICON;
  return { el, glyph: el.firstElementChild as HTMLElement };
}

/** The airliner of the flight show, drawn to be seen close up. */
export function createPlaneElement(color = DEFAULT_COLOR): { el: HTMLDivElement; glyph: HTMLElement } {
  const el = make("div", "sd-map-plane");
  el.style.color = color;
  decorate(el);
  el.innerHTML = PLANE_SVG;
  return { el, glyph: el.firstElementChild as HTMLElement };
}

/** A "fan" marker element: a small walking figure heading to the stadium.
 *  `variant` picks one of several figures (so the crowd is mixed), `color`
 *  dresses it in its team's colors, `faceLeft` flips it to face the
 *  stadium, `delaySec` desyncs the walk cycle, and `size` (px height)
 *  varies so the crowd has some depth. */
export function createFanElement(
  color: string,
  faceLeft: boolean,
  delaySec: number,
  variant: number,
  size: number,
): HTMLDivElement {
  const el = document.createElement("div");
  el.className = faceLeft ? "sd-map-fan sd-map-fan-l" : "sd-map-fan sd-map-fan-r";
  el.style.color = color;
  el.style.pointerEvents = "none";
  // Decoration, like the planes: a crowd of dozens must not become a crowd of
  // buttons in the accessibility tree (see createPlaneElement).
  el.setAttribute("aria-hidden", "true");
  el.setAttribute("role", "presentation");
  el.innerHTML = fanSvg(variant, size);
  const svg = el.firstElementChild as HTMLElement;
  svg.style.animationDelay = `${-Math.abs(delaySec)}s`;
  // Desync the limb swing per fan, not just the whole-figure bob.
  for (const part of svg.querySelectorAll<HTMLElement>(".sd-leg-f, .sd-leg-b, .sd-arm")) {
    part.style.animationDelay = `${-Math.abs(delaySec)}s`;
  }
  return el;
}
