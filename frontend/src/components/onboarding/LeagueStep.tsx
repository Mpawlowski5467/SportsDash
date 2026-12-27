import type { CatalogLeague } from "../../types";
import { SectionHead, SpotChip } from "../bs";
import { cellClass } from "./cells";
import { everyGame, leagueGroups, plural } from "./model";
import { offeredLeagues } from "./selection";
import { Check } from "./WizardFrame";

/** Columns of the league grid from `sm` up; below it every group is full width. */
const COLUMNS = 3;
const SPAN = ["", "sm:col-span-1", "sm:col-span-2", "sm:col-span-3"];
const INNER = ["", "sm:grid-cols-1", "sm:grid-cols-2", "sm:grid-cols-3"];

export interface Props {
  leagues: CatalogLeague[];
  // Country codes chosen on the country step. A league that belongs to one
  // of these is offered; a league that belongs to NO country is always
  // offered (confederation competitions and every sport not organised by
  // country). Empty means no narrowing at all: skipping shows everything.
  countryCodes: string[];
  // Every league selected at some point this run, deselected ones included.
  // Their cells outlive the country filter (see `offeredLeagues`), so a
  // deselected one is still there, unlit, to be clicked back on.
  rememberedIds: string[];
  selectedIds: string[];
  // The leagues followed in whole — always a subset of `selectedIds`. A
  // deselected league may remember that it was one, but must not show it:
  // its cell has to read as plainly off.
  followAllIds: string[];
  onToggle: (leagueId: string) => void;
  onToggleFollowAll: (leagueId: string) => void;
}

/**
 * One league. The WHOLE cell toggles it, not just the name: the button
 * stretches over the cell with an inset ::after rather than wrapping it,
 * because a button cannot contain the "Follow all" button — nested buttons
 * are invalid HTML and browsers do not deliver the inner click. So "Follow
 * all" is a second button, lifted above that overlay.
 */
function LeagueCell({
  league,
  selected,
  followAll,
  onToggle,
  onToggleFollowAll,
}: {
  league: CatalogLeague;
  selected: boolean;
  followAll: boolean;
  onToggle: () => void;
  onToggleFollowAll: () => void;
}) {
  return (
    <div
      className={
        cellClass(selected) +
        " relative flex min-w-0 flex-col justify-between gap-1 px-3 pt-3 sm:px-4 " +
        (league.supports_follow_all ? "pb-1" : "pb-3")
      }
    >
      <button
        type="button"
        onClick={onToggle}
        aria-pressed={selected}
        // Followed whole, there are no teams to pick: "Follow all" is the
        // way back out.
        disabled={followAll}
        title={
          followAll
            ? `Following all of ${league.name}: turn off “Follow all” to pick teams`
            : undefined
        }
        className={
          "bs-focus-inset flex min-h-7 min-w-0 items-start justify-between gap-2 text-left font-semibold leading-tight after:absolute after:inset-0 after:content-[''] " +
          (followAll ? "cursor-default" : "cursor-pointer")
        }
      >
        <span className="min-w-0 [overflow-wrap:anywhere]">{league.name}</span>
        {selected && <Check />}
      </button>
      {league.supports_follow_all && (
        <button
          type="button"
          onClick={onToggleFollowAll}
          aria-pressed={followAll}
          aria-label={`Follow all of ${league.name}`}
          title={
            followAll
              ? `Following all of ${league.name}`
              : `Follow all of ${league.name} (${everyGame(league.sport).toLowerCase()}, no ${plural(league.entity_noun)} to pick)`
          }
          // Above the cell-wide overlay, or this would toggle the league
          // instead of the whole-league follow it is here to offer.
          className={
            "relative z-10 -ml-1 inline-flex min-h-9 cursor-pointer items-center self-start px-1 text-sm text-ink-2 hover:text-ink" +
            (followAll ? "" : " underline underline-offset-4")
          }
        >
          {followAll ? <SpotChip>Whole league</SpotChip> : "Follow all"}
        </button>
      )}
    </div>
  );
}

/** League multi-select: cells in one grid, grouped by sport. */
export default function LeagueStep({
  leagues,
  countryCodes,
  rememberedIds,
  selectedIds,
  followAllIds,
  onToggle,
  onToggleFollowAll,
}: Props) {
  // Narrow to the chosen countries, keeping everything that has no country
  // of its own. A league selected at any point this run always survives the
  // filter — going back and unpicking a country must not silently drop a
  // league the user chose while it was picked, which would be a change they
  // never made and would not see until the review step. And it survives
  // being deselected too: the cell stays, unlit, so a second click undoes
  // a stray one.
  const offered = offeredLeagues(leagues, countryCodes, rememberedIds);
  return (
    <div className="grid grid-cols-1 gap-x-5 gap-y-6 sm:grid-cols-3">
      {leagueGroups(offered, COLUMNS).map(({ title, leagues: group, span }) => (
        <section key={title} aria-label={title} className={`min-w-0 ${SPAN[span]}`}>
          <SectionHead title={title} />
          <div className="bs-sheet overflow-hidden">
            <div
              className={
                "-mb-px -mr-px grid [&>*]:border-b [&>*]:border-r [&>*]:border-hair " +
                (group.length > 1 ? "grid-cols-1 min-[22rem]:grid-cols-2 " : "grid-cols-1 ") +
                INNER[span]
              }
            >
              {group.map((league) => (
                <LeagueCell
                  key={league.id}
                  league={league}
                  selected={selectedIds.includes(league.id)}
                  followAll={followAllIds.includes(league.id)}
                  onToggle={() => onToggle(league.id)}
                  onToggleFollowAll={() => onToggleFollowAll(league.id)}
                />
              ))}
            </div>
          </div>
        </section>
      ))}
    </div>
  );
}
