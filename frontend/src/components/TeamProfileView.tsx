import { useState, type ReactNode } from "react";

import {
  useFollowPlayer,
  usePlayerFollows,
  useTeams,
  useUnfollowPlayer,
} from "../hooks";
import { fightMethodLabel, fightResultOf } from "../lib/fight";
import { countOf, isIndividualSport, showsScore, sportWords } from "../lib/labels";
import { formatShortDate, formatTime, longDay, relativeTime } from "../lib/time";
import type { Game, NewsItem, Player, Sport } from "../types";
import { venueParts } from "../views/map/model";
import { IdentityContext, SideBlock } from "../views/matchup/parts";
import { headlineOf } from "../views/news/model";
import type { Outcome } from "../views/today/model";
import {
  Button,
  FormStrip,
  Loading,
  OutcomeSquare,
  PanelBand,
  PanelFacts,
  PanelNote,
  SidePanel,
  SpotChip,
  TeamBlock,
} from "./bs";
import { useMapFocus } from "./MapFocusContext";
import {
  NO_PLAYER_FOLLOW_SPORTS,
  bareAthleteId,
  opponentOf,
  ownSide,
  resultOf,
  runRecord,
  type SeasonLine,
} from "./team/model";
import { useLeagueIdentify } from "./useLeagueIdentify";

/**
 * Normalized, presentation-ready profile for ONE team, built by either the
 * followed-team loader or the competition-nation loader, so clubs and
 * nations share the same page.
 */
export interface TeamProfile {
  name: string;
  abbreviation: string | null;
  color: string | null;
  leagueId: string;
  sport: Sport | null;
  subtitle: string; // league name, or group ("Group C")
  /** From the league's table; null without a row in one. */
  season: SeasonLine | null;
  nextMatch: Game | null;
  fixtures: Game[]; // upcoming, the next match first
  results: Game[]; // recent, newest first
  roster: Player[]; // [] for nations
  news: NewsItem[]; // [] for nations
  stadium: {
    venue: string | null;
    location: string | null;
    capacity: number | null;
    imageUrl: string | null;
    description: string | null; // stadium "About" prose (TheSportsDB)
  } | null;
  description: string | null; // club "About" history paragraph
  descriptionSource: string | null; // "thesportsdb" | "wikipedia" (attribution)
  founded: number | null; // founding year
}

/** How many results the form strip beside the record shows. */
const FORM_SHOWN = 5;
/** How much of a squad is open before "Show all". */
const SQUAD_SHOWN = 8;

/**
 * A team's or a nation's page, in the side panel the box score uses: who it
 * is and how it is doing, its next match, then its games, squad, news and
 * ground, each part only when there is something for it.
 */
export default function TeamProfileView({
  profile,
  isLoading,
  isError,
  onRetry,
  onClose,
}: {
  profile: TeamProfile | null;
  isLoading: boolean;
  isError: boolean;
  onRetry: () => void;
  onClose: () => void;
}) {
  const identify = useLeagueIdentify(profile?.leagueId);
  return (
    <SidePanel
      label={profile?.name ?? "Team page"}
      title="Team page"
      note={profile?.subtitle || undefined}
      onClose={onClose}
    >
      {profile !== null && !isLoading ? (
        <IdentityContext.Provider value={identify}>
          {/* Keyed by team, so another team's page starts folded up again. */}
          <Page key={profile.name} profile={profile} onClose={onClose} />
        </IdentityContext.Provider>
      ) : isError || !isLoading ? (
        <PanelNote onRetry={onRetry}>Couldn’t load this team.</PanelNote>
      ) : (
        <Loading label="Loading the team page">
          <div className="flex items-center gap-4 px-5 py-5">
            <span className="h-16 w-16 bg-hair" />
            <span className="h-9 w-56 bg-hair" />
          </div>
          <div className="h-28 border-t border-hair bg-tint" />
          {Array.from({ length: 6 }, (_, index) => (
            <div key={index} className="h-11 border-t border-hair" />
          ))}
        </Loading>
      )}
    </SidePanel>
  );
}

