/**
 * The camera's tilt follows the basemap: the atlas lies flat with north up,
 * the streets lean back so the buildings stand.
 *
 * Moves the app makes itself (a fly-in, the flight, the tour, framing the
 * pins) say how they want to land. This covers the person zooming by hand,
 * who would otherwise see 3D buildings from straight above, or carry a tilt
 * back out to a map drawn to lie flat.
 */
import type { Map as MaplibreMap, MapLibreEvent } from "maplibre-gl";

export const STREET_PITCH = 55;
/** 3D buildings start here (`building-3d` in atlas.ts). */
const STREET_ZOOM = 14;
/** Below this only borders and names are left. */
const ATLAS_ZOOM = 11;
const TILT_MS = 500;

/** The tilt a camera landing at `zoom` should have. */
export function pitchAt(zoom: number): number {
  return zoom >= STREET_ZOOM ? STREET_PITCH : 0;
}

type Band = "atlas" | "streets";

/** Which map a zoom is in; null in between, where either tilt is fine. */
function bandAt(zoom: number): Band | null {
  if (zoom >= STREET_ZOOM) return "streets";
  return zoom < ATLAS_ZOOM ? "atlas" : null;
}

/**
 * Ease to a band's tilt once, when a hand-made move first settles in it. A
 * tilt the person sets themselves inside a band is theirs and stays. Returns
 * the detach function.
 */
export function followTilt(map: MaplibreMap): () => void {
  // The band whose tilt was last reached. Set on arrival, not on departure:
  // an ease cut short by more scrolling has to be offered again.
  let settled: Band | null = null;
  const onMoveEnd = (event: MapLibreEvent) => {
    const band = bandAt(map.getZoom());
    if (band === null) return;
    const pitch = band === "streets" ? STREET_PITCH : 0;
    if (Math.abs(map.getPitch() - pitch) < 1) settled = band;
    if (band === settled || event.originalEvent === undefined) return;
    map.easeTo({
      pitch,
      // North goes back up on the atlas; among streets the heading is kept.
      ...(band === "atlas" ? { bearing: 0 } : {}),
      duration: TILT_MS,
      essential: false,
    });
  };
  map.on("moveend", onMoveEnd);
  return () => {
    map.off("moveend", onMoveEnd);
  };
}
