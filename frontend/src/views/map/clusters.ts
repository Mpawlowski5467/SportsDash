/**
 * Counts: many venues as one number.
 *
 * DOM markers (one positioned element per pin, moved on every camera change)
 * get janky in the low hundreds, which is what following whole leagues
 * produces. Above CLUSTER_MIN_MARKERS the pins are indexed with supercluster
 * and only the current view's counts and pins are drawn. Below it every pin
 * is drawn, and the few that would hide one another are folded by
 * `shareFrames`, into the same count.
 */
import Supercluster from "supercluster";
import maplibregl, { type Map as MaplibreMap } from "maplibre-gl";

import { clusterMarkerLabel } from "./labels";
import { countSize, createCountElement, createCountTooltipElement } from "./markers";
import type { MapMode } from "./model";
import type { PinSpec } from "./pinLayer";
import { pitchAt } from "./tilt";

/** 80 keeps the common "your teams + the World Cup" set un-clustered. */
export const CLUSTER_MIN_MARKERS = 80;
/** How close two pins must be to merge at a zoom, in px. */
const CLUSTER_RADIUS = 60;
/** Above this zoom every pin is shown on its own. */
const CLUSTER_MAX_ZOOM = 14;
/** Don't open a count past this zoom on click (street level is too deep). */
const EXPAND_MAX_ZOOM = 16;

/** Per-point properties indexed by supercluster (one per pin). */
interface PointProps {
  pinId: string;
  /** 1 if this pin is a followed team, else 0 (summed into followedCount). */
  followed: number;
}
interface CountProps {
  followedCount: number;
}

export type ClusterIndex = Supercluster<PointProps, CountProps>;

/** The index for this many pins, or null when there are few enough to draw. */
export function clusterIndex(pins: readonly PinSpec[]): ClusterIndex | null {
  if (pins.length <= CLUSTER_MIN_MARKERS) return null;
  const index = new Supercluster<PointProps, CountProps>({
    radius: CLUSTER_RADIUS,
    maxZoom: CLUSTER_MAX_ZOOM,
    map: (props) => ({ followedCount: props.followed }),
    reduce: (acc, props) => {
      acc.followedCount += props.followedCount;
    },
  });
  index.load(
    pins.map((pin) => ({
      type: "Feature",
      properties: { pinId: pin.id, followed: pin.followed ? 1 : 0 },
      geometry: { type: "Point", coordinates: [pin.lon, pin.lat] },
    })),
  );
  return index;
}

interface CountInput {
  id: string;
  count: number;
  followed: boolean;
  lat: number;
  lon: number;
  mode: MapMode;
  rem: number;
  onPick: () => void;
}

/** A count is a pin like any other, except that picking it only zooms in. */
export function countSpec({
  id, count, followed, lat, lon, mode, rem, onPick,
}: CountInput): PinSpec {
  const label = clusterMarkerLabel(count, followed, mode);
  return {
    id, lat, lon, label, followed, count, onPick,
    sig: `${label}|${lon},${lat}`,
    elementSig: `${count}|${followed ? 1 : 0}`,
    size: countSize(rem),
    draw: () => createCountElement(count, followed),
    tip: () => createCountTooltipElement(count, followed, mode),
    note: null,
    selectedNote: null,
  };
}

/** Zoom to where a count comes apart, but always at least one level in. */
export function openCount(
  map: MaplibreMap,
  center: [number, number],
  zoom: number,
  reducedMotion: boolean,
): void {
  const target = Math.min(Math.max(zoom, map.getZoom() + 1), EXPAND_MAX_ZOOM);
  map.easeTo({
    center,
    zoom: target,
    pitch: pitchAt(target),
    duration: reducedMotion ? 0 : 600,
    essential: false,
  });
}

/** Open a count folded by the layout, which knows its pins and not a zoom. */
export function openMembers(
  map: MaplibreMap,
  members: readonly PinSpec[],
  reducedMotion: boolean,
): void {
  const bounds = new maplibregl.LngLatBounds();
  for (const pin of members) bounds.extend([pin.lon, pin.lat]);
  const zoom = map.cameraForBounds(bounds, { padding: 90 })?.zoom ?? 0;
  const { lng, lat } = bounds.getCenter();
  openCount(map, [lng, lat], zoom, reducedMotion);
}

/** What to draw at this camera: single pins, and counts for the rest. */
export function clustersInView(
  map: MaplibreMap,
  index: ClusterIndex,
  pinById: ReadonlyMap<string, PinSpec>,
  { mode, rem, open }: {
    mode: MapMode;
    rem: number;
    open: (center: [number, number], zoom: number) => void;
  },
): PinSpec[] {
  const b = map.getBounds();
  const zoom = Math.floor(map.getZoom());
  const out: PinSpec[] = [];
  for (const feature of index.getClusters(
    [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()],
    zoom,
  )) {
    const [lon, lat] = feature.geometry.coordinates;
    const props = feature.properties;
    if ("cluster" in props) {
      const clusterId = props.cluster_id;
      out.push(
        countSpec({
          id: `cluster:${clusterId}`,
          count: props.point_count,
          followed: props.followedCount > 0,
          lat, lon, mode, rem,
          onPick: () => open([lon, lat], index.getClusterExpansionZoom(clusterId)),
        }),
      );
    } else {
      const pin = pinById.get(props.pinId);
      if (pin !== undefined) out.push(pin);
    }
  }
  return out;
}
