/** When pins become counts, and what a count says of them. */
import { describe, expect, it, vi } from "vitest";
import type { Map as MaplibreMap } from "maplibre-gl";

import { CLUSTER_MIN_MARKERS, clusterIndex, clustersInView } from "./clusters";
import type { PinSpec } from "./pinLayer";

vi.mock("maplibre-gl", () => ({ default: {} }));

const pin = (i: number, followed = false): PinSpec => ({
  id: `p${i}`, lat: 30 + (i % 12), lon: -120 + Math.floor(i / 12) * 4, label: `Pin ${i}`,
  followed, count: 1, onPick: () => {}, sig: `${i}`, elementSig: `${i}`,
  size: { w: 46, h: 62 }, draw: () => null as never, tip: () => null as never,
  note: null, selectedNote: null,
});
const mapAt = (zoom: number) =>
  ({
    getZoom: () => zoom,
    getBounds: () => ({
      getWest: () => -180, getSouth: () => -80, getEast: () => 180, getNorth: () => 80,
    }),
  }) as unknown as MaplibreMap;
const pins = (count: number) => Array.from({ length: count }, (_, i) => pin(i, i === 0));
const view = (zoom: number, list: PinSpec[], open = vi.fn()) =>
  clustersInView(mapAt(zoom), clusterIndex(list)!, new Map(list.map((p) => [p.id, p])), {
    mode: "stadiums", rem: 16, open,
  });

describe("clusterIndex", () => {
  it("is used only past the threshold", () => {
    expect(clusterIndex(pins(CLUSTER_MIN_MARKERS))).toBeNull();
    expect(clusterIndex(pins(CLUSTER_MIN_MARKERS + 1))).not.toBeNull();
  });
});

describe("clustersInView", () => {
  it("counts every pin once, and each one alone when close", () => {
    const list = pins(120);
    const far = view(2, list);
    expect(far.length).toBeLessThan(40);
    expect(far.reduce((sum, spec) => sum + (spec.count), 0)).toBe(120);
    expect(view(15, list)).toHaveLength(120);
  });
  it("marks the count that holds a team of yours", () => {
    const mine = view(2, pins(120)).filter((spec) => spec.followed);
    expect(mine).toHaveLength(1);
    expect(mine[0].label).toMatch(/including teams you follow, zoom in$/);
  });
  it("opens where it comes apart", () => {
    const open = vi.fn();
    const count = view(2, pins(120), open).find((spec) => spec.count > 1)!;
    count.onPick();
    expect(open).toHaveBeenCalledWith([count.lon, count.lat], expect.any(Number));
    expect(open.mock.calls[0][1]).toBeGreaterThan(2);
  });
});
