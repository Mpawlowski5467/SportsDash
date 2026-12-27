/**
 * Full-screen onboarding wizard.
 *
 * Flow: countries -> leagues -> teams -> review -> POST /setup/follow,
 * ending on a syncing screen that invalidates every cached query and polls
 * /today until games appear (or ~20s pass), then onComplete() fires.
 *
 * A first run starts empty. "manage" mode is the same wizard opened on the
 * followed set (`initial`, loaded by ManageTeamsWizard): the save
 * reconciles, keeping whatever is still selected and deleting the stored
 * data of whatever is not, so the editor has to start from what is followed
 * and the review step has to say what a save would unfollow.
 *
 * Every step stands beside the running list of picks, which carries Back and
 * Continue. Below `lg` that column is the bar at the foot of the screen, and
 * the list opens inside it.
 *
 * In "manage" mode a close button (or ESC) lets the user bail out without
 * touching anything — except while the save is in flight, when both are
 * inert; "first-run" mode has no escape hatch by design, though focus is
 * still trapped and the page scroll locked like any other overlay.
 */

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../../api";
import type { CatalogLeague } from "../../types";
import { useSetupLeagues } from "../../hooks";
import { apiErrorMessage } from "./errors";
import { useModalChrome } from "../modalChrome";
import { Button, Loading, Notice, PanelFacts, SectionHead } from "../bs";
import { everyGame, picksLine, plural, removedLine, sharedNoun } from "./model";
import {
  EMPTY_SELECTION,
  chosenLeagues,
  clearLeagueTeams,
  followAllIds,
  followedLeagues,
  pickTeamLeagueIds,
  rememberedLeagueIds,
  removedFromSeed,
  toFollowRequest,
  toggleFollowAll,
  toggleLeague,
  toggleTeam,
  totalSelected,
  type SelectionState,
  type WizardSeed,
} from "./selection";
import CountryStep from "./CountryStep";
import LeagueStep from "./LeagueStep";
import Picks from "./Picks";
import TeamsStep from "./TeamsStep";
import ReviewStep from "./ReviewStep";
import SyncingStep from "./SyncingStep";
import WizardFrame from "./WizardFrame";

type Step = "countries" | "leagues" | "teams" | "review" | "syncing";

/** Every step that can exist; a given run uses a subset (see `steps`). */
const ALL_STEPS: Step[] = [
  "countries",
  "leagues",
  "teams",
  "review",
  "syncing",
];

/**
 * The country step is offered only when some sport is actually organised by
 * country — today that is soccer alone (40 of 55 leagues across 21
 * countries), while the NBA, the NFL and the tours have one country or none.
 * Deriving it rather than hardcoding "soccer" means a future league in a new
 * country turns the step on by itself, and a catalog trimmed back to one
 * country per sport turns it off again instead of showing a map with a
 * single pin on it.
 */
function countryStepApplies(leagues: CatalogLeague[]): boolean {
  const bySport = new Map<string, Set<string>>();
  for (const league of leagues) {
    if (league.country_code === null) continue;
    const seen = bySport.get(league.sport) ?? new Set<string>();
    seen.add(league.country_code);
    bySport.set(league.sport, seen);
  }
  return [...bySport.values()].some((codes) => codes.size > 1);
}

const STEP_TITLES: Record<Step, string> = {
  countries: "Countries",
  leagues: "Leagues",
  teams: "Teams",
  review: "Review",
  syncing: "Syncing",
};

export interface Props {
  mode: "first-run" | "manage";
  // What the wizard opens on. Read once, on mount: it seeds the wizard's
  // own state, so a new value later neither resets nor remounts anything.
  // Absent for a first run, which starts empty on the first step.
  initial?: WizardSeed;
  onComplete: () => void;
  onClose?: () => void;
}

const NO_CLOSE = () => {};

