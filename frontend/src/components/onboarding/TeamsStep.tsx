import { useMemo, useState } from "react";

import { useSetupTeams } from "../../hooks";
import type { CatalogLeague, CatalogTeam } from "../../types";
import { Button, Loading, SectionHead, TeamBlock } from "../bs";
import { CELL_GRID, cellClass } from "./cells";
import { apiErrorMessage } from "./errors";
import { plural } from "./model";
import { mergeSelectedTeams } from "./selection";
import { Check } from "./WizardFrame";

// One shared empty list, so a league with no picks hands its section the
// same array every render instead of a fresh one that defeats its memo.
const NO_TEAMS: CatalogTeam[] = [];

export interface Props {
  leagueIds: string[];
  leagues: ReadonlyMap<string, CatalogLeague>;
  teamsByLeague: Record<string, CatalogTeam[]>;
  // The picks the wizard opened on (manage mode), by league. They keep their
  // cells whether or not they are still picked, and whether or not the live
  // catalog still lists them.
  seededTeamsByLeague?: Record<string, CatalogTeam[]>;
  onToggleTeam: (leagueId: string, team: CatalogTeam) => void;
  onClearLeague: (leagueId: string) => void;
}

/**
 * One selected league's teams: a search box and a grid to pick from. Each
 * section owns its useSetupTeams query, so all selected leagues fetch in
 * parallel as soon as the step mounts.
 */
function LeagueSection({
  leagueId,
  leagueName,
  noun,
  seeded,
  selected,
  onToggle,
  onClear,
}: {
  leagueId: string;
  leagueName: string;
  noun: string;
  seeded: CatalogTeam[];
  selected: CatalogTeam[];
  onToggle: (team: CatalogTeam) => void;
  onClear: () => void;
}) {
  const teamsQuery = useSetupTeams(leagueId);
  const [search, setSearch] = useState("");
  const nouns = plural(noun);

  // The catalog's teams plus any pick it does not list. With the catalog
  // down that is the picks alone, under the error row — which is enough to
  // review them, drop one and carry on: the save needs no catalog for a team
  // that is already followed.
  const teams = useMemo(
    () =>
      mergeSelectedTeams(
        teamsQuery.isError ? NO_TEAMS : (teamsQuery.data?.teams ?? NO_TEAMS),
        seeded,
        selected,
      ),
    [teamsQuery.isError, teamsQuery.data, seeded, selected],
  );

  const visible = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (!needle) return teams;
    return teams.filter(
      (team) =>
        team.name.toLowerCase().includes(needle) ||
        team.abbreviation.toLowerCase().includes(needle),
    );
  }, [teams, search]);

  if (teamsQuery.isPending) {
    return <Loading label={`Loading ${leagueName} ${nouns}`} rows={6} />;
  }

  return (
    <section aria-label={leagueName}>
      <SectionHead
        title={leagueName}
        note={
          selected.length > 0 ? (
            <span className="inline-flex flex-wrap items-baseline gap-x-3">
              <span>
                {selected.length} of {teams.length} picked
              </span>
              <button
                type="button"
                onClick={onClear}
                aria-label={`Clear ${leagueName}`}
                className="bs-link cursor-pointer"
              >
                Clear
              </button>
            </span>
          ) : (
            `${teams.length} ${teams.length === 1 ? noun : nouns}`
          )
        }
        asideAlign="start"
        aside={
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={`Search ${nouns}`}
            aria-label={`Search ${leagueName} ${nouns}`}
            className="h-11 w-full min-w-0 border-2 border-ink bg-sheet px-3 text-base text-ink placeholder:text-muted sm:w-56"
          />
        }
        className="max-sm:[&>.bs-section-head\_\_aside]:w-full"
      />
      <div className="bs-sheet overflow-hidden">
        {teamsQuery.isError && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 border-b border-rule px-4 py-3"
          >
            <p className="m-0 min-w-0 font-medium text-alert [overflow-wrap:anywhere]">
              Couldn’t load {nouns}: {apiErrorMessage(teamsQuery.error)}
            </p>
            <Button onClick={() => void teamsQuery.refetch()}>Retry</Button>
          </div>
        )}
        {visible.length > 0 ? (
          <div className={CELL_GRID + " sm:grid-cols-3"}>
            {visible.map((team) => {
              const picked = selected.some(
                (chosen) => chosen.provider_key === team.provider_key,
              );
              return (
                <button
                  key={team.provider_key}
                  type="button"
                  onClick={() => onToggle(team)}
                  aria-pressed={picked}
                  className={
                    cellClass(picked) +
                    " flex min-h-[3.25rem] min-w-0 cursor-pointer items-center gap-2.5 px-3 py-2 text-left sm:px-4"
                  }
                >
                  <TeamBlock
                    name={team.name}
                    abbreviation={team.abbreviation}
                    color={team.color}
                  />
                  <span className="min-w-0 flex-1 font-semibold leading-tight [overflow-wrap:anywhere]">
                    {team.name}
                  </span>
                  {picked && <Check />}
                </button>
              );
            })}
          </div>
        ) : (
          // A failed load with no picks to show has said all there is to say
          // in the error row above.
          (!teamsQuery.isError || teams.length > 0) && (
            <p className="m-0 px-4 py-5 text-ink-2">
              {search.trim() === ""
                ? `No ${nouns} listed for this league right now.`
                : `No ${nouns} match “${search.trim()}”.`}
            </p>
          )
        )}
      </div>
    </section>
  );
}

/** A grid of teams for each league that is not followed whole. */
export default function TeamsStep({
  leagueIds,
  leagues,
  teamsByLeague,
  seededTeamsByLeague,
  onToggleTeam,
  onClearLeague,
}: Props) {
  if (leagueIds.length === 0) {
    // Every such league was taken off the list of picks while this was open.
    return (
      <p className="m-0 text-ink-2">
        No league here needs its teams picked. Go back to choose another.
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-7">
      {leagueIds.map((leagueId) => (
        <LeagueSection
          key={leagueId}
          leagueId={leagueId}
          leagueName={leagues.get(leagueId)?.name ?? leagueId}
          noun={leagues.get(leagueId)?.entity_noun ?? "team"}
          seeded={seededTeamsByLeague?.[leagueId] ?? NO_TEAMS}
          selected={teamsByLeague[leagueId] ?? NO_TEAMS}
          onToggle={(team) => onToggleTeam(leagueId, team)}
          onClear={() => onClearLeague(leagueId)}
        />
      ))}
    </div>
  );
}
