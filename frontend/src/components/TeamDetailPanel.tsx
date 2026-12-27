import { createContext, useCallback, useContext, useMemo, useState } from "react";

import {
  useMap,
  useNation,
  useNews,
  useResults,
  useRoster,
  useSchedule,
  useStandings,
  useTeams,
} from "../hooks";
import { localDayOffset } from "../lib/time";
import { isIndividualSport } from "../lib/labels";
import { seasonLine } from "./team/model";
import TeamProfileView, { type TeamProfile } from "./TeamProfileView";

/**
 * App-wide "open this team / nation" handles so any view (standings rows, the
 * map panel, …) can launch the unified team profile without threading state
 * down. `TeamDetailProvider` owns the selection and mounts the matching
 * loader (a followed team by id, or a competition nation by name); both build
 * a normalized `TeamProfile` and render the same `TeamProfileView`.
 */
const OpenTeamContext = createContext<(teamId: string) => void>(() => {});
const OpenNationContext = createContext<
  (leagueId: string, name: string) => void
>(() => {});
const CloseTeamDetailContext = createContext<() => void>(() => {});

export function useOpenTeam(): (teamId: string) => void {
  return useContext(OpenTeamContext);
}

export function useOpenNation(): (leagueId: string, name: string) => void {
  return useContext(OpenNationContext);
}

/** Programmatically dismiss whatever team/nation page is open (used by the
 *  map's auto-tour to close one team's page before flying to the next). */
export function useCloseTeamDetail(): () => void {
  return useContext(CloseTeamDetailContext);
}

export function TeamDetailProvider({
  children,
}: {
  children: React.ReactNode;
}) {
  const [teamId, setTeamId] = useState<string | null>(null);
  const [nation, setNation] = useState<{
    leagueId: string;
    name: string;
  } | null>(null);
  // Stable so consumers (the map tour) can hold it across renders / in effects.
  const openNationCb = useCallback(
    (leagueId: string, name: string) => setNation({ leagueId, name }),
    [],
  );
  const close = useCallback(() => {
    setTeamId(null);
    setNation(null);
  }, []);
  return (
    <OpenTeamContext.Provider value={setTeamId}>
      <OpenNationContext.Provider value={openNationCb}>
        <CloseTeamDetailContext.Provider value={close}>
          {children}
          {teamId !== null && (
            <FollowedTeamLoader teamId={teamId} onClose={close} />
          )}
          {nation !== null && (
            <NationLoader
              leagueId={nation.leagueId}
              name={nation.name}
              onClose={close}
            />
          )}
        </CloseTeamDetailContext.Provider>
      </OpenNationContext.Provider>
    </OpenTeamContext.Provider>
  );
}

// --- Followed team: full dashboard from the per-team endpoints --------------

function FollowedTeamLoader({
  teamId,
  onClose,
}: {
  teamId: string;
  onClose: () => void;
}) {
  const teamsQuery = useTeams();
  const mapQuery = useMap();
  const scheduleQuery = useSchedule(localDayOffset(-1), localDayOffset(45), teamId);
  const resultsQuery = useResults(teamId, 12);
  const rosterQuery = useRoster(teamId);
  const newsQuery = useNews({ teamId });

  const team = teamsQuery.data?.teams.find((t) => t.id === teamId);
  const league = teamsQuery.data?.leagues.find((l) => l.id === team?.league_id);
  // The season's record and the place in the table. A ranking of people has
  // neither, and the table is the one the League view already asks for.
  const standings = useStandings(
    league === undefined || isIndividualSport(league.sport) ? undefined : league.id,
  ).data;
  const stadiumRow = mapQuery.data?.teams.find((t) => t.team_id === teamId);

  const profile: TeamProfile | null = useMemo(() => {
    if (!team) return null;
    const fixtures = (scheduleQuery.data ?? [])
      .filter((g) => g.phase === "scheduled" || g.phase === "in_progress")
      .slice(0, 6);
    const results = (resultsQuery.data ?? []).slice(0, 8);
    return {
      name: team.name,
      abbreviation: team.abbreviation,
      color: team.color,
      leagueId: team.league_id,
      sport: league?.sport ?? null,
      subtitle: league?.name ?? "",
      season: seasonLine(standings, (row) => row.team_id === teamId),
      nextMatch: fixtures[0] ?? null,
      fixtures,
      results,
      roster: rosterQuery.data?.players ?? [],
      news: (newsQuery.data ?? []).slice(0, 6),
      stadium: stadiumRow
        ? {
            venue: stadiumRow.venue,
            location: stadiumRow.location,
            capacity: stadiumRow.capacity,
            imageUrl: stadiumRow.image_url,
            description: stadiumRow.venue_description,
          }
        : null,
      description: stadiumRow?.description ?? null,
      descriptionSource: stadiumRow?.description_source ?? null,
      founded: stadiumRow?.founded_year ?? null,
    };
  }, [team, teamId, league, standings, scheduleQuery.data, resultsQuery.data, rosterQuery.data, newsQuery.data, stadiumRow]);

  return (
    <TeamProfileView
      profile={profile}
      isLoading={!team && teamsQuery.isLoading}
      isError={teamsQuery.isError && !team}
      onRetry={() => void teamsQuery.refetch()}
      onClose={onClose}
    />
  );
}

