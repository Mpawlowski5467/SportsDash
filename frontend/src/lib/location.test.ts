import { afterEach, describe, expect, it, vi } from "vitest";

import { whereAmI } from "./location";

const HERE = { latitude: 41.88, longitude: -87.63 };
const browser = (geolocation: Partial<Geolocation>) => ({
  navigator: { geolocation: geolocation as Geolocation },
});

afterEach(() => vi.useRealTimers());

describe("whereAmI", () => {
  it("asks the browser", async () => {
    const host = browser({
      getCurrentPosition: (found) => found({ coords: HERE } as GeolocationPosition),
    });
    await expect(whereAmI(host)).resolves.toEqual(HERE);
  });
  it("asks the shell in the Mac app, whose web view always refuses", async () => {
    const refuse = vi.fn();
    const invoke = vi.fn().mockResolvedValue(HERE);
    const host = { ...browser({ getCurrentPosition: refuse }), __TAURI__: { core: { invoke } } };
    await expect(whereAmI(host)).resolves.toEqual(HERE);
    expect(invoke).toHaveBeenCalledWith("current_place");
    expect(refuse).not.toHaveBeenCalled();
  });
  it("rejects when it is refused or there is nothing to ask", async () => {
    const refused = browser({
      getCurrentPosition: (_found, fail) => fail?.({ code: 1 } as GeolocationPositionError),
    });
    await expect(whereAmI(refused)).rejects.toMatchObject({ code: 1 });
    await expect(whereAmI({})).rejects.toThrow("no location here");
    const app = { __TAURI__: { core: { invoke: () => Promise.reject(new Error("off")) } } };
    await expect(whereAmI(app)).rejects.toThrow("off");
  });
  it("gives up on a macOS dialog nobody answers", async () => {
    vi.useFakeTimers();
    const app = { __TAURI__: { core: { invoke: () => new Promise(() => {}) } } };
    const asked = expect(whereAmI(app)).rejects.toThrow("no answer");
    await vi.advanceTimersByTimeAsync(60_000);
    await asked;
  });
});
