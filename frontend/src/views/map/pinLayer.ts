/**
 * The pins on the live map.
 *
 * MapView says which pins there are; this decides how they stand at the
 * current camera and keeps the page's elements in step. Each stand is one
 * MapLibre marker: a stem on the ground point carrying one pin, a few side
 * by side when they would hide one another, or a count.
 *
 * A pin's button is made once and kept for as long as the pin is shown,
 * whichever stand it is on, so a poll or a zoom never restarts a hover,
 * drops a click or loses the keyboard's place. What a kept pin needs is
 * decided by `diffKeptMarker`.
 */
import maplibregl, { type Map as MaplibreMap } from "maplibre-gl";

import {
  STEM,
  countSize,
  createAwayElement,
  createAwayTooltipElement,
  createNoteElement,
  createPinElement,
} from "./markers";
import type { PinFace, PinNote } from "./model";
import {
  boxAt,
  nudge,
  overlaps,
  seat,
  shareFrames,
  type Box,
  type Size,
  type Spot,
} from "./place";
import { diffKeptMarker, type MarkerSignature } from "./reconcile";

/** One pin, whatever it stands for. */
export interface PinSpec extends MarkerSignature {
  id: string;
  /**
   * Its accessible name. Part of `sig`, so a kept pin's name follows its
   * content instead of freezing at first paint; see labels.ts.
   */
  label: string;
  /** Involves a team you follow: a count holding it wears the square. */
  followed: boolean;
  /** How many venues it stands for: 1, or a count's number. */
  count: number;
  size: Size;
  draw: () => HTMLElement;
  tip: () => HTMLElement;
  /** The callout it keeps open, and the one it has while selected. */
  note: PinNote | null;
  selectedNote: PinNote | null;
  onPick: () => void;
}

/** A team's home while it is away. */
export interface AwaySpec {
  id: string;
  lat: number;
  lon: number;
  code: string;
  color: string | null;
  team: string;
  venue: string;
  label: string;
  onPick: () => void;
}

export interface Scene {
  pins: readonly PinSpec[];
  selected: string | null;
  aways: readonly AwaySpec[];
  /** The label on the route the travel panel is showing. */
  route: { lat: number; lon: number; note: PinNote } | null;
  /** The controls drawn over the map, in the frame's own pixels. */
  keepOut: readonly Box[];
  /** The most pins set side by side before they become a count. */
  cap: number;
  rem: number;
  /** The count that stands in for pins that do not fit. */
  countFor: (members: readonly PinSpec[], lat: number, lon: number) => PinSpec;
}

interface LivePin {
  button: HTMLButtonElement;
  spec: PinSpec;
  /** The pins a count stands for, so the keyboard can follow one into it. */
  within: ReadonlySet<string>;
}

interface Stand {
  marker: maplibregl.Marker;
  host: HTMLDivElement;
  row: HTMLDivElement;
  lat: number;
  lon: number;
  note: { el: HTMLElement; sig: string } | null;
}

interface LiveMark {
  marker: maplibregl.Marker;
  host: HTMLElement;
  sig: string;
  onPick: () => void;
  tip: () => HTMLElement;
}

interface PinSpot extends Spot {
  pin: PinSpec;
}

/** Pins further out than this are left alone: far away and tilted, they all meet at the horizon. */
const OUTSKIRTS = 200;

const mean = (values: readonly number[]) =>
  values.reduce((sum, value) => sum + value, 0) / values.length;

export class PinLayer {
  private readonly pins = new Map<string, LivePin>();
  private readonly stands = new Map<string, Stand>();
  private readonly aways = new Map<string, LiveMark>();
  private routeNote: { marker: maplibregl.Marker; host: HTMLElement; sig: string } | null = null;
  private readonly popup: maplibregl.Popup;
  /** True while focus is put back by script, which must not open a label. */
  private restoring = false;

  constructor(private readonly map: MaplibreMap) {
    this.popup = new maplibregl.Popup({
      closeButton: false,
      closeOnClick: false,
      maxWidth: "260px",
      className: "sd-map-tooltip",
    });
  }

  hideTip(): void {
    this.popup.remove();
  }

  destroy(): void {
    this.popup.remove();
    for (const stand of this.stands.values()) stand.marker.remove();
    for (const away of this.aways.values()) away.marker.remove();
    this.routeNote?.marker.remove();
    this.stands.clear();
    this.pins.clear();
    this.aways.clear();
    this.routeNote = null;
  }