// --- Competition nation: by-name profile from the /nation endpoint ----------

function NationLoader({
  leagueId,
  name,
  onClose,
}: {
  leagueId: string;
  name: string;
  onClose: () => void;
}) {
  const { data, isLoading, isError, refetch } = useNation(leagueId, name);
  const mapQuery = useMap();

  // This nation is plotted on the map, so the stadium cache already knows its
  // home ground — match it by league + name (case-insensitive) and fold the
  // venue/photo/capacity into the profile. That guarantees a competition team
  // always shows SOMETHING (its crest + home stadium) even out of season when
  // it has no synced games, and works whether the page was opened from the
  // map or a standings row.
  const target = name.trim().toLowerCase();
  const mapRow = mapQuery.data?.teams.find(
    (t) =>
      t.source === "competition" &&
      t.league_id === leagueId &&
      t.name.trim().toLowerCase() === target,
  );
  // The pin is the team's HOME ground only when it isn't a next-match host
  // placement: during an active tournament a nation is plotted at the match
  // venue (e.g. a World Cup team at Levi's Stadium), which isn't its stadium —
  // those teams have fixtures/results to fill the page instead.
  const homeGround = mapRow && !mapRow.next_opponent ? mapRow : null;

  const league = useTeams().data?.leagues.find((entry) => entry.id === leagueId);
  const sport = league?.sport ?? mapRow?.sport ?? null;
  // Any team in a table that is not followed opens here, a basketball club
  // as much as a nation, so its record comes from the table it was opened
  // from and is written the sport's own way.
  const standings = useStandings(
    league === undefined || isIndividualSport(league.sport) ? undefined : leagueId,
  ).data;

  const profile: TeamProfile | null = useMemo(() => {
    // Prefer the live /nation dashboard; fall back to the map row so a plotted
    // team still gets a page even if /nation has nothing for it.
    if (!data && !mapRow) return null;
    const fixtures = data?.fixtures ?? [];
    const results = data?.results ?? [];
    return {
      name: data?.name ?? mapRow?.name ?? name,
      abbreviation: data?.abbreviation ?? mapRow?.abbreviation ?? null,
      color: data?.color ?? mapRow?.color ?? null,
      leagueId,
      sport,
      subtitle:
        data?.group ?? data?.league_name ?? mapRow?.group ?? mapRow?.league_name ?? "",
      season: seasonLine(
        standings,
        (row) => row.team_name.trim().toLowerCase() === target,
      ),
      nextMatch: fixtures[0] ?? null,
      fixtures: fixtures.slice(0, 6),
      results: results.slice(0, 8),
      roster: [],
      news: [],
      stadium: homeGround
        ? {
            venue: homeGround.venue,
            location: homeGround.location,
            capacity: homeGround.capacity,
            imageUrl: homeGround.image_url,
            description: homeGround.venue_description,
          }
        : null,
      description: homeGround?.description ?? null,
      descriptionSource: homeGround?.description_source ?? null,
      founded: homeGround?.founded_year ?? null,
    };
  }, [data, mapRow, homeGround, name, target, leagueId, sport, standings]);

  return (
    <TeamProfileView
      profile={profile}
      // Only block on /nation while we have nothing at all to show; a known
      // map row lets the page render immediately and enrich when data lands.
      isLoading={isLoading && !mapRow && !data}
      isError={isError && !mapRow}
      onRetry={() => void refetch()}
      onClose={onClose}
    />
  );
}
