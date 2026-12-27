import { useRef } from "react";

import type { CatalogTeam } from "../../types";
import { Icon, PanelBand, TeamBlock } from "../bs";
import type { LeagueFollow } from "./selection";

/** The cross at the end of a row that takes it off the list. */
function Remove({ name, onRemove }: { name: string; onRemove: () => void }) {
  return (
    <button
      type="button"
      aria-label={`Remove ${name}`}
      title={`Remove ${name}`}
      onClick={onRemove}
      className="bs-focus-inset inline-flex h-11 w-11 flex-none cursor-pointer items-center justify-center text-ink-2 hover:bg-hover hover:text-ink"
    >
      <Icon size={18}>
        <path d="M6 6l12 12M18 6L6 18" />
      </Icon>
    </button>
  );
}

/**
 * The running list of what is picked, beside the steps: each league with its
 * teams, or with every game when it is followed whole. Anything can be taken
 * off here without going back to where it was picked.
 */
export default function Picks({
  chosen,
  leagueName,
  everything,
  onRemoveLeague,
  onRemoveTeam,
}: {
  chosen: readonly LeagueFollow[];
  leagueName: (leagueId: string) => string;
  /** What a league followed whole brings: "Every race". */
  everything: (leagueId: string) => string;
  onRemoveLeague: (leagueId: string) => void;
  onRemoveTeam: (leagueId: string, team: CatalogTeam) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);
  // The button goes with its row, and focus would go with the button: it
  // stays on the list instead.
  const removing = (remove: () => void) => () => {
    remove();
    listRef.current?.focus({ preventScroll: true });
  };
  return (
    <div
      ref={listRef}
      tabIndex={-1}
      role="group"
      aria-label="Your picks"
      className="outline-none [&>:first-child>:first-child]:border-t-0"
    >
      {chosen.length === 0 && (
        <p className="m-0 px-5 py-5 text-ink-2">
          Nothing picked yet. What you choose is listed here.
        </p>
      )}
      {chosen.map(({ leagueId, followAll, teams }) => {
        const name = leagueName(leagueId);
        return (
          <section key={leagueId} aria-label={name}>
            <PanelBand
              title={name}
              summary={followAll ? "Whole league" : undefined}
            />
            {followAll || teams.length === 0 ? (
              <div className="flex items-center justify-between gap-3 py-0.5 pl-5 pr-2 text-ink-2">
                {followAll ? everything(leagueId) : "Nothing picked in it yet"}
                <Remove name={name} onRemove={removing(() => onRemoveLeague(leagueId))} />
              </div>
            ) : (
              <ul className="m-0 list-none p-0">
                {teams.map((team) => (
                  <li
                    key={team.provider_key}
                    className="flex items-center gap-2.5 border-t border-hair py-0.5 pl-5 pr-2 first:border-t-0"
                  >
                    <TeamBlock
                      name={team.name}
                      abbreviation={team.abbreviation}
                      color={team.color}
                    />
                    <span className="min-w-0 flex-1 font-semibold leading-tight [overflow-wrap:anywhere]">
                      {team.name}
                    </span>
                    <Remove
                      name={team.name}
                      onRemove={removing(() => onRemoveTeam(leagueId, team))}
                    />
                  </li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}
