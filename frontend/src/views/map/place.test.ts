/** Where pins, callouts and the camera go: the geometry behind the map. */
import { describe, expect, it } from "vitest";

import { boxAt, frameAll, nudge, overlaps, seat, shareFrames, type Spot } from "./place";

const PIN = { w: 46, h: 62 };
const COUNT = { w: 40, h: 50 };
const ROOM = { w: 900, h: 600 };
const spot = (id: string, x: number, y: number, more: Partial<Spot> = {}): Spot => ({
  id, x, y, lat: y / 10, lon: x / 10, count: false, ...PIN, ...more,
});
const ids = (spots: readonly Spot[], cap = 2) =>
  shareFrames(spots, { cap, countSize: COUNT }).map((frame) => ({
    of: frame.members.map((member) => member.id).join("+"),
    collapsed: frame.collapsed,
  }));

describe("shareFrames", () => {
  it("leaves pins alone that only touch", () => {
    expect(ids([spot("a", 100, 100), spot("b", 142, 100)])).toHaveLength(2);
  });
  it("never leaves the tag of the pin behind covered", () => {
    // The tag is the bottom 19px of a 53px pin, and its rule the last 2.
    const kc = { w: 46, h: 53 };
    const behind = (y: number) => ids([spot("kc", 100, 100, kc), spot("dal", 86, y, kc)]);
    expect(behind(139)).toEqual([{ of: "dal+kc", collapsed: false }]);
    expect(behind(146)).toHaveLength(1);
    expect(behind(149)).toHaveLength(2);
  });
  it("sets two that hide one another side by side, west to east", () => {
    expect(ids([spot("lad", 110, 100), spot("lar", 100, 104)])).toEqual([
      { of: "lar+lad", collapsed: false },
    ]);
  });
  it("counts them past the cap", () => {
    const three = [spot("a", 100, 100), spot("b", 105, 100), spot("c", 110, 100)];
    expect(ids(three)).toEqual([{ of: "a+b+c", collapsed: true }]);
    expect(ids(three, 3)).toEqual([{ of: "a+b+c", collapsed: false }]);
  });
  it("never counts pins on one spot, which no zoom could open", () => {
    const same = { lat: 40.75, lon: -73.99 };
    const arena = ["a", "b", "c"].map((id) => spot(id, 100, 100, same));
    expect(ids(arena)).toEqual([{ of: "a+b+c", collapsed: false }]);
  });
  it("folds a pin into a count it stands on", () => {
    expect(ids([spot("n", 100, 100, { count: true }), spot("a", 104, 100)])).toEqual([
      { of: "n+a", collapsed: true },
    ]);
  });
  it("looks again once a frame has grown over a third pin", () => {
    // c is clear of b alone, but not of the frame a and b make together.
    expect(ids([spot("a", 100, 100), spot("b", 116, 100), spot("c", 156, 100)], 3)).toHaveLength(1);
  });
  it("gives the same frames whatever order the pins come in", () => {
    const spots = [spot("a", 100, 100), spot("b", 110, 100), spot("c", 300, 90), spot("d", 306, 90)];
    expect(ids([...spots].reverse())).toEqual(ids(spots));
  });
});

describe("seat", () => {
  const note = { w: 120, h: 40 };
  const host = boxAt(400, 300, PIN);
  it("takes the left, then the right when the left is taken", () => {
    expect(seat(host, note, ROOM, [])?.side).toBe("left");
    expect(seat(host, note, ROOM, [boxAt(300, 300, PIN)])?.side).toBe("right");
  });
  it("stays inside the frame", () => {
    expect(seat(boxAt(10, 300, PIN), note, ROOM, [])?.side).toBe("right");
  });
  it("is left out when it fits nowhere, unless it is the selected pin's", () => {
    const wall = [boxAt(0, 0, ROOM)];
    expect(seat(host, note, ROOM, wall)).toBeNull();
    expect(seat(host, note, ROOM, wall, { must: true })).not.toBeNull();
  });
  it("covers as little as it can when it must cover something", () => {
    const taken = [
      boxAt(270, 290, { w: 125, h: 80 }), // left
      boxAt(395, 200, { w: 60, h: 95 }), // above
      boxAt(380, 365, { w: 90, h: 60 }), // below
      boxAt(570, 335, { w: 60, h: 40 }), // a corner of the right
    ];
    expect(seat(host, note, ROOM, taken, { must: true })?.side).toBe("right");
  });
});

describe("nudge", () => {
  const mark = { w: 36, h: 28 };
  it("leaves a clear mark on its point", () => {
    expect(nudge({ x: 200, y: 200 }, mark, ROOM, [])).toMatchObject({ dx: 0, dy: 0 });
  });
  it("moves off a pin by no more than it needs", () => {
    const pin = boxAt(190, 160, PIN);
    const moved = nudge({ x: 200, y: 200 }, mark, ROOM, [pin]);
    expect(moved).not.toBeNull();
    expect(overlaps(moved!.box, pin)).toBe(false);
    expect(Math.hypot(moved!.dx, moved!.dy)).toBeLessThan(45);
  });
  it("gives up rather than stand for somewhere else", () => {
    expect(nudge({ x: 200, y: 200 }, mark, ROOM, [boxAt(100, 100, { w: 200, h: 200 })])).toBeNull();
  });
});

describe("frameAll", () => {
  const padding = { top: 90, right: 50, bottom: 50, left: 50 };
  const LA = { lat: 33.95, lon: -118.34 };
  const BOSTON = { lat: 42.36, lon: -71.06 };
  /** Where a point lands in the frame, by the same projection MapLibre uses. */
  const land = (camera: { center: [number, number]; zoom: number }, at: { lat: number; lon: number }) => {
    const scale = 512 * 2 ** camera.zoom;
    const y = (lat: number) => Math.asinh(Math.tan((lat * Math.PI) / 180)) / (2 * Math.PI);
    return {
      x: ((at.lon - camera.center[0]) / 360) * scale + ROOM.w / 2,
      y: (y(camera.center[1]) - y(at.lat)) * scale + ROOM.h / 2,
    };
  };
  it("shows every pin inside the padding", () => {
    const camera = frameAll([LA, BOSTON], ROOM, padding, [], PIN, 9)!;
    for (const point of [LA, BOSTON]) {
      const at = land(camera, point);
      expect(at.x).toBeGreaterThanOrEqual(padding.left - 1);
      expect(at.x).toBeLessThanOrEqual(ROOM.w - padding.right + 1);
      expect(at.y).toBeGreaterThanOrEqual(padding.top - 1);
      expect(at.y).toBeLessThanOrEqual(ROOM.h - padding.bottom + 1);
    }
  });
  it("keeps a pin out from under a control", () => {
    const zoom = boxAt(ROOM.w - 56, 0, { w: 44, h: 500 });
    const plain = land(frameAll([LA, BOSTON], ROOM, padding, [], PIN, 9)!, BOSTON);
    const clear = land(frameAll([LA, BOSTON], ROOM, padding, [zoom], PIN, 9)!, BOSTON);
    expect(plain.x + PIN.w / 2).toBeGreaterThan(zoom.left);
    expect(clear.x + PIN.w / 2).toBeLessThan(zoom.left);
  });
  it("does not dive to the street for one pin", () => {
    const camera = frameAll([BOSTON], ROOM, padding, [], PIN, 9)!;
    expect(camera.zoom).toBe(9);
  });
  it("has no camera without pins or room", () => {
    expect(frameAll([], ROOM, padding, [], PIN, 9)).toBeNull();
    expect(frameAll([LA], { w: 0, h: 0 }, padding, [], PIN, 9)).toBeNull();
  });
});
