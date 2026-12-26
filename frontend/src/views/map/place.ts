/**
 * Where things go on the map, in the pixels of its frame: which pins have to
 * share a frame, which side of a pin its callout fits on, and the camera
 * that shows every pin clear of the controls. Pure geometry, so it is
 * unit-tested without MapLibre or a DOM.
 */

export interface Size {
  w: number;
  h: number;
}

export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export function boxAt(left: number, top: number, size: Size): Box {
  return { left, top, right: left + size.w, bottom: top + size.h };
}

export function overlaps(a: Box, b: Box, gap = 0): boolean {
  return (
    a.left < b.right + gap &&
    b.left < a.right + gap &&
    a.top < b.bottom + gap &&
    b.top < a.bottom + gap
  );
}

function overlapArea(a: Box, b: Box): number {
  const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
  const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
  return w > 0 && h > 0 ? w * h : 0;
}

// ── Pins that share a frame ─────────────────────────────────────────────

/** A pin standing on the map: its ground point and the size it is drawn at. */
export interface Spot extends Size {
  id: string;
  x: number;
  y: number;
  lat: number;
  lon: number;
  /** Already a count of several pins, which never sits beside another. */
  count: boolean;
}

export interface Frame<T extends Spot> extends Size {
  /** West to east. */
  members: T[];
  x: number;
  y: number;
  /** Too many to set side by side: drawn as one count that opens on click. */
  collapsed: boolean;
}

/**
 * How much of a pin another may cover: its rule and the air beside it. The tag
 * that says when is the bottom third, and the pin in front covers that first.
 */
const SLACK = 0.1;

/** Under this many degrees no zoom pulls two pins apart (one arena, two clubs). */
const SAME_PLACE_DEG = 0.0012;

function samePlace(members: readonly Spot[]): boolean {
  const [first] = members;
  return members.every(
    (spot) =>
      Math.abs(spot.lat - first.lat) < SAME_PLACE_DEG &&
      Math.abs(spot.lon - first.lon) < SAME_PLACE_DEG,
  );
}

function hides(a: Frame<Spot>, b: Frame<Spot>): boolean {
  const reach = (a.w + b.w) / 2 - SLACK * Math.min(a.w, b.w);
  // Pins stand on their ground point, so both boxes hang from their y.
  const depth = (1 - SLACK) * Math.min(a.h, b.h);
  return Math.abs(a.x - b.x) < reach && Math.abs(a.y - b.y) < depth;
}

/**
 * Pins that would hide one another at this zoom are set side by side in one
 * frame (two arenas in Los Angeles), or become a count once there are more
 * than `cap` of them. Pins on the same spot are never collapsed: zooming in
 * could not open the count again.
 */
export function shareFrames<T extends Spot>(
  spots: readonly T[],
  { cap, countSize }: { cap: number; countSize: Size },
): Frame<T>[] {
  const build = (members: T[]): Frame<T> => {
    const mean = (of: (spot: T) => number) =>
      members.reduce((sum, spot) => sum + of(spot), 0) / members.length;
    const collapsed =
      members.length > 1 &&
      (members.some((spot) => spot.count) ||
        (members.length > cap && !samePlace(members)));
    const size = collapsed
      ? countSize
      : {
          w: members.reduce((sum, spot) => sum + spot.w, 0),
          h: Math.max(...members.map((spot) => spot.h)),
        };
    return { members, x: mean((s) => s.x), y: mean((s) => s.y), collapsed, ...size };
  };
  const order = (a: T, b: T) => a.x - b.x || (a.id < b.id ? -1 : 1);

  const frames = [...spots].sort(order).map((spot) => build([spot]));
  for (let i = 0; i < frames.length; i += 1) {
    const j = frames.findIndex((other, at) => at > i && hides(frames[i], other));
    if (j === -1) continue;
    const members = [...frames[i].members, ...frames[j].members].sort(order);
    frames.splice(j, 1);
    frames.splice(i, 1);
    // The merged frame has moved and grown: look at everything again.
    frames.unshift(build(members));
    i = -1;
  }
  return frames;
}

// ── Callouts ────────────────────────────────────────────────────────────

export type Side = "left" | "right" | "above" | "below";
const SIDES: readonly Side[] = ["left", "right", "above", "below"];

function sideBox(host: Box, note: Size, side: Side, gap: number): Box {
  const centred = (host.left + host.right - note.w) / 2;
  switch (side) {
    case "left":
      return boxAt(host.left - gap - note.w, host.top, note);
    case "right":
      return boxAt(host.right + gap, host.top, note);
    case "above":
      return boxAt(centred, host.top - gap - note.h, note);
    case "below":
      return boxAt(centred, host.bottom + gap, note);
  }
}

function inRoom(box: Box, room: Size, edge = 4): boolean {
  return (
    box.left >= edge &&
    box.top >= edge &&
    box.right <= room.w - edge &&
    box.bottom <= room.h - edge
  );
}

/**
 * The side of a pin its callout fits on: inside the frame and clear of
 * everything already there. Null when there is none, and the callout is left
 * out, since the pin itself says enough. `must` (the selected pin) takes the
 * least covered side instead.
 */