function Page({ profile, onClose }: { profile: TeamProfile; onClose: () => void }) {
  const { stadium, nextMatch } = profile;
  // The next match has a block of its own above the list.
  const fixtures = profile.fixtures.filter((game) => game.id !== nextMatch?.id);
  const ground = stadium?.venue ? venueParts(stadium.venue, stadium.location) : null;
  const under = [profile.season?.place, ground?.title].filter(Boolean).join(" · ");
  const about = profile.description !== null || profile.founded !== null;
  const empty =
    profile.fixtures.length === 0 &&
    profile.results.length === 0 &&
    profile.roster.length === 0 &&
    profile.news.length === 0 &&
    ground === null;

  return (
    <>
      <div className="flex min-w-0 items-center gap-3 px-5 py-5 sm:gap-4">
        <TeamBlock
          name={profile.name}
          abbreviation={profile.abbreviation}
          color={profile.color}
          size={64}
          className="max-sm:h-11 max-sm:w-11 max-sm:text-lg"
        />
        <div className="min-w-0">
          <p className="m-0 font-condensed text-[1.75rem] font-bold uppercase leading-[0.95] [overflow-wrap:anywhere] sm:text-[2.25rem]">
            {profile.name}
          </p>
          {under !== "" && <p className="m-0 mt-1 text-sm text-ink-2">{under}</p>}
        </div>
      </div>
      <Standing profile={profile} />
      {nextMatch !== null && (
        <NextMatch game={nextMatch} name={profile.name} onClose={onClose} />
      )}
      {fixtures.length > 0 && (
        <Part title="Fixtures">
          <GameList games={fixtures} name={profile.name} />
        </Part>
      )}
      {profile.results.length > 0 && (
        <Part title="Results" summary="Newest first">
          <GameList games={profile.results} name={profile.name} played />
        </Part>
      )}
      {profile.roster.length > 0 && <Squad profile={profile} />}
      {profile.news.length > 0 && (
        <Part title="News">
          <News items={profile.news} />
        </Part>
      )}
      {stadium !== null && ground !== null && (
        <Part title="Stadium">
          {stadium.imageUrl !== null && <GroundPhoto src={stadium.imageUrl} />}
          <PanelFacts
            rows={[
              { label: "Home", value: ground.title },
              ...(ground.place === null ? [] : [{ label: "Place", value: ground.place }]),
              ...(stadium.capacity === null
                ? []
                : [{ label: "Capacity", value: stadium.capacity.toLocaleString("en-US") }]),
            ]}
          />
          {stadium.description !== null && (
            <Prose text={stadium.description} source="thesportsdb" of="the stadium" ruled />
          )}
        </Part>
      )}
      {about && (
        <Part
          title="About"
          summary={profile.founded === null ? undefined : `Founded ${profile.founded}`}
        >
          {profile.description !== null && (
            <Prose
              text={profile.description}
              source={profile.descriptionSource}
              of={profile.name}
            />
          )}
        </Part>
      )}
      {empty && (
        <PanelNote>No games, squad or news available right now.</PanelNote>
      )}
    </>
  );
}

function Part({
  title,
  summary,
  children,
}: {
  title: string;
  summary?: string;
  children: ReactNode;
}) {
  return (
    <section aria-label={title}>
      <PanelBand title={title} summary={summary} />
      {children}
    </section>
  );
}

/**
 * How the team is doing: the season's record from its table and its last
 * five results. Without a row in a table (a cup, a table not loaded) the
 * record is that of the results on the page, and says so.
 */
function Standing({ profile }: { profile: TeamProfile }) {
  const results = profile.results
    .map((game) => resultOf(game, profile.name))
    .filter((result): result is Outcome => result !== null);
  const { season } = profile;
  if (!season?.record && results.length === 0) return null;
  const words = sportWords(profile.sport ?? undefined);
  const figure = season?.record
    ? { value: season.record, label: season.span }
    : {
        value: runRecord(results, profile.sport),
        label: `in the last ${countOf(results.length, words)}`,
      };
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 border-t border-hair px-5 py-3">
      <span className="flex items-baseline gap-2.5">
        <span className="font-condensed text-[2rem] font-bold leading-none tabular-nums">
          {figure.value}
        </span>
        <span className="text-sm text-ink-2">
          {[figure.label, season?.points == null ? null : `${season.points} pts`]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </span>
      {results.length > 0 && (
        <FormStrip
          results={results.slice(0, FORM_SHOWN)}
          label={`${profile.name}, newest first`}
        />
      )}
    </div>
  );
}

