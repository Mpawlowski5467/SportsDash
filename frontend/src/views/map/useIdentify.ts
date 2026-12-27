import { useCallback, useMemo } from "react";

import { useSetupTeamsFor } from "../../hooks";
import type { Game, League, MapGame, MapTeam, Team } from "../../types";
import { teamLookup, type TeamLookup } from "../league/model";
import { catalogLeagues } from "../matchup/model";
import type { Identify } from "../matchup/parts";
import { colorsByName } from "../results/model";

const NONE: readonly never[] = [];

/**
 * Finds the colour and the code of any side on the map. The map's own games
 * carry no colour on either side, so this joins what the other payloads
 * know, as the Matchup view does: the teams you follow, the teams plotted,
 * and the setup catalog of each league on show (every team's colour).
 */
export function useMapIdentify({
  games,
  teams,
  followed = NONE,
  leagues = NONE,
  today = NONE,
}: {
  /** What says which leagues are on show: only their ids are read. */
  games: readonly Pick<MapGame, "league_id">[];
  teams: readonly MapTeam[];
  followed: readonly Team[] | undefined;
  leagues: readonly League[] | undefined;
  today: readonly Game[] | undefined;
}): Identify {
  const catalogKey = catalogLeagues(games, leagues).join("\n");
  const catalogIds = useMemo(
    () => (catalogKey === "" ? [] : catalogKey.split("\n")),
    [catalogKey],
  );
  const catalogs = useSetupTeamsFor(catalogIds);
  const lookups = useMemo(() => {
    const ids = new Set([...catalogIds, ...teams.map((team) => team.league_id)]);
    const byLeague: Record<string, TeamLookup> = {};
    for (const id of ids) {
      const at = catalogIds.indexOf(id);
      byLeague[id] = teamLookup([
        followed.filter((team) => team.league_id === id),
        teams.filter((team) => team.league_id === id),
        at === -1 ? [] : (catalogs[at]?.teams ?? []),
      ]);
    }
    return byLeague;
  }, [catalogIds, catalogs, followed, teams]);
  const named = useMemo(() => colorsByName(today), [today]);

  return useCallback(
    (side, leagueId) => {
      const known = lookups[leagueId]?.(side.name, side.abbreviation) ?? null;
      return {
        color: side.color || known?.color || named[side.name] || null,
        abbreviation: side.abbreviation || known?.abbreviation || null,
      };
    },
    [lookups, named],
  );
}
