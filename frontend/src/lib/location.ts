/**
 * Where the reader is, for the Map's "Near me".
 *
 * A browser answers through `navigator.geolocation`. The Mac app's web view
 * refuses that call without asking, so there the app shell asks macOS
 * (`src-tauri/src/location.rs`).
 */

export interface Place {
  latitude: number;
  longitude: number;
}

interface Host {
  navigator?: { geolocation?: Geolocation };
  __TAURI__?: { core: { invoke: (command: string) => Promise<unknown> } };
}

const BROWSER_MS = 8_000;
/** Longer: macOS's own dialog has to be read and answered inside it. */
const APP_MS = 60_000;

/** Rejects when it is refused, not available, or takes too long. */
export function whereAmI(host: Host = globalThis as Host): Promise<Place> {
  const app = host.__TAURI__;
  return new Promise((resolve, reject) => {
    if (app !== undefined) {
      const timer = setTimeout(() => reject(new Error("no answer")), APP_MS);
      app.core
        .invoke("current_place")
        .then((place) => resolve(place as Place), reject)
        .finally(() => clearTimeout(timer));
      return;
    }
    const geolocation = host.navigator?.geolocation;
    if (geolocation === undefined) {
      reject(new Error("no location here"));
      return;
    }
    geolocation.getCurrentPosition(({ coords }) => resolve(coords), reject, {
      timeout: BROWSER_MS,
    });
  });
}