/** "vs" at home, "at" away; two people always meet "vs". */
function meets(game: Game, name: string): "vs" | "at" {
  return isIndividualSport(game.sport) || ownSide(game, name) === "home" ? "vs" : "at";
}

/** The next match, and the way to it on the Map. */
function NextMatch({
  game,
  name,
  onClose,
}: {
  game: Game;
  name: string;
  onClose: () => void;
}) {
  const { requestFocus } = useMapFocus();
  const opponent = opponentOf(game, name);
  const live = game.phase === "in_progress";
  const title = live ? "Playing now" : "Next match";
  const showOnMap = () => {
    const side = ownSide(game, name);
    requestFocus({
      gameId: game.id,
      venue: game.venue,
      teamId: game[side].team_id,
      isHome: side === "home",
    });
    onClose();
  };
  return (
    <section
      aria-label={title}
      className="flex flex-col gap-3 border-t-2 border-ink bg-tint px-5 py-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <h3 className="bs-label m-0">{title}</h3>
        {live && <SpotChip>Live</SpotChip>}
      </div>
      <div className="flex items-center gap-3">
        <SideBlock side={opponent} leagueId={game.league_id} size={52} />
        <div className="min-w-0">
          <p className="m-0 font-condensed text-[1.625rem] font-bold uppercase leading-none [overflow-wrap:anywhere]">
            {meets(game, name)} {opponent.name}
          </p>
          <p className="m-0 mt-1 text-sm text-ink-2">
            {longDay(game.start_time)}, {formatTime(game.start_time)}
            {game.venue ? ` · ${venueParts(game.venue).title}` : ""}
          </p>
        </div>
      </div>
      <div>
        <Button onClick={showOnMap}>View on map</Button>
      </div>
    </section>
  );
}

/** Fixtures with their times, or results with the team's own score first. */
function GameList({
  games,
  name,
  played = false,
}: {
  games: readonly Game[];
  name: string;
  played?: boolean;
}) {
  // One width for every score in the list, so the squares beside them line up.
  const wide = games.some(
    (game) => Math.max(game.home.score ?? 0, game.away.score ?? 0) > 99,
  );
  return (
    <ul className="m-0 list-none p-0">
      {games.map((game) => {
        const opponent = opponentOf(game, name);
        const own = game[ownSide(game, name)];
        const result = played ? resultOf(game, name) : null;
        const fight = played ? fightResultOf(game) : null;
        return (
          <li
            key={game.id}
            className="flex items-center gap-2.5 border-t border-hair px-5 py-2.5 first:border-t-0 sm:gap-3"
          >
            <span className="w-[3.25rem] flex-none font-condensed text-lg font-bold uppercase leading-none tabular-nums sm:w-[4.25rem]">
              {formatShortDate(game.start_time)}
            </span>
            <span className="bs-label w-[1.125rem] flex-none sm:w-[1.375rem]">
              {meets(game, name)}
            </span>
            <SideBlock side={opponent} leagueId={game.league_id} />
            <span className="min-w-0 flex-1 font-semibold leading-tight [overflow-wrap:break-word]">
              {opponent.name}
            </span>
            {!played ? (
              <span className="flex-none text-sm text-ink-2 tabular-nums">
                {game.phase === "in_progress" ? "Live" : formatTime(game.start_time)}
              </span>
            ) : (
              <>
                {result !== null && <OutcomeSquare result={result} className="flex-none" />}
                {showsScore(game) ? (
                  <span
                    className={
                      "flex-none text-right font-condensed text-2xl leading-none text-muted tabular-nums " +
                      (wide ? "min-w-[4.5rem]" : "min-w-[2.75rem]")
                    }
                  >
                    <span className="font-bold text-ink">{own.score}</span>–{opponent.score}
                  </span>
                ) : (
                  // A fight's score is a count of rounds; how it ended is the result.
                  fight !== null && (
                    <span className="flex-none text-sm text-ink-2">
                      {fightMethodLabel(fight.method)}
                    </span>
                  )
                )}
              </>
            )}
          </li>
        );
      })}
    </ul>
  );
}

// ── Squad ───────────────────────────────────────────────────────────────

