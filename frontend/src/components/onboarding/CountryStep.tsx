/**
 * Country picker — the first drill-down for a sport organised by country.
 *
 * Soccer is 40 of the catalog's 55 leagues, and a flat list of all 40 is the
 * worst way to find the two you care about. ESPN's own league codes carry the
 * country (`soccer/eng.1`), so the wizard can ask "where?" before "which?" —
 * pick England, get its four leagues, then its teams.
 *
 * This was an OpenStreetMap map with a pin per country, and it is a grid now.
 * The map looked good and worked badly: nine of the twenty-one countries sit
 * within a few degrees of each other, so pins overlapped and names had to be
 * hidden below a zoom threshold — leaving a world map covered in anonymous
 * dots you had to hover to read. A grid answers "which countries can I pick?"
 * at a glance, needs no panning, works on a phone, and takes MapLibre
 * (~1.1MB) back out of the onboarding bundle. The Map view is still where a
 * map earns its place: there, position IS the information.
 *
 * Selecting is additive: pick as many countries as you like, and the league
 * step narrows to their leagues plus everything that belongs to no country at
 * all (confederation competitions, and every sport not organised this way).
 * Choosing none is a valid answer — the league step then shows everything,
 * exactly as it did before this step existed.
 */

import { useMemo } from "react";

import type { CatalogCountry, CatalogLeague } from "../../types";
import { SectionHead } from "../bs";
import { CELL_GRID, cellClass } from "./cells";
import { Check } from "./WizardFrame";

const leaguesOf = (count: number): string =>
  `${count} ${count === 1 ? "league" : "leagues"}`;

export default function CountryStep({
  countries,
  leagues,
  selectedCodes,
  onToggle,
}: {
  countries: CatalogCountry[];
  leagues: CatalogLeague[];
  selectedCodes: string[];
  onToggle: (code: string) => void;
}) {
  const selected = useMemo(() => new Set(selectedCodes), [selectedCodes]);

  const chosenLeagueCount = useMemo(
    () =>
      leagues.filter(
        (league) =>
          league.country_code !== null && selected.has(league.country_code),
      ).length,
    [leagues, selected],
  );

  return (
    <section>
      <SectionHead
        title="Countries"
        note={
          <span aria-live="polite">
            {selected.size === 0
              ? "None picked: the next step shows every league"
              : `${selected.size} picked, ${leaguesOf(chosenLeagueCount)} to choose from next`}
          </span>
        }
      />
      <div className="bs-sheet overflow-hidden">
        <div
          role="group"
          aria-label="Countries"
          className={CELL_GRID + " sm:grid-cols-3"}
        >
          {countries.map((country) => {
            const active = selected.has(country.code);
            return (
              <button
                key={country.code}
                type="button"
                onClick={() => onToggle(country.code)}
                aria-pressed={active}
                className={
                  cellClass(active) +
                  " flex min-h-[3.75rem] min-w-0 cursor-pointer items-center justify-between gap-2 px-3 py-2 text-left sm:px-4"
                }
              >
                <span className="min-w-0">
                  <span className="block font-semibold leading-tight [overflow-wrap:anywhere]">
                    {country.name}
                  </span>
                  <span className="block text-sm text-muted">
                    {leaguesOf(country.league_count)}
                  </span>
                </span>
                {active && <Check />}
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
