/**
 * TanStack Query hooks — thin, typed wrappers over the API client with
 * stable query keys. Views consume these exclusively; no component
 * touches fetch/api directly.
 */

import {
  keepPreviousData,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import { api, ApiError } from "./api";
import { localDateKey, localKeyFromDate } from "./lib/time";
import type {
  Bracket,
  CatalogLeaguesResponse,
  CatalogTeamsResponse,
  CurrentSelectionsResponse,
  Game,
  GameDetail,
  GameOdds,
  MapResponse,
  Matchup,
  Meta,
  NewsItem,
  NewsRefreshResult,
  NewsScope,
  NotificationPrefsResponse,
  OnThisDay,
  PlayerFollow,
  PlayerFollowIn,
  Roster,
  Nation,
  Scorers,
  SetupStatus,
  SportEvent,
  Standings,
  StatLeaders,
  TeamsResponse,
  TodayResponse,
  Weather,
} from "./types";

const FIVE_MINUTES = 300_000;

/**
 * Adaptive polling for the Today view:
 * - any game in progress         -> 30s
 * - any game scheduled for the
 *   local "today"                -> 60s
 * - otherwise                    -> 5min
 */
export function todayRefetchInterval(
  data: TodayResponse | undefined,
): number {
  if (data === undefined) {
    return FIVE_MINUTES;
  }
  if (data.games.some((game) => game.phase === "in_progress")) {
    return 30_000;
  }
  const todayKey = localDateKey(new Date().toISOString());
  const hasScheduledToday = data.games.some(
    (game) =>
      game.phase === "scheduled" && localDateKey(game.start_time) === todayKey,
  );
  if (hasScheduledToday) {
    return 60_000;
  }
  return FIVE_MINUTES;
}

export function useTeams(): UseQueryResult<TeamsResponse> {
  return useQuery({
    queryKey: ["teams"],
    queryFn: () => api.teams(),
    staleTime: Infinity,
  });
}

/**
 * App metadata, including the backend's configured timezone.
 *
 * Effectively static — it only changes when the server restarts with a new
 * SPORTSDASH_TIMEZONE or version — so it is fetched once and never
 * refetched. Anything whose calendar DAY is fixed by the server (a golf
 * tournament's span, which the `.ics` feed already dates in this zone)
 * should render against this rather than the browser's zone.
 */
export function useMeta(): UseQueryResult<Meta> {
  return useQuery({
    queryKey: ["meta"],
    queryFn: () => api.meta(),
    staleTime: Infinity,
  });
}

export function useToday(): UseQueryResult<TodayResponse> {
  return useQuery({
    queryKey: ["today"],
    queryFn: () => api.today(),
    refetchInterval: (query) => todayRefetchInterval(query.state.data),
  });
}

/**
 * Stadium locations for the Map view. Followed teams' coordinates are
 * resolved by the daily backend job and change rarely. Active-competition
 * teams (`source === "competition"`), however, resolve progressively: each
 * `/api/map` call geocodes only a bounded slice and caches it, so unresolved
 * nations fill in on later calls (and the background job warms the cache).
 * When a competition is present we therefore poll on a short interval so the
 * full field (e.g. 48 World Cup nations) populates without a manual reload;
 * with only followed teams the payload is effectively static (no polling).
 *
 * `days` is the upcoming-games window (1–30, the map's slider) and is part of
 * the query key so changing it refetches. Polling also kicks in while any
 * upcoming game is present, since a game at an unlocated venue resolves its
 * coordinates on a later poll (the backend geocodes it in the background).
 */
export function useMap(days?: number): UseQueryResult<MapResponse> {
  return useQuery({
    queryKey: ["map", days ?? null],
    queryFn: () => api.map(days),
    staleTime: 30_000,
    // A wider window keeps the pins it already has while the rest arrive.
    placeholderData: keepPreviousData,
    refetchInterval: (query) => {
      const data = query.state.data;
      const hasCompetition = data?.teams.some(
        (team) => team.source === "competition",
      );
      const hasGames = (data?.games.length ?? 0) > 0;
      return hasCompetition || hasGames ? 30_000 : false;
    },
  });
}

/**
 * Options for a query that a long-lived view keeps on screen. By default
 * these queries are fetched once and left alone, which suits a view the
 * user opens, reads and leaves. Today never unmounts, so it asks for a
 * refresh on a beat instead.
 */
export interface RefreshOptions {
  /** Refetch this often, in ms, while a component is using the query. */
  refetchInterval?: number;
}

export function useSchedule(
  start: string,
  end: string,
  teamId?: string,
  options?: RefreshOptions,
): UseQueryResult<Game[]> {
  return useQuery({
    queryKey: ["schedule", start, end, teamId ?? null],
    queryFn: () => api.schedule({ start, end, teamId }),
    refetchInterval: options?.refetchInterval,
  });
}

/**
 * Leaderboard competitions (golf tournaments — golf is the only sport modeled
 * as an Event) over a local-day range: the calendar's multi-day spans.
 * Deliberately a sibling of `useSchedule` rather than an extension of it:
 * `/events` already takes the same inclusive local-day window, and a
 * tournament OVERLAPS a range where a game merely falls inside one, so the
 * two queries can't share a shape. The calendar passes the same padded range
 * to both.
 */
export function useEvents(
  start: string,
  end: string,
): UseQueryResult<SportEvent[]> {
  return useQuery({
    queryKey: ["events", start, end],
    queryFn: () => api.events({ start, end }),
  });
}

/**
 * Venue forecasts for a set of games (the calendar's outdoor scheduled
 * games), as a { gameId -> Weather } map. Disabled when there are no ids.
 * The backend reuses the same per-game weather logic as the detail modal
 * and the upstream service caches ~45min, so this is cheap to refetch; the
 * sorted-id key keeps the cache stable as the visible range shifts.
 */
export function useScheduleWeather(
  ids: string[],
): UseQueryResult<Record<string, Weather>> {
  return useQuery({
    queryKey: ["schedule-weather", [...ids].sort().join(",")],
    queryFn: () => api.scheduleWeather(ids),
    enabled: ids.length > 0,
    staleTime: 30 * 60_000,
  });
}

/**
 * Betting lines + win-probability for a set of games, keyed by game id.
 * Mirrors `useScheduleWeather`: the caller passes the visible (scheduled /
 * live) game ids and threads the resulting map into the cards. Lines drift
 * slowly and the backend caches them ~10 min, so a 5-minute stale window
 * keeps cards quiet without going stale.
 *
 * The query is keyed by the list of games, so a list that changes (a game
 * ends, the day turns) is a new query with nothing loaded. The freshness
 * keeper (lib/freshness.ts) sets a key default that lets the last list's
 * answer stand in until the new one lands: the map is keyed by game id, so
 * a game in both lists keeps its own line and a game that left is simply
 * not looked up. Pass no `placeholderData` here: an option on the hook,
 * even `undefined`, would beat that default (freshness.test.ts guards it).
 */
export function useGameOdds(
  ids: string[],
): UseQueryResult<Record<string, GameOdds>> {
  return useQuery({
    queryKey: ["game-odds", [...ids].sort().join(",")],
    queryFn: () => api.odds(ids),
    enabled: ids.length > 0,
    staleTime: 5 * 60_000,
  });
}

/**
 * On-demand box-score drill-down for a single game. Disabled until an id is
 * provided (the modal opens with a game id), so closing the modal stops the
 * polling. While the game is in progress the line score / performers keep
 * refreshing every 30s; once it is final the summary never changes, so we
 * treat it as permanently fresh and stop refetching.
 */
export function useGameDetail(
  gameId: string | undefined,
  options?: {
    /**
     * False parks the query: it keeps what it has and stops polling, and
     * refetches when re-enabled if that is stale. For a caller that stays
     * mounted while hidden; passing no id instead would drop the data.
     */
    enabled?: boolean;
  },
): UseQueryResult<GameDetail> {
  return useQuery({
    queryKey: ["game-detail", gameId ?? null],
    queryFn: () => {
      if (gameId === undefined) {
        throw new Error("useGameDetail: gameId is required");
      }
      return api.gameDetail(gameId);
    },
    enabled: !!gameId && (options?.enabled ?? true),
    refetchInterval: (query) =>
      query.state.data?.game.phase === "in_progress" ? 30_000 : false,
    staleTime: (query) =>
      query.state.data?.game.phase === "final" ? Infinity : 30_000,
  });
}

/**
 * Assembled pre-game preview (odds/win-prob, form, head-to-head, lineups,
 * weather, injuries) for one game. Disabled until an id is given. Refreshes
 * while the game is scheduled (lines/lineups move); a final game is static.
 */
export function useMatchup(
  gameId: string | undefined,
): UseQueryResult<Matchup> {
  return useQuery({
    queryKey: ["matchup", gameId ?? null],
    queryFn: () => {
      if (gameId === undefined) {
        throw new Error("useMatchup: gameId is required");
      }
      return api.matchup(gameId);
    },
    enabled: !!gameId,
    staleTime: 5 * 60_000,
  });
}

export function useStandings(
  leagueId: string | undefined,
  season?: number,
  options?: RefreshOptions,
): UseQueryResult<Standings> {
  return useQuery({
    queryKey: ["standings", leagueId ?? null, season ?? "current"],
    queryFn: () => {
      if (leagueId === undefined) {
        throw new Error("useStandings: leagueId is required");
      }
      return api.standings(leagueId, season);
    },
    enabled: !!leagueId,
    // A past season's table never changes; the current one refetches
    // on the default policy. A 404 means "no archive for that season".
    // Spread, not `x ? y : undefined`: an explicit undefined overrides the
    // app-wide defaults (30 s stale time, one retry) for the live table.
    ...(season !== undefined ? { staleTime: Infinity, retry: false } : {}),
    refetchInterval: season !== undefined ? undefined : options?.refetchInterval,
  });
}

/**
 * A team's FINAL games from one past season. Disabled until a season is
 * picked; past seasons are immutable, so the cache never goes stale.
 */
export function useSeasonResults(
  teamId: string | undefined,
  season: number | undefined,
  options?: {
    /**
     * The season being played, not an archive: one failed request is worth
     * a retry — unless it is a 404, which is an answer ("no such season"),
     * not a failure.
     */
    live?: boolean;
  },
): UseQueryResult<Game[]> {
  return useQuery({
    queryKey: ["history-results", teamId ?? null, season ?? null],
    queryFn: () => {
      if (teamId === undefined || season === undefined) {
        throw new Error("useSeasonResults: teamId and season are required");
      }
      return api.historyResults(teamId, season);
    },
    enabled: !!teamId && season !== undefined,
    staleTime: Infinity,
    // A 404 means "no archive for that season" — don't hammer.
    retry: (failureCount, error) =>
      options?.live === true &&
      failureCount < 1 &&
      !(error instanceof ApiError && error.status === 404),
  });
}

/**
 * Followed teams' historical games on today's month-day. Keyed by the
 * viewer's LOCAL calendar day: the kiosk stays mounted for days, and the
 * Today poll re-renders the view (and so this hook), so the key flips at
 * midnight and mounts a fresh query instead of pinning yesterday's
 * anniversaries forever. The payload only changes when the day rolls over
 * (the backend caches it for 24h), so a 6h stale window keeps it to a few
 * fetches a day and never on focus; errors aren't retried — the Today view
 * simply hides the section — but the matching 6h refetchInterval lets a
 * failed boot-time fetch recover instead of hiding it until reload.
 */
export function useOnThisDay(): UseQueryResult<OnThisDay> {
  const dayKey = localKeyFromDate(new Date());
  return useQuery({
    queryKey: ["on-this-day", dayKey],
    queryFn: () => api.onThisDay(),
    staleTime: 6 * 60 * 60_000,
    refetchInterval: 6 * 60 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
}

export function useLeaders(
  leagueId: string | undefined,
): UseQueryResult<StatLeaders> {
  return useQuery({
    queryKey: ["leaders", leagueId ?? null],
    queryFn: () => {
      if (leagueId === undefined) {
        throw new Error("useLeaders: leagueId is required");
      }
      return api.leaders(leagueId);
    },
    enabled: !!leagueId,
  });
}

export function useScorers(
  leagueId: string | undefined,
): UseQueryResult<Scorers> {
  return useQuery({
    queryKey: ["scorers", leagueId ?? null],
    queryFn: () => {
      if (leagueId === undefined) {
        throw new Error("useScorers: leagueId is required");
      }
      return api.scorers(leagueId);
    },
    enabled: !!leagueId,
  });
}

export function useBracket(
  leagueId: string | undefined,
): UseQueryResult<Bracket> {
  return useQuery({
    queryKey: ["bracket", leagueId ?? null],
    queryFn: () => {
      if (leagueId === undefined) {
        throw new Error("useBracket: leagueId is required");
      }
      return api.bracket(leagueId);
    },
    enabled: !!leagueId,
  });
}

export function useNation(
  leagueId: string | null,
  name: string | null,
): UseQueryResult<Nation> {
  return useQuery({
    queryKey: ["nation", leagueId ?? null, name ?? null],
    queryFn: () => {
      if (leagueId === null || name === null) {
        throw new Error("useNation: leagueId and name are required");
      }
      return api.nation(leagueId, name);
    },
    enabled: leagueId !== null && name !== null,
  });
}

export function useRoster(teamId: string | undefined): UseQueryResult<Roster> {
  return useQuery({
    queryKey: ["roster", teamId ?? null],
    queryFn: () => {
      if (teamId === undefined) {
        throw new Error("useRoster: teamId is required");
      }
      return api.roster(teamId);
    },
    enabled: !!teamId,
  });
}

export function useResults(
  teamId: string | undefined,
  limit?: number,
  options?: RefreshOptions,
): UseQueryResult<Game[]> {
  return useQuery({
    queryKey: ["results", teamId ?? null, limit ?? null],
    queryFn: () => {
      if (teamId === undefined) {
        throw new Error("useResults: teamId is required");
      }
      return api.results(teamId, limit);
    },
    enabled: !!teamId,
    refetchInterval: options?.refetchInterval,
  });
}

export function useNews(scope?: NewsScope): UseQueryResult<NewsItem[]> {
  return useQuery({
    queryKey: ["news", scope?.teamId ?? null, scope?.leagueId ?? null],
    queryFn: () => api.news(scope),
    refetchInterval: FIVE_MINUTES,
  });
}

/** How often a news feed is read again. The News screen says so in words. */
export const NEWS_REFETCH_MS = FIVE_MINUTES;

/**
 * One news feed per scope, held side by side: the News screen puts a count
 * on every filter and has each filter's list in hand before it is pressed.
 * `undefined` in the list is the unscoped feed. `limit` is part of the key,
 * so these entries are never shared with `useNews`, which sends none.
 *
 * `poll` false stops the five-minute reads: that is one request per scope
 * each time, and a view stays mounted while another tab is showing. The
 * caller reads again itself when it comes back to feeds grown old.
 */
export function useNewsFeeds(
  scopes: readonly (NewsScope | undefined)[],
  limit: number,
  poll = true,
): UseQueryResult<NewsItem[]>[] {
  return useQueries({
    queries: scopes.map((scope) => ({
      queryKey: ["news", scope?.teamId ?? null, scope?.leagueId ?? null, limit],
      queryFn: () => api.news(scope, limit),
      refetchInterval: poll ? NEWS_REFETCH_MS : (false as const),
    })),
  });
}

/**
 * Manual on-demand news refresh (the "Refresh" button). Triggers a
 * server-side fetch of the latest articles for the given team or competition
 * (or all followed teams + competitions when omitted), then invalidates every
 * cached news query so the list reloads with whatever was just stored.
 */
export function useRefreshNews(
  scope?: NewsScope,
): UseMutationResult<NewsRefreshResult, Error, void> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.refreshNews(scope),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["news"] });
    },
  });
}