/**
 * What the squad's follow stars need, or null where a player cannot be
 * followed from here. The profile is name-keyed (a nation has no team row
 * at all), so the followed team is found again by name. No such team, an
 * individual sport, a league that is not ESPN's (the follow endpoint
 * validates against ESPN roster rows, so a star could only 404) or a failed
 * follows request all hide the stars; the squad itself is unchanged.
 */
function usePlayerStars(name: string) {
  const teamsQuery = useTeams();
  const followsQuery = usePlayerFollows();
  const follow = useFollowPlayer();
  const unfollow = useUnfollowPlayer();
  // Two followed teams CAN share a display name (one club name across two
  // leagues); taking whichever row came first would attach follows to, and
  // delete follows from, the wrong team, so an ambiguous name has no stars.
  const namesakes = teamsQuery.data?.teams.filter((team) => team.name === name) ?? [];
  const team = namesakes.length === 1 ? namesakes[0] : undefined;
  const league = teamsQuery.data?.leagues.find((entry) => entry.id === team?.league_id);
  if (
    team === undefined ||
    league === undefined ||
    league.provider !== "espn" ||
    NO_PLAYER_FOLLOW_SPORTS.has(league.sport) ||
    followsQuery.data === undefined
  ) {
    return null;
  }
  // This team's follows only: ESPN athlete ids are unique per sport, so an
  // id match alone could fill (and unfollow) a stranger's star.
  const followed = new Set(
    followsQuery.data
      .filter((entry) => entry.team_id === team.id)
      .map((entry) => entry.athlete_id),
  );
  // Only the stars whose own requests are in flight are held. Follow and
  // unfollow can both be under way at once (one star on, another off before
  // the first settles), so each adds its id.
  const pending = new Set<string>();
  if (follow.isPending && follow.variables !== undefined) {
    pending.add(follow.variables.athleteId);
  }
  if (unfollow.isPending && unfollow.variables !== undefined) {
    pending.add(unfollow.variables);
  }
  return {
    isFollowed: (player: Player) => followed.has(bareAthleteId(player.id)),
    isPending: (player: Player) => pending.has(bareAthleteId(player.id)),
    toggle: (player: Player) => {
      const athleteId = bareAthleteId(player.id);
      if (followed.has(athleteId)) {
        unfollow.mutate(athleteId);
        return;
      }
      follow.mutate({
        athleteId,
        body: {
          name: player.name,
          team_id: team.id,
          league_id: team.league_id,
          position: player.position,
          photo_url: player.photo_url,
        },
      });
    },
  };
}

/** The follow star: filled when followed, held while its request is out. */
function FollowStar({
  name,
  followed,
  pending,
  onToggle,
}: {
  name: string;
  followed: boolean;
  pending: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={followed}
      aria-label={`${followed ? "Unfollow" : "Follow"} ${name}`}
      title={followed ? `Unfollow ${name}` : `Follow ${name}`}
      disabled={pending}
      onClick={onToggle}
      className="-my-2 inline-flex h-11 w-11 flex-none cursor-pointer items-center justify-center text-ink hover:bg-hover disabled:cursor-not-allowed disabled:opacity-40"
    >
      <svg
        viewBox="0 0 24 24"
        fill={followed ? "currentColor" : "none"}
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
        className="h-5 w-5"
        aria-hidden="true"
      >
        <path d="m12 2.6 2.95 5.9 6.55.95-4.75 4.6 1.12 6.5L12 17.5l-5.87 3.05 1.12-6.5-4.75-4.6 6.55-.95z" />
      </svg>
    </button>
  );
}