export default function OnboardingWizard({
  mode,
  initial,
  onComplete,
  onClose,
}: Props) {
  const queryClient = useQueryClient();
  const [followPending, setFollowPending] = useState(false);
  const [followError, setFollowError] = useState<string | null>(null);
  // Closing is off while the save is in flight. The POST cannot be recalled,
  // so closing then would leave a save that lands with nobody to act on it:
  // no syncing step if it succeeds, and no error if it fails.
  const close = followPending ? undefined : onClose;
  // Shared modal chrome: ESC stack, scroll lock, focus trap, focus restore.
  // First-run mode deliberately stays non-dismissible (ESC hits a no-op)
  // but still traps focus and locks scroll like every other overlay.
  const dialogRef = useModalChrome(close ?? NO_CLOSE);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const picksId = useId();
  // Whether the list of picks is open in the bar, where there is no room to
  // keep it on screen.
  const [picksOpen, setPicksOpen] = useState(false);
  const leaguesQuery = useSetupLeagues();
  const catalog = useMemo(
    () => leaguesQuery.data?.leagues ?? [],
    [leaguesQuery.data],
  );
  const countries = useMemo(
    () => leaguesQuery.data?.countries ?? [],
    [leaguesQuery.data],
  );
  const hasCountryStep = useMemo(
    () => countryStepApplies(catalog),
    [catalog],
  );
  const steps = useMemo(
    () =>
      // Until the catalog says otherwise, all of them: the strip must not
      // gain a step as it loads.
      hasCountryStep || leaguesQuery.data === undefined
        ? ALL_STEPS
        : ALL_STEPS.filter((entry) => entry !== "countries"),
    [hasCountryStep, leaguesQuery.data],
  );

  const [step, setStep] = useState<Step>(initial?.step ?? "countries");

  // The catalog arrives after mount, so the opening step is a guess until it
  // does. If this run has no country step, step past it — but only from the
  // country step itself, so a user who has already moved on is never yanked
  // backwards by a late refetch.
  useEffect(() => {
    if (!hasCountryStep && step === "countries" && leaguesQuery.isSuccess) {
      setStep("leagues");
    }
  }, [hasCountryStep, step, leaguesQuery.isSuccess]);
  const [selectedCountryCodes, setSelectedCountryCodes] = useState<string[]>(
    initial?.selectedCountryCodes ?? [],
  );
  // Leagues, whole-league flags and team picks live in one value because
  // every change to them is a pure transition in selection.ts. It remembers
  // more than it follows — a deselected league keeps its picks — so the
  // steps are handed that module's effective view, never the raw fields.
  const [selection, setSelection] = useState<SelectionState>(
    initial ?? EMPTY_SELECTION,
  );

  const pickLeagueIds = pickTeamLeagueIds(selection);
  const chosen = chosenLeagues(selection);
  const follows = followedLeagues(selection);
  const removed = initial === undefined ? [] : removedFromSeed(initial, selection);
  const leagueById = useMemo(
    () => new Map(catalog.map((league) => [league.id, league])),
    [catalog],
  );
  const leagueName = (leagueId: string) => leagueById.get(leagueId)?.name ?? leagueId;
  const everything = (leagueId: string) => everyGame(leagueById.get(leagueId)?.sport);

  // A new step starts at its top with its title focused, so it is announced
  // and the arrow keys scroll it. Not on opening: the dialog has focus then.
  const shownStep = useRef(step);
  useEffect(() => {
    if (shownStep.current === step) return;
    shownStep.current = step;
    setPicksOpen(false);
    titleRef.current?.focus({ preventScroll: true });
    if (dialogRef.current !== null) dialogRef.current.scrollTop = 0;
  }, [step, dialogRef]);

  const toggleCountry = (code: string) => {
    setSelectedCountryCodes((current) =>
      current.includes(code)
        ? current.filter((existing) => existing !== code)
        : [...current, code],
    );
  };

  const confirmFollow = async () => {
    setFollowPending(true);
    setFollowError(null);
    try {
      await api.setupFollow(toFollowRequest(selection));
      // Here rather than left to the syncing step, because this line runs
      // whether or not the wizard is still mounted and that step only if it
      // is. A save that landed unseen would leave the dashboard on the old
      // followed set until a reload: `/teams` never goes stale by itself.
      void queryClient.invalidateQueries();
      setStep("syncing");
    } catch (err) {
      setFollowError(apiErrorMessage(err));
    } finally {
      setFollowPending(false);
    }
  };

  const frame = {
    dialogRef,
    steps: {
      names: steps.filter((entry) => entry !== "syncing").map((entry) => STEP_TITLES[entry]),
      at: steps.indexOf(step),
    },
    onClose: mode === "manage" ? onClose : undefined,
    closeDisabled: followPending,
  };

  if (step === "syncing") {
    return (
      <WizardFrame {...frame}>
        <SyncingStep onDone={onComplete} />
      </WizardFrame>
    );
  }

  const noun = sharedNoun(pickLeagueIds, leagueById);
  const title = {
    countries: "Where do you watch?",
    leagues: "Choose your leagues",
    teams: `Pick your ${plural(noun)}`,
    review: "Review your picks",
  }[step];
  const lead = {
    countries:
      "Pick the countries whose leagues you follow and the next step narrows to them. What belongs to no one country (the Champions League, the NBA, the tours) is offered either way.",
    leagues: `You pick ${plural(noun)} next. “Follow all” takes a whole league, every game.`,
    teams: "At least one, across the leagues you chose.",
    review:
      mode === "manage"
        ? "SportsDash will follow exactly these. Everything you kept stays as it is."
        : "SportsDash will follow these.",
  }[step];

  const back = {
    countries: () => {
      setSelectedCountryCodes([]);
      setStep("leagues");
    },
    leagues: hasCountryStep ? () => setStep("countries") : undefined,
    teams: () => setStep("leagues"),
    review: () => setStep(pickLeagueIds.length > 0 ? "teams" : "leagues"),
  }[step];
  const forward = {
    countries: {
      run: () => setStep("leagues"),
      ready: leaguesQuery.data !== undefined,
    },
    leagues: {
      run: () => setStep(pickLeagueIds.length > 0 ? "teams" : "review"),
      ready: selection.selectedLeagueIds.length > 0,
    },
    teams: {
      run: () => setStep("review"),
      // Whole leagues alone are enough once no other league is left here.
      ready:
        pickLeagueIds.length > 0 ? totalSelected(selection) > 0 : follows.length > 0,
    },
    review: {
      run: () => void confirmFollow(),
      ready: !followPending && follows.length > 0,
    },
  }[step];

  const line = picksLine(selection, noun);
  const reviewing = step === "review";
  const listed = chosen.reduce((sum, { teams }) => sum + Math.max(teams.length, 1), 0);
  // The country and league steps read the catalog; the teams step has its own.
  const needsCatalog = step === "countries" || step === "leagues";

  return (
    <WizardFrame {...frame}>
      <div className="mx-auto flex w-full max-w-[80rem] flex-1 flex-col lg:flex-row lg:gap-6 lg:px-6">
        <div className="min-w-0 flex-1 px-4 py-7 sm:px-6 lg:px-0">
          <h1
            ref={titleRef}
            tabIndex={-1}
            className="m-0 font-condensed text-[2.5rem] font-bold uppercase leading-[0.9] outline-none sm:text-[4rem]"
          >
            {title}
          </h1>
          <p className="m-0 mb-6 mt-2.5 max-w-prose text-pretty text-ink-2">{lead}</p>
          {needsCatalog && leaguesQuery.isPending ? (
            <Loading label="Loading the leagues" rows={8} />
          ) : needsCatalog && leaguesQuery.data === undefined ? (
            <Notice
              title={STEP_TITLES[step]}
              alert
              action={{ label: "Retry", onClick: () => void leaguesQuery.refetch() }}
            >
              {`Couldn’t load the league catalog: ${apiErrorMessage(leaguesQuery.error)}`}
            </Notice>
          ) : (
            <>
              {step === "countries" && (
                <CountryStep
                  countries={countries}
                  leagues={catalog}
                  selectedCodes={selectedCountryCodes}
                  onToggle={toggleCountry}
                />
              )}
              {step === "leagues" && (
                <LeagueStep
                  leagues={catalog}
                  countryCodes={selectedCountryCodes}
                  rememberedIds={rememberedLeagueIds(selection)}
                  selectedIds={selection.selectedLeagueIds}
                  followAllIds={followAllIds(selection)}
                  onToggle={(leagueId) =>
                    setSelection((current) => toggleLeague(current, leagueId))
                  }
                  onToggleFollowAll={(leagueId) =>
                    setSelection((current) => toggleFollowAll(current, leagueId))
                  }
                />
              )}
              {step === "teams" && (
                <TeamsStep
                  leagueIds={pickLeagueIds}
                  leagues={leagueById}
                  teamsByLeague={selection.teamsByLeague}
                  seededTeamsByLeague={initial?.teamsByLeague}
                  onToggleTeam={(leagueId, team) =>
                    setSelection((current) => toggleTeam(current, leagueId, team))
                  }
                  onClearLeague={(leagueId) =>
                    setSelection((current) => clearLeagueTeams(current, leagueId))
                  }
                />
              )}
              {reviewing && (
                <ReviewStep
                  follows={follows}
                  removed={removed}
                  leagueName={leagueName}
                  everything={everything}
                />
              )}
            </>
          )}
        </div>

        {/* The bar at the foot of the screen, and from `lg` the column. */}
        <div className="sticky bottom-0 z-10 flex-none lg:bottom-auto lg:top-[calc(4.25rem+3px)] lg:h-[calc(100dvh-4.25rem-3px)] lg:w-[21rem] lg:py-7">
          <div className="flex max-h-full flex-col bg-sheet">
            <SectionHead
              title={reviewing ? "In all" : "Your picks"}
              note={reviewing ? undefined : line || undefined}
              className={picksOpen && !reviewing ? "" : "max-lg:hidden"}
            />
            <div
              id={picksId}
              className={
                "min-h-0 overflow-y-auto border-rule max-lg:max-h-[50dvh] lg:border-x " +
                (picksOpen && !reviewing ? "" : "max-lg:hidden")
              }
            >
              {reviewing ? (
                <PanelFacts
                  rows={[
                    { label: "Following", value: line || "Nothing yet" },
                    ...(removed.length === 0
                      ? []
                      : [{ label: "Unfollowing", value: removedLine(removed) }]),
                  ]}
                />
              ) : (
                <Picks
                  chosen={chosen}
                  leagueName={leagueName}
                  everything={everything}
                  onRemoveLeague={(leagueId) =>
                    setSelection((current) => toggleLeague(current, leagueId))
                  }
                  onRemoveTeam={(leagueId, team) =>
                    setSelection((current) => toggleTeam(current, leagueId, team))
                  }
                />
              )}
            </div>
            <div className="border-t-[3px] border-ink px-4 py-3 sm:px-6 lg:border-x lg:border-b lg:border-t-2 lg:border-x-rule lg:border-b-rule lg:p-4">
              {reviewing && followError !== null && (
                <p role="alert" className="m-0 mb-3 font-medium text-alert [overflow-wrap:anywhere]">
                  Couldn’t save your picks: {followError}
                </p>
              )}
              <div className="flex items-center gap-3">
                {back !== undefined && (
                  <Button onClick={back} disabled={followPending}>
                    {step === "countries" ? "Skip" : "Back"}
                  </Button>
                )}
                <div className="min-w-0 flex-1 text-right text-sm leading-tight lg:hidden">
                  {reviewing ? (
                    <span className="text-ink-2">
                      {line}
                      {removed.length > 0 && (
                        <span className="block font-semibold text-alert">
                          Unfollows {removedLine(removed)}
                        </span>
                      )}
                    </span>
                  ) : (
                    listed > 0 && (
                      <button
                        type="button"
                        aria-expanded={picksOpen}
                        aria-controls={picksId}
                        onClick={() => setPicksOpen((open) => !open)}
                        className="bs-link cursor-pointer"
                      >
                        {picksOpen ? "Hide your picks" : `See your picks: ${listed}`}
                      </button>
                    )
                  )}
                </div>
                <Button
                  variant="solid"
                  onClick={forward.run}
                  disabled={!forward.ready}
                  className="lg:flex-1"
                >
                  {!reviewing ? "Continue" : followPending ? "Saving…" : "Confirm"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </WizardFrame>
  );
}
