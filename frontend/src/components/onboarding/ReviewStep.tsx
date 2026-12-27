import type { CatalogTeam } from "../../types";
import { SectionHead, TeamBlock } from "../bs";
import { CELL_GRID } from "./cells";
import type { LeagueFollow, RemovedFollow } from "./selection";

export interface Props {
  // What the save will follow: each league in whole or by its picks, with
  // the leagues that ended up with neither already left out.
  follows: LeagueFollow[];
  // What the save will unfollow, compared with the set the wizard opened on.
  // Always empty for a first run, which opened on nothing.
  removed: RemovedFollow[];
  leagueName: (leagueId: string) => string;
  /** What a league followed whole brings: "Every race". */
  everything: (leagueId: string) => string;
}

/** Teams side by side, to read rather than to press. */
function TeamCells({ teams }: { teams: readonly CatalogTeam[] }) {
  return (
    <ul className={"m-0 list-none p-0 " + CELL_GRID + " sm:grid-cols-3"}>
      {teams.map((team) => (
        <li
          key={team.provider_key}
          className="flex min-h-[3.25rem] min-w-0 items-center gap-2.5 px-3 py-2 sm:px-4"
        >
          <TeamBlock
            name={team.name}
            abbreviation={team.abbreviation}
            color={team.color}
          />
          <span className="min-w-0 font-semibold leading-tight [overflow-wrap:anywhere]">
            {team.name}
          </span>
        </li>
      ))}
    </ul>
  );
}

/**
 * What the save will unfollow. It deletes what is stored for each, and
 * nothing else on the page shows an absence: a league toggled off by a stray
 * click simply is not listed. So what is going is spelled out, and first,
 * where it is on screen with Confirm at any size.
 */
function Removed({
  removed,
  leagueName,
  everything,
}: Pick<Props, "removed" | "leagueName" | "everything">) {
  return (
    <section aria-label="Will be unfollowed">
      <SectionHead title="Will be unfollowed" />
      <div className="bs-sheet overflow-hidden">
        <p className="m-0 px-4 py-4 font-semibold text-alert">
          Their stored games, rosters and alert settings are deleted.
        </p>
        {removed.map((entry) => (
          <div key={entry.leagueId} className="border-t border-rule">
            <h3 className="bs-label m-0 bg-tint px-4 py-2">
              {leagueName(entry.leagueId)}
              {entry.leagueRemoved && ": the whole league"}
            </h3>
            {entry.followAllRemoved && (
              <p className="m-0 border-t border-hair px-4 py-3 font-semibold">{everything(entry.leagueId)}</p>
            )}
            {entry.teams.length > 0 && (
              <div className="border-t border-hair">
                <TeamCells teams={entry.teams} />
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

/** The last look: what goes, then what is followed, league by league. */
export default function ReviewStep({ follows, removed, leagueName, everything }: Props) {
  return (
    <div className="flex flex-col gap-7">
      {removed.length > 0 && (
        <Removed removed={removed} leagueName={leagueName} everything={everything} />
      )}
      {follows.length === 0 && (
        <p className="m-0 text-ink-2">
          Nothing selected yet. Go back and pick a team, or follow a whole league.
        </p>
      )}
      {follows.map(({ leagueId, followAll, teams }) => (
        <section key={leagueId} aria-label={leagueName(leagueId)}>
          <SectionHead
            title={leagueName(leagueId)}
            note={followAll ? "Whole league" : undefined}
          />
          <div className="bs-sheet overflow-hidden">
            {followAll ? (
              <p className="m-0 px-4 py-4 font-semibold">{everything(leagueId)}</p>
            ) : (
              <TeamCells teams={teams} />
            )}
          </div>
        </section>
      ))}
    </div>
  );
}