/**
 * Polling for the setup status: every 5s while the backend reports a refresh
 * in flight, otherwise never. The status is the only signal that the refresh
 * a save kicked has finished, and that pass takes anywhere from seconds to
 * minutes — so it is watched while it runs and left alone once it is done.
 */
export function statusRefetchInterval(
  data: SetupStatus | undefined,
): number | false {
  return data?.refreshing ? 5_000 : false;
}

/**
 * Onboarding gate. staleTime 0 so re-checks after setup mutations always
 * hit the backend instead of trusting a cached "not onboarded". It doubles
 * as the refresh watch (see `statusRefetchInterval`): App refetches
 * everything once `refreshing` clears.
 */
export function useSetupStatus(): UseQueryResult<SetupStatus> {
  return useQuery({
    queryKey: ["setup-status"],
    queryFn: () => api.setupStatus(),
    staleTime: 0,
    refetchInterval: (query) => statusRefetchInterval(query.state.data),
  });
}

/**
 * The followed set as wizard selections, for the manage-mode editor to open
 * on. Never served from cache: the editor seeds itself from this once, and
 * a copy kept from an earlier open would seed it with follows that a save
 * has since changed. gcTime 0 drops the entry the moment the editor closes,
 * so every open starts from a fresh request.
 */
export function useSetupSelection(): UseQueryResult<CurrentSelectionsResponse> {
  return useQuery({
    queryKey: ["setup-selection"],
    queryFn: () => api.setupSelection(),
    staleTime: 0,
    gcTime: 0,
  });
}

