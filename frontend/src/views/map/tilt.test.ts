import { describe, expect, it, vi } from "vitest";
import type { Map as MaplibreMap } from "maplibre-gl";
import { STREET_PITCH, followTilt, pitchAt } from "./tilt";

function rig(zoom: number, pitch: number) {
  const camera = { zoom, pitch };
  let moveEnd: (event: { originalEvent?: unknown }) => void = () => {};
  const map = {
    getZoom: () => camera.zoom,
    getPitch: () => camera.pitch,
    easeTo: vi.fn(),
    on: (_: string, fn: typeof moveEnd) => {
      moveEnd = fn;
    },
    off: vi.fn(),
  };
  const detach = followTilt(map as unknown as MaplibreMap);
  return {
    map,
    detach,
    move(next: Partial<typeof camera>, byHand = true) {
      Object.assign(camera, next);
      moveEnd(byHand ? { originalEvent: {} } : {});
    },
  };
}

describe("pitchAt", () => {
  it("is flat until the 3D buildings start", () => {
    expect([4, 9, 13.9, 14, 15.5].map(pitchAt)).toEqual([
      0, 0, 0, STREET_PITCH, STREET_PITCH,
    ]);
  });
});

describe("followTilt", () => {
  it("leans back when someone zooms into the streets", () => {
    const { map, move } = rig(4, 0);
    move({ zoom: 14.5 });
    expect(map.easeTo).toHaveBeenCalledOnce();
    const to = map.easeTo.mock.calls[0][0];
    expect(to).toMatchObject({ pitch: STREET_PITCH });
    expect(to).not.toHaveProperty("bearing");
  });

  it("lies flat, north up, when they zoom back out to the atlas", () => {
    const { map, move } = rig(15.5, STREET_PITCH);
    move({ zoom: 12 }); // in between: either tilt is fine
    expect(map.easeTo).not.toHaveBeenCalled();
    move({ zoom: 8 });
    expect(map.easeTo.mock.calls[0][0]).toMatchObject({ pitch: 0, bearing: 0 });
  });

  it("stays out of moves the app makes itself", () => {
    const { map, move } = rig(4, 0);
    move({ zoom: 5.5, pitch: 30 }, false); // the flight's cruise
    move({ zoom: 14.2, pitch: 40 }, false); // and its dive
    expect(map.easeTo).not.toHaveBeenCalled();
  });

  it("keeps a tilt the person set themselves", () => {
    const { map, move } = rig(4, 0);
    move({}); // settled flat on the atlas
    move({ pitch: 40 });
    move({ zoom: 6 });
    expect(map.easeTo).not.toHaveBeenCalled();
  });

  it("offers the tilt again when more scrolling cut it short", () => {
    const { map, move } = rig(4, 0);
    move({ zoom: 14.2 });
    move({ zoom: 14.8, pitch: 20 });
    expect(map.easeTo).toHaveBeenCalledTimes(2);
    move({ pitch: STREET_PITCH }, false);
    move({ zoom: 15 });
    expect(map.easeTo).toHaveBeenCalledTimes(2);
  });

  it("detaches", () => {
    const { map, detach } = rig(4, 0);
    detach();
    expect(map.off).toHaveBeenCalledWith("moveend", expect.any(Function));
  });
});
