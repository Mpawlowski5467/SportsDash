import { afterEach, describe, expect, it, vi } from "vitest";
import type { LayerSpecification, Map as MaplibreMap } from "maplibre-gl";
import { contrastRatio } from "../../lib/color";
import { THEMES } from "../../lib/theme";
import {
  ATLAS_COLORS,
  FIRST_LABEL_LAYER,
  atlasFontsReady,
  atlasLook,
  atlasStyle,
  paintAtlas,
  showAtlasNames,
  type AtlasLook,
} from "./atlas";

const LOOKS: AtlasLook[] = ["light", "dark", "contrast", "satellite"];
const layer = (look: AtlasLook, id: string) =>
  atlasStyle(look).layers.find((l) => l.id === id) as LayerSpecification;
const paint = (look: AtlasLook, id: string) =>
  layer(look, id).paint as Record<string, unknown>;

/** A map holding an atlas, as far as painting is concerned. */
function fakeMap(look: AtlasLook, extra: string[] = []) {
  const ids = new Set([...atlasStyle(look).layers.map((l) => l.id), ...extra]);
  const images = new Set<string>();
  const painted = new Map<string, unknown>();
  const map = {
    getLayer: (id: string) => (ids.has(id) ? {} : undefined),
    getStyle: () => ({ layers: atlasStyle(look, false).layers }),
    hasImage: (id: string) => images.has(id),
    addImage: vi.fn((id: string) => void images.add(id)),
    updateImage: vi.fn(),
    setPaintProperty: vi.fn((id: string, key: string, value: unknown) => {
      painted.set(`${id}/${key}`, value);
    }),
    setLayoutProperty: vi.fn(),
  };
  return { map, painted, as: map as unknown as MaplibreMap, ids };
}

describe("the look", () => {
  it("is the theme, or satellite whatever the theme", () => {
    for (const { id } of THEMES) {
      expect(atlasLook(id, "vector")).toBe(id);
      expect(atlasLook(id, "satellite")).toBe("satellite");
    }
  });

  it("only ever changes paint, so a live map can be repainted into it", () => {
    const structure = (look: AtlasLook) =>
      atlasStyle(look).layers.map(({ paint: p, ...rest }) => ({
        ...rest,
        painted: Object.keys(p ?? {}),
      }));
    for (const look of LOOKS) {
      expect(structure(look)).toEqual(structure("light"));
    }
  });

  it("keeps every name readable on land and on water", () => {
    for (const { id } of THEMES) {
      const { land, water, label, labelStrong } = ATLAS_COLORS[id];
      const least = id === "contrast" ? 7 : 4.5;
      for (const text of [label, labelStrong]) {
        expect(contrastRatio(text, land)).toBeGreaterThanOrEqual(least);
        expect(contrastRatio(text, water)).toBeGreaterThanOrEqual(least);
      }
    }
  });

  it("clears its own fills off satellite imagery, and only there", () => {
    for (const id of ["water", "park", "green"]) {
      const top = (look: AtlasLook) => {
        const opacity = paint(look, id)["fill-opacity"];
        return Array.isArray(opacity) ? opacity.at(-1) : opacity;
      };
      expect(top("satellite")).toBe(0);
      for (const { id: theme } of THEMES) expect(top(theme)).toBe(1);
    }
  });
});

describe("what the rest of the map relies on", () => {
  const { layers, sources, glyphs, sprite } = atlasStyle("light");

  it("fetches from the one tile host the desktop app allows", () => {
    expect(sources).toEqual({
      openmaptiles: {
        type: "vector",
        url: "https://tiles.openfreemap.org/planet",
      },
    });
    // The names use the page's own fonts, and the city dot is drawn here.
    expect([glyphs, sprite]).toEqual([undefined, undefined]);
  });

  it("names its road lines so the fan crowd can find them", () => {
    // Same test as `queryRoadBearingRad` in fans.ts.
    const found = layers
      .filter((l) => l.type === "line" && /road|street|path/i.test(l.id))
      .map((l) => ("source-layer" in l ? l["source-layer"] : null));
    expect(found.length).toBeGreaterThanOrEqual(4);
    expect(new Set(found)).toEqual(new Set(["transportation"]));
  });

  it("draws 3D buildings opaque and ungraded, for the orbit's frame rate", () => {
    expect(layer("light", "building-3d")).toMatchObject({
      type: "fill-extrusion",
      minzoom: 14,
      paint: {
        "fill-extrusion-opacity": 1,
        "fill-extrusion-vertical-gradient": false,
      },
    });
  });

  it("keeps all names above the layer travel arcs are slotted under", () => {
    const first = layers.findIndex((l) => l.id === FIRST_LABEL_LAYER);
    expect(first).toBeGreaterThan(0);
    layers.forEach((l, i) => expect(l.type === "symbol").toBe(i >= first));
  });
});

describe("paintAtlas", () => {
  it("puts every colour of the new look on the live layers", () => {
    const { painted, as } = fakeMap("light");
    paintAtlas(as, "dark");
    for (const l of atlasStyle("dark").layers) {
      for (const [key, value] of Object.entries(l.paint ?? {})) {
        expect(painted.get(`${l.id}/${key}`)).toEqual(value);
      }
    }
  });

  it("leaves layers alone that are not the atlas's, or not there", () => {
    const { painted, as, ids } = fakeMap("light", ["sd-travel-arcs"]);
    ids.delete("coast");
    paintAtlas(as, "dark");
    const touched = [...painted.keys()].map((k) => k.split("/")[0]);
    expect(touched).not.toContain("sd-travel-arcs");
    expect(touched).not.toContain("coast");
  });

  it("adds the city dot once, then redraws it", () => {
    const { map, as } = fakeMap("light");
    paintAtlas(as, "light");
    paintAtlas(as, "dark");
    expect(map.addImage).toHaveBeenCalledTimes(1);
    expect(map.updateImage).toHaveBeenCalledTimes(1);
  });
});

describe("names wait for their fonts", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("opens without them and brings all of them in", () => {
    const names = atlasStyle("light", false).layers.filter(
      (l) => l.type === "symbol",
    );
    for (const l of names) expect(l.layout).toMatchObject({ visibility: "none" });
    const { map, as } = fakeMap("light");
    showAtlasNames(as);
    expect(map.setLayoutProperty.mock.calls).toEqual(
      names.map((l) => [l.id, "visibility", "visible"]),
    );
  });

  it("does not wait for ever, nor fail, when a font cannot load", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("window", { setTimeout });
    vi.stubGlobal("document", {
      fonts: { load: () => Promise.reject(new Error("offline")) },
    });
    await expect(atlasFontsReady()).resolves.toBeUndefined();
    vi.stubGlobal("document", { fonts: { load: () => new Promise(() => {}) } });
    const ready = atlasFontsReady(3000);
    await vi.advanceTimersByTimeAsync(3000);
    await expect(ready).resolves.toBeUndefined();
  });
});

describe("the coast", () => {
  it("has plain corners: rounded ones overflow a line on Chesapeake Bay", () => {
    const coast = atlasStyle("light").layers.find((layer) => layer.id === "coast");
    expect(coast).toMatchObject({ type: "line", layout: { "line-join": "bevel" } });
  });
});