export function seat(
  host: Box,
  note: Size,
  room: Size,
  taken: readonly Box[],
  { gap = 8, must = false }: { gap?: number; must?: boolean } = {},
): { side: Side; box: Box } | null {
  const options = SIDES.map((side) => ({
    side,
    box: sideBox(host, note, side, gap),
  }));
  const free = options.find(
    ({ box }) => inRoom(box, room) && !taken.some((other) => overlaps(box, other, 3)),
  );
  if (free !== undefined || !must) return free ?? null;
  const cost = ({ box }: { box: Box }) =>
    (inRoom(box, room) ? 0 : 1e6) +
    taken.reduce((sum, other) => sum + overlapArea(box, other), 0);
  return options.reduce((best, option) => (cost(option) < cost(best) ? option : best));
}

/** Further than this from its point, a mark would say another place. */
const NUDGE_REACH = 44;
const NUDGE_STEP = 4;
const NUDGE_WAYS = 16;

/**
 * How far to shift a small mark off its point so that no pin covers it: not
 * at all when it is clear there, else to the nearest free spot around it.
 * Null when there is none near enough to still mean the place.
 */
export function nudge(
  at: { x: number; y: number },
  mark: Size,
  room: Size,
  taken: readonly Box[],
): { dx: number; dy: number; box: Box } | null {
  for (let reach = 0; reach <= NUDGE_REACH; reach += NUDGE_STEP) {
    const ways = reach === 0 ? 1 : NUDGE_WAYS;
    for (let way = 0; way < ways; way += 1) {
      // From straight up, clockwise.
      const angle = (way / ways) * 2 * Math.PI;
      const dx = Math.round(reach * Math.sin(angle));
      const dy = 0 - Math.round(reach * Math.cos(angle));
      const box = boxAt(at.x + dx - mark.w / 2, at.y + dy - mark.h / 2, mark);
      if (inRoom(box, room, 2) && !taken.some((other) => overlaps(box, other, 1))) {
        return { dx, dy, box };
      }
    }
  }
  return null;
}

// ── Framing every pin ───────────────────────────────────────────────────

export interface Padding {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

/** MapLibre's world is 512px wide at zoom 0. */
const WORLD = 512;

/** Web Mercator, 0..1 across the world. */
function mercator(lon: number, lat: number): [number, number] {
  const sin = Math.sin((Math.max(-85, Math.min(85, lat)) * Math.PI) / 180);
  return [
    (lon + 180) / 360,
    0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI),
  ];
}

function unmercator(x: number, y: number): [number, number] {
  return [
    x * 360 - 180,
    (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI,
  ];
}

export interface Camera {
  center: [number, number];
  zoom: number;
}

/**
 * The flat, north-up camera that shows every pin, whole and clear of the
 * controls drawn over the map. The plain padding is tried first; when a pin
 * would land under a control, so is the padding that keeps that whole edge
 * clear, and the view covering the fewest pins wins, the closer one on a tie.
 */
export function frameAll(
  points: readonly { lat: number; lon: number }[],
  room: Size,
  padding: Padding,
  keepOut: readonly Box[],
  pin: Size,
  maxZoom: number,
): Camera | null {
  if (points.length === 0 || room.w <= 0 || room.h <= 0) return null;
  const world = points.map((point) => mercator(point.lon, point.lat));
  const xs = world.map(([x]) => x);
  const ys = world.map(([, y]) => y);
  const west = Math.min(...xs);
  const east = Math.max(...xs);
  const north = Math.min(...ys);
  const south = Math.max(...ys);

  const view = (pad: Padding) => {
    const across = Math.max(40, room.w - pad.left - pad.right);
    const down = Math.max(40, room.h - pad.top - pad.bottom);
    const zoom = Math.max(
      0,
      Math.min(
        maxZoom,
        east > west ? Math.log2(across / ((east - west) * WORLD)) : maxZoom,
        south > north ? Math.log2(down / ((south - north) * WORLD)) : maxZoom,
      ),
    );
    const scale = WORLD * 2 ** zoom;
    const cx = (west + east) / 2 - (pad.left - pad.right) / 2 / scale;
    const cy = (north + south) / 2 - (pad.top - pad.bottom) / 2 / scale;
    const covered = world.filter(([x, y]) => {
      const left = (x - cx) * scale + room.w / 2 - pin.w / 2;
      const top = (y - cy) * scale + room.h / 2 - pin.h;
      const box = boxAt(left, top, pin);
      return keepOut.some((control) => overlaps(box, control, 4));
    }).length;
    return { center: unmercator(cx, cy), zoom, covered };
  };

  const tries = [padding];
  for (const control of keepOut) {
    const toRight = room.w - control.left + pin.w / 2 + 6;
    const toLeft = control.right + pin.w / 2 + 6;
    if (control.left > room.w / 2) {
      tries.push({ ...padding, right: Math.max(padding.right, toRight) });
    } else {
      tries.push({ ...padding, left: Math.max(padding.left, toLeft) });
    }
    if (control.top > room.h / 2) {
      tries.push({
        ...padding,
        bottom: Math.max(padding.bottom, room.h - control.top + 8),
      });
    } else {
      tries.push({
        ...padding,
        top: Math.max(padding.top, control.bottom + pin.h + 8),
      });
    }
  }
  const best = tries
    .map(view)
    .reduce((a, b) =>
      b.covered < a.covered || (b.covered === a.covered && b.zoom > a.zoom + 1e-6)
        ? b
        : a,
    );
  return { center: best.center, zoom: best.zoom };
}
