/**
 * The Box Score basemap: a flat atlas that opens into streets.
 *
 * Zoomed out it is the mockup's map: white land, pale water, an inked coast,
 * state and country lines, spaced capitals for regions and square dots for
 * cities. Past z10 the roads arrive, past z14 the 3D buildings, so a stadium
 * fly-in still lands in a real city.
 *
 * It draws the same free, keyless OpenFreeMap vector tiles (OpenMapTiles
 * schema) the provider's own styles draw; only the style is ours. Everything
 * that differs between themes is PAINT, never structure, so `paintAtlas` can
 * recolour the live map without a `setStyle`, which would tear down the
 * travel arcs, the flight's route and the satellite layer added on top.
 */
import type {
  ExpressionSpecification,
  FilterSpecification,
  LayerSpecification,
  Map as MaplibreMap,
  StyleSpecification,
} from "maplibre-gl";
import type { ThemeId } from "../../lib/theme";
import type { BasemapId } from "./basemap";

/** What the basemap can look like: a theme, or labels and lines over imagery. */
export type AtlasLook = ThemeId | "satellite";

export function atlasLook(theme: ThemeId, basemap: BasemapId): AtlasLook {
  return basemap === "satellite" ? "satellite" : theme;
}

export interface AtlasColors {
  land: string;
  water: string;
  /** Parks and woods, seen only at street level. */
  green: string;
  coast: string;
  country: string;
  region: string;
  /** Region, town and suburb names. */
  label: string;
  /** City, country, sea and street names. */
  labelStrong: string;
  /** Behind the names, so a border or a road never runs through one. */
  halo: string;
  /** The hole in a city's square dot. */
  dot: string;
  roadMajor: string;
  roadMid: string;
  roadMinor: string;
  building: string;
  /** Travel arcs: a dashed route in the ink of the look. */
  route: string;
}

/**
 * Light is the mockup's palette, with region names one step darker than its
 * #5e6875: that grey is 4.4:1 where a name runs over water, and text here is
 * held to 4.5:1. Dark and High contrast are the same map on their own sheets.
 * Satellite is white on imagery whatever the theme, as imagery has no theme.
 */
export const ATLAS_COLORS: Readonly<Record<AtlasLook, AtlasColors>> = {
  light: {
    land: "#ffffff",
    water: "#dce3ea",
    green: "#f1f2f4",
    coast: "#5e6875",
    country: "#8b95a1",
    region: "#b7bec8",
    label: "#596370",
    labelStrong: "#3b444f",
    halo: "#ffffff",
    dot: "#ffffff",
    roadMajor: "#b7bec8",
    roadMid: "#d3d8df",
    roadMinor: "#e4e7eb",
    building: "#d9dde3",
    route: "#101418",
  },
  dark: {
    land: "#1b2128",
    water: "#0b0e12",
    green: "#20272f",
    coast: "#8b95a1",
    country: "#5e6875",
    region: "#3a424c",
    label: "#8b95a1",
    labelStrong: "#b4bcc7",
    halo: "#1b2128",
    dot: "#101418",
    roadMajor: "#4a545f",
    roadMid: "#363f49",
    roadMinor: "#2a323b",
    building: "#3a424c",
    route: "#f1f2f4",
  },
  contrast: {
    land: "#000000",
    water: "#242424",
    green: "#141414",
    coast: "#ffffff",
    country: "#c8c8c8",
    region: "#7a7a7a",
    label: "#c8c8c8",
    labelStrong: "#ffffff",
    halo: "#000000",
    dot: "#000000",
    roadMajor: "#8a8a8a",
    roadMid: "#5c5c5c",
    roadMinor: "#3d3d3d",
    building: "#5c5c5c",
    route: "#ffffff",
  },
  satellite: {
    land: "#101418",
    water: "#101418",
    green: "#101418",
    coast: "rgba(255, 255, 255, 0.55)",
    country: "rgba(255, 255, 255, 0.8)",
    region: "rgba(255, 255, 255, 0.5)",
    label: "#ffffff",
    labelStrong: "#ffffff",
    halo: "#101418",
    dot: "#101418",
    roadMajor: "rgba(255, 255, 255, 0.5)",
    roadMid: "rgba(255, 255, 255, 0.35)",
    roadMinor: "rgba(255, 255, 255, 0.25)",
    building: "#d9dde3",
    route: "#ffffff",
  },
};

const SOURCE = "openmaptiles";
const TILEJSON = "https://tiles.openfreemap.org/planet";

/** The lowest name layer; lines added later go under it, not over the names. */
export const FIRST_LABEL_LAYER = "name-sea";
const CITY_DOT = "atlas-city-dot";