function Squad({ profile }: { profile: TeamProfile }) {
  const stars = usePlayerStars(profile.name);
  const [all, setAll] = useState(false);
  const { roster } = profile;
  const shown = all ? roster : roster.slice(0, SQUAD_SHOWN);
  const numbered = roster.some((player) => player.jersey_number);
  return (
    <Part
      title="Squad"
      summary={roster.length === 1 ? "1 player" : `${roster.length} players`}
    >
      <ul className="m-0 list-none p-0">
        {shown.map((player) => (
          <li
            key={player.id}
            className={
              "flex items-center gap-3 border-t border-hair py-2.5 pl-5 first:border-t-0 " +
              (stars === null ? "pr-5" : "pr-2")
            }
          >
            {numbered && (
              <span className="w-7 flex-none font-condensed text-lg font-semibold leading-none text-muted tabular-nums">
                {player.jersey_number}
              </span>
            )}
            <span className="min-w-0 flex-1">
              <span className="block font-semibold leading-snug [overflow-wrap:anywhere]">
                {player.name}
                {player.position !== null && player.position !== "" && (
                  <span className="bs-label ml-2">{player.position}</span>
                )}
              </span>
              {player.stat_line !== null && player.stat_line !== "" && (
                <span className="block text-sm text-ink-2 tabular-nums">
                  {player.stat_line}
                </span>
              )}
              {player.career_stat_line !== null && player.career_stat_line !== "" && (
                <span className="block text-sm text-muted tabular-nums">
                  Career {player.career_stat_line}
                </span>
              )}
            </span>
            {stars !== null && (
              <FollowStar
                name={player.name}
                followed={stars.isFollowed(player)}
                pending={stars.isPending(player)}
                onToggle={() => stars.toggle(player)}
              />
            )}
          </li>
        ))}
      </ul>
      {roster.length > SQUAD_SHOWN && (
        <p className="m-0 border-t border-hair px-5 py-3">
          <button
            type="button"
            aria-expanded={all}
            onClick={() => setAll((value) => !value)}
            className="bs-link cursor-pointer"
          >
            {all ? "Show fewer" : `Show all ${roster.length}`}
          </button>
        </p>
      )}
    </Part>
  );
}

// ── News, ground and prose ──────────────────────────────────────────────

function News({ items }: { items: readonly NewsItem[] }) {
  return (
    <ul className="m-0 list-none p-0">
      {items.map((item) => (
        <li key={item.id} className="border-t border-hair first:border-t-0">
          <a
            href={item.url}
            target="_blank"
            rel="noreferrer"
            className="bs-focus-inset block px-5 py-3 text-ink no-underline hover:bg-tint"
          >
            <span className="block font-semibold leading-snug [overflow-wrap:anywhere]">
              {headlineOf(item)}
            </span>
            <span className="mt-0.5 block text-sm text-muted">
              {[item.source, item.published_at ? relativeTime(item.published_at) : null]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </a>
        </li>
      ))}
    </ul>
  );
}

/** The ground, where there is a picture of it; nothing if it will not load. */
function GroundPhoto({ src }: { src: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return (
    <img
      src={src}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
      className="block aspect-[21/9] w-full border-b border-rule bg-tint object-cover"
    />
  );
}

/** Where "About" text came from (the backend's `description_source`). */
const SOURCE_LABEL: Record<string, string> = {
  thesportsdb: "TheSportsDB",
  wikipedia: "Wikipedia",
};

/**
 * Past roughly this many characters prose runs over four lines here and is
 * folded. Decided by length rather than by measuring: the same at any zoom,
 * and erring low only ever shows a harmless toggle.
 */
const FOLD_PAST = 240;

/** A passage folded to four lines behind "Read more", with its source. */
function Prose({
  text,
  source,
  of,
  ruled = false,
}: {
  text: string;
  source: string | null;
  /** What it is about, for the toggle's name: two can be on the page. */
  of: string;
  ruled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const folds = text.length > FOLD_PAST;
  return (
    <div className={"px-5 py-4" + (ruled ? " border-t border-hair" : "")}>
      {/* `pre-line` keeps the paragraph breaks TheSportsDB sends. */}
      <p
        className={
          "m-0 whitespace-pre-line leading-relaxed text-ink-2 [overflow-wrap:anywhere]" +
          (folds && !open ? " line-clamp-4" : "")
        }
      >
        {text}
      </p>
      {(folds || source !== null) && (
        <p className="m-0 mt-2 flex items-center justify-between gap-3 text-sm text-muted">
          {folds && (
            <button
              type="button"
              aria-expanded={open}
              aria-label={`${open ? "Show less" : "Read more"} about ${of}`}
              onClick={() => setOpen((value) => !value)}
              className="bs-link cursor-pointer"
            >
              {open ? "Show less" : "Read more"}
            </button>
          )}
          {source !== null && <span>via {SOURCE_LABEL[source] ?? source}</span>}
        </p>
      )}
    </div>
  );
}