export function useSetupLeagues(): UseQueryResult<CatalogLeaguesResponse> {
  return useQuery({
    queryKey: ["setup-leagues"],
    queryFn: () => api.setupLeagues(),
    staleTime: Infinity, // static catalog — never changes within a session
  });
}

export function useSetupTeams(
  leagueId: string | undefined,
): UseQueryResult<CatalogTeamsResponse> {
  return useQuery({
    queryKey: ["setup-teams", leagueId ?? null],
    queryFn: () => {
      if (leagueId === undefined) {
        throw new Error("useSetupTeams: leagueId is required");
      }
      return api.setupTeams(leagueId);
    },
    enabled: !!leagueId,
    staleTime: FIVE_MINUTES, // backend caches the ESPN catalog for 1h
  });
}

/** Each catalog as it stands, in the order asked; the same array while unchanged. */
const catalogData = (
  results: UseQueryResult<CatalogTeamsResponse>[],
): (CatalogTeamsResponse | undefined)[] => results.map((result) => result.data);

/**
 * The setup catalogs of several leagues at once, answered in the order
 * asked: the Matchup picker lists games from more than one league. These
 * are the entries `useSetupTeams` reads, so a catalog already fetched for
 * the League view is not asked for twice.
 */
export function useSetupTeamsFor(
  leagueIds: readonly string[],
): (CatalogTeamsResponse | undefined)[] {
  return useQueries({
    queries: leagueIds.map((leagueId) => ({
      queryKey: ["setup-teams", leagueId],
      queryFn: () => api.setupTeams(leagueId),
      staleTime: FIVE_MINUTES,
    })),
    combine: catalogData,
  });
}