/**
 * No `glyphs` URL: MapLibre then draws names from the page's own fonts, which
 * is how the map gets Barlow (OpenFreeMap serves only Noto Sans). It reads the
 * weight off the FIRST name, a family that does not exist, and draws with the
 * second, which the app already ships. Scripts Barlow lacks fall through to
 * the system sans-serif.
 */
const BODY_FONT = ["Barlow Medium", "Barlow"];
const CONDENSED_FONT = ["Barlow Condensed SemiBold", "Barlow Condensed"];

const NAME: ExpressionSpecification = [
  "coalesce",
  ["get", "name:en"],
  ["get", "name:latin"],
  ["get", "name"],
];

function isClass(...classes: string[]): ExpressionSpecification {
  return ["match", ["get", "class"], classes, true, false];
}

/** `transportation` of these classes, at ground level. */
function road(...classes: string[]): FilterSpecification {
  return ["all", isClass(...classes), ["!=", ["get", "brunnel"], "tunnel"]];
}

/** An undisputed land border of one admin level. */
function border(level: number): FilterSpecification {
  return [
    "all",
    ["==", ["get", "admin_level"], level],
    ["!=", ["get", "maritime"], 1],
    ["!=", ["get", "disputed"], 1],
    ["!", ["has", "claimed_by"]],
  ];
}

/** Places important enough for the zoom; MapLibre steps this on whole zooms. */
function rankUpTo(...steps: number[]): ExpressionSpecification {
  return [
    "<=",
    ["coalesce", ["get", "rank"], 99],
    ["step", ["zoom"], ...steps] as unknown as ExpressionSpecification,
  ];
}

/** A width that grows with the zoom, from `[zoom, px]` pairs. */
function grow(...stops: number[]): ExpressionSpecification {
  return [
    "interpolate",
    ["exponential", 1.4],
    ["zoom"],
    ...stops,
  ] as unknown as ExpressionSpecification;
}

function capitals(size: number, spacing: number) {
  return {
    "text-field": NAME,
    "text-font": CONDENSED_FONT,
    "text-size": size,
    "text-transform": "uppercase",
    "text-letter-spacing": spacing,
    "text-max-width": 7,
    "text-padding": 8,
  } as const;
}