  render(scene: Scene): void {
    const { map } = this;
    const frame = map.getContainer();
    const room: Size = { w: frame.clientWidth, h: frame.clientHeight };
    if (room.w === 0) return; // the view is hidden
    const focused = this.focusedPin();

    const spots: PinSpot[] = scene.pins.map((pin) => {
      const at = map.project([pin.lon, pin.lat]);
      return {
        id: pin.id, x: at.x, y: at.y, w: pin.size.w, h: pin.size.h,
        lat: pin.lat, lon: pin.lon, count: pin.count > 1, pin,
      };
    });
    // Leaning back, the camera can project a place behind it into the frame.
    const seen = map.getPitch() > 1 ? map.getBounds() : null;
    const near = (spot: PinSpot) =>
      (seen === null || seen.contains([spot.lon, spot.lat])) &&
      spot.x > -OUTSKIRTS && spot.x < room.w + OUTSKIRTS &&
      spot.y > -OUTSKIRTS && spot.y < room.h + OUTSKIRTS;
    const frames = [
      ...shareFrames(spots.filter(near), { cap: scene.cap, countSize: countSize(scene.rem) }),
      ...spots.filter((spot) => !near(spot)).map((spot) => ({
        members: [spot], x: spot.x, y: spot.y, w: spot.w, h: spot.h, collapsed: false,
      })),
    ];

    // 1. Stands and pins. Buttons move to their new stand before the old
    //    one goes, so a kept button is never thrown away with it.
    const stem = STEM * scene.rem;
    const shown = new Set<string>();
    const standing = new Set<string>();
    const placed: { stand: Stand; box: Box; members: PinSpec[] }[] = [];
    for (const entry of frames) {
      const lat = mean(entry.members.map((spot) => spot.lat));
      const lon = mean(entry.members.map((spot) => spot.lon));
      const inside = entry.members.map((spot) => spot.pin);
      const drawn = entry.collapsed ? [scene.countFor(inside, lat, lon)] : inside;
      const id = drawn.map((pin) => pin.id).sort().join("+");
      const stand = this.keepStand(id, lat, lon);
      standing.add(id);
      drawn.forEach((spec, index) => {
        shown.add(spec.id);
        const within = new Set(entry.collapsed ? inside.map((pin) => pin.id) : []);
        const pin = this.keepPin(spec, within);
        const picked = spec.id === scene.selected;
        pin.button.classList.toggle(
          "is-selected",
          picked || (scene.selected !== null && within.has(scene.selected)),
        );
        if (spec.count === 1) pin.button.setAttribute("aria-pressed", String(picked));
        const at = stand.row.children[index];
        if (at !== pin.button) stand.row.insertBefore(pin.button, at ?? null);
      });
      stand.host.classList.toggle(
        "is-selected",
        scene.selected !== null && inside.some((pin) => pin.id === scene.selected),
      );
      placed.push({
        stand,
        members: entry.collapsed ? [] : inside,
        box: boxAt(entry.x - entry.w / 2, entry.y - stem - entry.h, { w: entry.w, h: entry.h + stem }),
      });
    }
    // Pins further down the map stand in front of those behind them.
    [...placed]
      .sort((a, b) => a.box.bottom - b.box.bottom)
      .forEach(({ stand }, row) => stand.host.style.setProperty("--sd-row", String(row)));
    for (const [id, stand] of this.stands) {
      if (standing.has(id)) continue;
      stand.marker.remove();
      this.stands.delete(id);
    }
    for (const [id, pin] of this.pins) {
      if (shown.has(id)) continue;
      pin.button.remove();
      this.pins.delete(id);
    }
    if (focused !== null) this.restoreFocus(focused);

    // 2. Everything that needs a free spot, the most important first.
    const taken: Box[] = [...scene.keepOut, ...placed.map(({ box }) => box)];
    const notes = this.keepNotes(scene, placed, room);
    // Sizes are read once, after every callout is in the page.
    const sized = notes.map((entry) => ({
      ...entry,
      size: { w: entry.el.offsetWidth, h: entry.el.offsetHeight },
    }));
    const place = (entry: (typeof sized)[number]) => {
      // The selected pin wears a ring outside its frame.
      const gap = entry.selected ? 11 : 8;
      const spot = seat(entry.box, entry.size, room, taken.filter((box) => box !== entry.box), {
        gap, must: entry.selected,
      });
      entry.el.className = entry.el.className.replace(/ ?at-\w+/g, "");
      entry.el.classList.toggle("is-out", spot === null);
      if (spot === null) return;
      entry.el.classList.add(`at-${spot.side}`);
      taken.push(spot.box);
    };
    sized.filter((entry) => entry.selected).forEach(place);
    this.keepAways(scene, room, taken);
    sized.filter((entry) => !entry.selected).forEach(place);
    this.keepRouteNote(scene, room, taken);
  }