// No component calls this today: the preferences UI was removed from
// SettingsView on 2026-08-19 pending an end-to-end test of the notification
// path (see ROADMAP). The endpoint and this typed client both still work.
export function useNotificationPrefs(): UseQueryResult<NotificationPrefsResponse> {
  return useQuery({
    queryKey: ["notification-prefs"],
    queryFn: () => api.notificationPrefs(),
    staleTime: FIVE_MINUTES,
  });
}

/**
 * Individually-followed players (keyed by bare ESPN athlete id). Follows
 * only change through the mutations below — which invalidate this key — so
 * a 5-minute stale window keeps the star toggles cheap without going stale.
 */
export function usePlayerFollows(): UseQueryResult<PlayerFollow[]> {
  return useQuery({
    queryKey: ["player-follows"],
    queryFn: () => api.playerFollows(),
    staleTime: FIVE_MINUTES,
  });
}

/**
 * Follow one player. Invalidates the follows list and every league's
 * leaders board (key prefix ["leaders"]): `StatLeader.followed` is stamped
 * per-request server-side, so cached boards must refetch to show the star.
 */
export function useFollowPlayer(): UseMutationResult<
  PlayerFollow,
  Error,
  { athleteId: string; body: PlayerFollowIn }
> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ athleteId, body }) => api.followPlayer(athleteId, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["player-follows"] });
      void queryClient.invalidateQueries({ queryKey: ["leaders"] });
    },
  });
}

/** Unfollow one player; invalidation mirrors `useFollowPlayer`. */
export function useUnfollowPlayer(): UseMutationResult<void, Error, string> {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (athleteId) => api.unfollowPlayer(athleteId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["player-follows"] });
      void queryClient.invalidateQueries({ queryKey: ["leaders"] });
    },
  });
}