function atlasLayers(look: AtlasLook): LayerSpecification[] {
  const c = ATLAS_COLORS[look];
  // Opaque fills would hide the imagery they sit on.
  const fill = look === "satellite" ? 0 : 1;
  const fadeIn = (from: number): ExpressionSpecification => [
    "interpolate",
    ["linear"],
    ["zoom"],
    from,
    0,
    from + 1,
    fill,
  ];
  const name = (color: string) => ({
    "text-color": color,
    "text-halo-color": c.halo,
    "text-halo-width": 1.5,
  });
  const line = (
    id: string,
    sourceLayer: string,
    minzoom: number,
    filter: FilterSpecification,
    color: string,
    width: number | ExpressionSpecification,
    dash?: number[],
  ): LayerSpecification => ({
    id,
    type: "line",
    source: SOURCE,
    "source-layer": sourceLayer,
    minzoom,
    filter,
    layout: {
      "line-join": "round",
      "line-cap": dash === undefined ? "round" : "butt",
    },
    paint: {
      "line-color": color,
      "line-width": width,
      ...(dash === undefined ? {} : { "line-dasharray": dash }),
    },
  });

  return [
    { id: "land", type: "background", paint: { "background-color": c.land } },
    {
      id: "park",
      type: "fill",
      source: SOURCE,
      "source-layer": "park",
      minzoom: 10,
      paint: { "fill-color": c.green, "fill-opacity": fadeIn(10) },
    },
    {
      id: "green",
      type: "fill",
      source: SOURCE,
      "source-layer": "landcover",
      minzoom: 11,
      filter: isClass("grass", "wood"),
      paint: { "fill-color": c.green, "fill-opacity": fadeIn(11) },
    },
    {
      id: "water",
      type: "fill",
      source: SOURCE,
      "source-layer": "water",
      filter: ["!=", ["get", "brunnel"], "tunnel"],
      paint: { "fill-color": c.water, "fill-opacity": fill },
    },
    {
      id: "river",
      type: "line",
      source: SOURCE,
      "source-layer": "waterway",
      minzoom: 9,
      filter: ["all", isClass("river"), ["!=", ["get", "brunnel"], "tunnel"]],
      layout: { "line-join": "round", "line-cap": "round" },
      paint: {
        "line-color": c.water,
        "line-width": grow(9, 1, 14, 4),
        "line-opacity": fill,
      },
    },
    coastline(line("coast", "water", 0, isClass("ocean"), c.coast, grow(3, 1, 6, 1.5))),
    {
      id: "building",
      type: "fill",
      source: SOURCE,
      "source-layer": "building",
      minzoom: 13,
      maxzoom: 14,
      paint: { "fill-color": c.building, "fill-opacity": fadeIn(13) },
    },

    // The fan crowd looks for line layers named "road" to line people up on.
    line("road-path", "transportation", 14.5, road("path"), c.roadMinor, grow(14, 0.6, 16, 1.5)),
    line("road-minor", "transportation", 13, road("minor", "service", "track"), c.roadMinor, grow(13, 0.6, 16, 7)),
    line("rail", "transportation", 12, road("rail"), c.region, grow(12, 0.6, 16, 1.5), [4, 3]),
    line("road-mid", "transportation", 10.5, road("secondary", "tertiary"), c.roadMid, grow(10, 0.5, 16, 11)),
    line("road-main", "transportation", 9, road("primary", "trunk"), c.roadMid, grow(8, 0.5, 16, 14)),
    line("road-motorway", "transportation", 8, road("motorway"), c.roadMajor, grow(7, 0.4, 10, 1.2, 16, 14)),

    line("border-region", "boundary", 3, border(4), c.region, 1),
    line("border-country", "boundary", 0, border(2), c.country, grow(3, 1, 6, 1.5)),
    line(
      "border-disputed",
      "boundary",
      0,
      ["all", ["==", ["get", "disputed"], 1], ["!=", ["get", "maritime"], 1]],
      c.country,
      1,
      [4, 3],
    ),
    {
      // Opaque and ungraded on purpose: a translucent extrusion loses the
      // depth fast path and the gradient costs per fragment. Measured in the
      // flyover orbit over Chicago: 13fps with both, 26fps without.
      id: "building-3d",
      type: "fill-extrusion",
      source: SOURCE,
      "source-layer": "building",
      minzoom: 14,
      filter: ["!", ["has", "hide_3d"]],
      paint: {
        "fill-extrusion-color": c.building,
        "fill-extrusion-height": ["get", "render_height"],
        "fill-extrusion-base": ["get", "render_min_height"],
        "fill-extrusion-opacity": 1,
        "fill-extrusion-vertical-gradient": false,
      },
    },

    // Names. MapLibre places the LAST layer first, so a country wins its spot
    // over a region, a region over a city, and a city over a town.
    {
      id: FIRST_LABEL_LAYER,
      type: "symbol",
      source: SOURCE,
      "source-layer": "water_name",
      filter: isClass("ocean", "sea", "bay"),
      layout: capitals(14, 0.22),
      paint: { ...name(c.labelStrong), "text-halo-color": look === "satellite" ? c.halo : c.water },
    },
    {
      id: "name-street",
      type: "symbol",
      source: SOURCE,
      "source-layer": "transportation_name",
      minzoom: 14.5,
      layout: {
        "symbol-placement": "line",
        "text-field": NAME,
        "text-font": BODY_FONT,
        "text-size": 12,
      },
      paint: name(c.labelStrong),
    },
    {
      id: "name-suburb",
      type: "symbol",
      source: SOURCE,
      "source-layer": "place",
      minzoom: 12,
      filter: isClass("suburb", "quarter", "neighbourhood"),
      layout: capitals(13, 0.14),
      paint: name(c.label),
    },
    {
      id: "name-town",
      type: "symbol",
      source: SOURCE,
      "source-layer": "place",
      minzoom: 9,
      maxzoom: 14,
      filter: isClass("town", "village"),
      layout: { "text-field": NAME, "text-font": BODY_FONT, "text-size": 12 },
      paint: name(c.label),
    },
    {
      id: "name-city",
      type: "symbol",
      source: SOURCE,
      "source-layer": "place",
      minzoom: 4,
      maxzoom: 13,
      filter: ["all", isClass("city"), rankUpTo(4, 5, 5, 6, 6, 7, 8, 8, 99)],
      layout: {
        "icon-image": CITY_DOT,
        "text-field": NAME,
        "text-font": BODY_FONT,
        "text-size": grow(4, 13, 9, 15),
        "text-variable-anchor": ["left", "right"],
        "text-radial-offset": 0.6,
        "text-justify": "auto",
        "symbol-sort-key": ["coalesce", ["get", "rank"], 99],
      },
      paint: name(c.labelStrong),
    },
    {
      // US states from z4, the rest of the world's regions as they get room.
      id: "name-region",
      type: "symbol",
      source: SOURCE,
      "source-layer": "place",
      minzoom: 4,
      maxzoom: 8,
      filter: ["all", isClass("state", "province"), rankUpTo(1, 5, 2, 6, 4, 7, 6)],
      layout: capitals(14, 0.22),
      paint: name(c.label),
    },
    {
      id: "name-country",
      type: "symbol",
      source: SOURCE,
      "source-layer": "place",
      maxzoom: 7,
      filter: ["all", isClass("country"), rankUpTo(1, 2, 2, 3, 3, 4, 6)],
      layout: {
        ...capitals(16, 0.22),
        "symbol-sort-key": ["coalesce", ["get", "rank"], 99],
      },
      paint: name(c.labelStrong),
    },
  ];
}