  // ── Pins and stands ─────────────────────────────────────────────────

  private keepStand(id: string, lat: number, lon: number): Stand {
    const kept = this.stands.get(id);
    if (kept !== undefined) {
      if (kept.lat !== lat || kept.lon !== lon) {
        kept.marker.setLngLat([lon, lat]);
        kept.lat = lat;
        kept.lon = lon;
      }
      return kept;
    }
    // MapLibre owns the host's transform, and would name and file it as a
    // button; the buttons are the pins inside it.
    const host = document.createElement("div");
    host.className = "sd-stand";
    host.setAttribute("role", "presentation");
    host.setAttribute("aria-label", "");
    const row = document.createElement("div");
    row.className = "sd-stand__row";
    const stem = document.createElement("span");
    stem.className = "sd-stand__stem";
    stem.style.height = `${STEM}rem`;
    host.append(row, stem);
    const marker = new maplibregl.Marker({ element: host, anchor: "bottom" })
      .setLngLat([lon, lat])
      .addTo(this.map);
    const stand: Stand = { marker, host, row, lat, lon, note: null };
    this.stands.set(id, stand);
    return stand;
  }

  private keepPin(spec: PinSpec, within: ReadonlySet<string>): LivePin {
    const kept = this.pins.get(spec.id);
    if (kept !== undefined) {
      const update = diffKeptMarker(kept.spec, spec);
      if (update.rebuildElement) kept.button.replaceChildren(spec.draw());
      if (update.rebindSpec) kept.button.setAttribute("aria-label", spec.label);
      // The handlers below read through the entry, so this is also what
      // makes the hover label and the click use current data.
      kept.spec = spec;
      kept.within = within;
      return kept;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = "sd-map-pin";
    button.setAttribute("aria-label", spec.label);
    button.appendChild(spec.draw());
    const pin: LivePin = { button, spec, within };
    this.bindTip(button, () => pin.spec.tip(), () => {
      const stand = button.closest<HTMLElement>(".sd-stand");
      const open = stand?.querySelector(".sd-note:not(.is-out)") ?? null;
      return open === null || !button.classList.contains("is-selected");
    });
    button.addEventListener("click", () => {
      this.hideTip();
      pin.spec.onPick();
    });
    this.pins.set(spec.id, pin);
    return pin;
  }

  /** The hover label, for the pointer and the keyboard alike. */
  private bindTip(button: HTMLElement, content: () => HTMLElement, wanted: () => boolean): void {
    const show = () => {
      if (this.restoring || !wanted()) return;
      // Over the middle of this pin, clear of it whichever way it opens.
      const frame = this.map.getContainer().getBoundingClientRect();
      const box = button.getBoundingClientRect();
      const x = box.left + box.width / 2 - frame.left;
      const rise = box.height + 10;
      this.popup
        .setOffset({
          bottom: [0, -rise], "bottom-left": [0, -rise], "bottom-right": [0, -rise],
          top: [0, 10], "top-left": [0, 10], "top-right": [0, 10],
          left: [box.width / 2 + 10, -box.height / 2],
          right: [-box.width / 2 - 10, -box.height / 2],
          center: [0, 0],
        })
        .setLngLat(this.map.unproject([x, box.bottom - frame.top]))
        .setDOMContent(content())
        .addTo(this.map);
    };
    button.addEventListener("mouseenter", show);
    button.addEventListener("mouseleave", () => this.hideTip());
    button.addEventListener("focus", () => {
      if (button.matches(":focus-visible")) show();
    });
    button.addEventListener("blur", () => this.hideTip());
  }

  private focusedPin(): string | null {
    const active = document.activeElement;
    for (const [id, pin] of this.pins) if (pin.button === active) return id;
    return null;
  }

  /** Moving a button in the page drops its focus; so does folding it into a count. */
  private restoreFocus(id: string): void {
    const target =
      this.pins.get(id) ?? [...this.pins.values()].find((pin) => pin.within.has(id));
    if (target === undefined || target.button === document.activeElement) return;
    this.restoring = true;
    target.button.focus({ preventScroll: true });
    this.restoring = false;
  }

  // ── Callouts ────────────────────────────────────────────────────────

  /** One callout a stand at most: the selected pin's, else a live game's. */
  private keepNotes(
    scene: Scene,
    placed: readonly { stand: Stand; box: Box; members: PinSpec[] }[],
    room: Size,
  ): { el: HTMLElement; box: Box; selected: boolean }[] {
    const out: { el: HTMLElement; box: Box; selected: boolean }[] = [];
    const whole = boxAt(0, 0, room);
    for (const { stand, box, members } of placed) {
      const picked = members.find((pin) => pin.id === scene.selected);
      const note = overlaps(box, whole)
        ? picked !== undefined
          ? picked.selectedNote
          : (members.find((pin) => pin.note !== null)?.note ?? null)
        : null;
      const selected = picked !== undefined;
      const sig = note === null ? "" : `${selected}|${note.kind}|${note.head}|${note.sub}`;
      if (stand.note !== null && stand.note.sig !== sig) {
        stand.note.el.remove();
        stand.note = null;
      }
      if (note === null) continue;
      if (stand.note === null) {
        const el = createNoteElement(note, selected);
        // What it says is in the pin's name and the panel.
        el.setAttribute("aria-hidden", "true");
        stand.host.appendChild(el);
        stand.note = { el, sig };
      }
      out.push({ el: stand.note.el, box, selected });
    }
    return out;
  }

  // ── Travel ──────────────────────────────────────────────────────────

  private keepAways(scene: Scene, room: Size, taken: Box[]): void {
    const wanted = new Set(scene.aways.map((away) => away.id));
    for (const [id, live] of this.aways) {
      if (wanted.has(id)) continue;
      live.marker.remove();
      this.aways.delete(id);
    }
    for (const away of scene.aways) {
      const sig = `${away.code}|${away.color ?? ""}|${away.lat},${away.lon}|${away.label}`;
      let live = this.aways.get(away.id);
      if (live !== undefined && live.sig !== sig) {
        live.marker.remove();
        live = undefined;
      }
      if (live === undefined) {
        const host = document.createElement("button");
        host.type = "button";
        host.className = "sd-map-pin sd-map-away";
        host.setAttribute("aria-label", away.label);
        host.appendChild(createAwayElement(away.code, away.color));
        const marker = new maplibregl.Marker({ element: host })
          .setLngLat([away.lon, away.lat])
          .addTo(this.map);
        const entry: LiveMark = {
          marker, host, sig,
          onPick: away.onPick,
          tip: () => createAwayTooltipElement(away.team, away.venue),
        };
        this.bindTip(host, () => entry.tip(), () => true);
        host.addEventListener("click", () => {
          this.hideTip();
          entry.onPick();
        });
        this.aways.set(away.id, entry);
        live = entry;
      }
      live.onPick = away.onPick;
      const size = { w: live.host.offsetWidth, h: live.host.offsetHeight };
      const spot = nudge(this.map.project([away.lon, away.lat]), size, room, taken);
      live.host.classList.toggle("is-out", spot === null);
      if (spot === null) continue;
      live.marker.setOffset([spot.dx, spot.dy]);
      taken.push(spot.box);
    }
  }

  private keepRouteNote(scene: Scene, room: Size, taken: Box[]): void {
    const { route } = scene;
    const sig = route === null ? "" : `${route.note.head}|${route.note.sub}`;
    if (this.routeNote !== null && this.routeNote.sig !== sig) {
      this.routeNote.marker.remove();
      this.routeNote = null;
    }
    if (route === null) return;
    if (this.routeNote === null) {
      const host = document.createElement("div");
      host.className = "sd-route-note";
      host.setAttribute("aria-hidden", "true");
      host.setAttribute("role", "presentation");
      host.appendChild(createNoteElement(route.note, false));
      const marker = new maplibregl.Marker({ element: host })
        .setLngLat([route.lon, route.lat])
        .addTo(this.map);
      this.routeNote = { marker, host, sig };
    }
    const { marker, host } = this.routeNote;
    marker.setLngLat([route.lon, route.lat]);
    const size = { w: host.offsetWidth, h: host.offsetHeight };
    const at = this.map.project([route.lon, route.lat]);
    // Under the route, or over it: never on the line it names.
    const spot = [1, -1]
      .map((way) => {
        const dy = way * (size.h / 2 + 22);
        return { dy, box: boxAt(at.x - size.w / 2, at.y + dy - size.h / 2, size) };
      })
      .find(
        ({ box }) =>
          box.left > 4 && box.top > 4 && box.right < room.w - 4 && box.bottom < room.h - 4 &&
          !taken.some((other) => overlaps(box, other, 3)),
      );
    host.classList.toggle("is-out", spot === undefined);
    if (spot === undefined) return;
    marker.setOffset([0, spot.dy]);
    taken.push(spot.box);
  }
}

/** The drawing half of a spec, for the pins that show a face. */
export function faceSpec(
  face: PinFace,
  compact: boolean,
  size: Size,
): Pick<PinSpec, "size" | "draw" | "elementSig"> {
  return {
    size,
    draw: () => createPinElement(face, compact),
    elementSig: `${compact ? 1 : 0}|${JSON.stringify(face)}`,
  };
}
