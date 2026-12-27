import { useMemo } from "react";

import { useTeams } from "../hooks";
import { useMapIdentify } from "../views/map/useIdentify";
import type { Identify } from "../views/matchup/parts";

const NONE: readonly never[] = [];

/**
 * Finds the colour and the code of any side in one league, for a panel that
 * can be opened from any tab and so cannot lean on what that tab has
 * loaded. A game reached through a followed team's schedule carries no
 * colour on either side; the followed teams and the league's setup catalog
 * (shared with the League, Matchup and Map views, and cached) do.
 */
export function useLeagueIdentify(leagueId: string | undefined): Identify {
  const teams = useTeams().data;
  const games = useMemo(
    () => (leagueId === undefined ? NONE : [{ league_id: leagueId }]),
    [leagueId],
  );
  return useMapIdentify({
    games,
    teams: NONE,
    followed: teams?.teams,
    leagues: teams?.leagues,
    today: NONE,
  });
}