/**
 * One tile holds the whole of Chesapeake Bay as a single ring of 10,662
 * points. A line may use 65,535 vertices in a run, and rounded corners take
 * this ring past that: part of the shore goes missing and a stray line
 * crosses the bay. Plain corners stay under it, and look the same this thin.
 */
function coastline(layer: LayerSpecification): LayerSpecification {
  return layer.type === "line"
    ? { ...layer, layout: { ...layer.layout, "line-join": "bevel" } }
    : layer;
}

/**
 * The whole style in one look. `names: false` holds the lettering back until
 * its fonts are in (see `atlasFontsReady`, then `showAtlasNames`).
 */
export function atlasStyle(look: AtlasLook, names = true): StyleSpecification {
  const layers = atlasLayers(look);
  if (!names) {
    for (const layer of layers) {
      if (layer.type === "symbol") {
        layer.layout = { ...layer.layout, visibility: "none" };
      }
    }
  }
  return {
    version: 8,
    // The tile source brings the OpenFreeMap / OpenMapTiles / OpenStreetMap
    // credit with it, which the attribution control must keep showing.
    sources: { [SOURCE]: { type: "vector", url: TILEJSON } },
    layers,
  };
}

/** The mockup's city mark: a 7px square, 2px of ink around the land. */
function cityDot(look: AtlasLook) {
  const { labelStrong, dot } = ATLAS_COLORS[look];
  const size = 14;
  const rim = 4;
  const rgb = (hex: string) =>
    [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16));
  const [ink, hole] = [rgb(labelStrong), rgb(dot)];
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      const inside =
        Math.min(x, y) >= rim && Math.max(x, y) < size - rim ? hole : ink;
      data.set([...inside, 255], (y * size + x) * 4);
    }
  }
  return { width: size, height: size, data };
}

/**
 * Put a look on the live map. The style must have loaded (`style.load`), and
 * layers that are not the atlas's own are left alone.
 */
export function paintAtlas(map: MaplibreMap, look: AtlasLook): void {
  const dot = cityDot(look);
  if (map.hasImage(CITY_DOT)) map.updateImage(CITY_DOT, dot);
  else map.addImage(CITY_DOT, dot, { pixelRatio: 2 });
  for (const layer of atlasLayers(look)) {
    if (map.getLayer(layer.id) === undefined) continue;
    for (const [property, value] of Object.entries(layer.paint ?? {})) {
      map.setPaintProperty(layer.id, property, value);
    }
  }
}

/** One letter from each file the names need: basic and extended Latin. */
const NAME_FONTS = ["500 24px Barlow", "600 24px 'Barlow Condensed'"].flatMap(
  (font) => ["A", "ł"].map((letter) => [font, letter] as const),
);

export function atlasFontsLoaded(): boolean {
  return NAME_FONTS.every(([font, letter]) =>
    document.fonts.check(font, letter),
  );
}

/**
 * Load the fonts the names are drawn with. MapLibre rasterises each letter
 * once and keeps it, so a name drawn before Barlow arrives would stay in the
 * fallback font for the life of the map. Never rejects, and gives up waiting
 * after a while: a missing font may cost the lettering, never the names.
 */
export async function atlasFontsReady(timeoutMs = 3000): Promise<void> {
  await Promise.race([
    Promise.allSettled(
      NAME_FONTS.map(([font, letter]) => document.fonts.load(font, letter)),
    ),
    new Promise((resolve) => window.setTimeout(resolve, timeoutMs)),
  ]);
}

/** Bring in the names an `atlasStyle(look, false)` map was opened without. */
export function showAtlasNames(map: MaplibreMap): void {
  for (const layer of map.getStyle().layers) {
    if (layer.type === "symbol") {
      map.setLayoutProperty(layer.id, "visibility", "visible");
    }
  }
}
