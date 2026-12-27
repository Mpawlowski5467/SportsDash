import { useTeams } from "../hooks";
import { formatShortDate, localDateKey, longDay } from "../lib/time";
import type { LeaderRow, SportEvent } from "../types";
import { FollowMark, PanelFacts, PanelNote, SidePanel, SpotChip } from "./bs";

/** "Sunday, June 14", or "Jun 12 to Jun 15" across a tournament. */
function spanLabel(event: SportEvent): string {
  const { start_time: start, end_time: end } = event;
  if (end === null || localDateKey(start) === localDateKey(end)) {
    return longDay(start);
  }
  return `${formatShortDate(start)} to ${formatShortDate(end)}`;
}

/** Where the event stands, in the words of its own sport when it is on. */
function standing(event: SportEvent): string {
  switch (event.phase) {
    case "in_progress":
      return event.round_label || "Under way";
    case "final":
      return "Final";
    case "scheduled":
      return "Upcoming";
    case "postponed":
      return "Postponed";
    default:
      return "Canceled";
  }
}

/**
 * The whole board. A non-null `player_id` IS a followed athlete (the backend
 * contract: the scheduler rewrites the row's id, else nulls it), and that
 * row is set in ink, as your team's row is in a table.
 */
function Board({ rows }: { rows: readonly LeaderRow[] }) {
  // Golf's detail is a hole ("F", "16"); racing's is a line of text
  // ("Winner · Corvane Works · #7 · Grid 2"), which goes under the name.
  const stacked = rows.some((row) => (row.detail ?? "").length > 8);
  return (
    <table className="w-full border-collapse border-t-2 border-ink tabular-nums">
      <thead>
        <tr className="bs-label text-left">
          <th scope="col" className="w-16 py-2 pl-5 pr-2 font-semibold">
            Pos
          </th>
          <th scope="col" className="p-2 font-semibold">
            Name
          </th>
          <th
            scope="col"
            className={"w-20 py-2 pl-2 text-right font-semibold " + (stacked ? "pr-5" : "pr-2")}
          >
            Score
          </th>
          {!stacked && (
            <th scope="col" className="w-20 py-2 pl-2 pr-5 text-right font-semibold">
              Detail
            </th>
          )}
        </tr>
      </thead>
      <tbody>
        {rows.map((row, index) => {
          const followed = row.player_id !== null;
          return (
            <tr
              key={`${row.player_id ?? row.name}-${index}`}
              className={
                "border-t border-hair" + (followed ? " bs-inverse font-bold" : "")
              }
            >
              <td
                className={
                  "py-2 pl-5 pr-2 font-condensed text-lg font-bold leading-6 " +
                  (followed ? "text-ink" : "text-muted")
                }
              >
                {row.position_label || row.position}
              </td>
              <th
                scope="row"
                className={
                  "p-2 text-left [overflow-wrap:anywhere] " +
                  (followed ? "font-bold" : "font-medium")
                }
              >
                {row.name}
                {followed && <FollowMark label="Followed" className="ml-2.5" />}
                {stacked && row.detail !== null && row.detail !== "" && (
                  <span className="block text-sm font-normal text-ink-2">
                    {row.detail}
                  </span>
                )}
              </th>
              {/* The sign carries the meaning; under par is not coloured. */}
              <td
                className={
                  "whitespace-nowrap py-2 pl-2 text-right font-condensed text-[1.375rem] font-bold leading-6 " +
                  (stacked ? "pr-5" : "pr-2")
                }
              >
                {row.score.trim() || "—"}
              </td>
              {!stacked && (
                <td className="py-2 pl-2 pr-5 text-right text-sm text-ink-2">
                  {row.detail ?? ""}
                </td>
              )}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/**
 * A tournament's or a race's leaderboard, in the side panel the box score
 * uses. The caller owns the open state and mounts this with the event it has
 * already loaded, so nothing more is fetched.
 */
export default function EventLeaderboardModal({
  event,
  onClose,
}: {
  event: SportEvent;
  onClose: () => void;
}) {
  const league = useTeams().data?.leagues.find(
    (entry) => entry.id === event.league_id,
  )?.name;
  return (
    <SidePanel
      label={`${event.name} leaderboard`}
      title="Leaderboard"
      note={league}
      onClose={onClose}
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 bg-tint px-5 py-2">
        <span className="inline-flex items-center gap-2.5 font-condensed text-[1.375rem] font-bold uppercase leading-none">
          {event.phase === "in_progress" && <SpotChip>Live</SpotChip>}
          {standing(event)}
        </span>
        <span className="text-sm text-ink-2">{spanLabel(event)}</span>
      </div>
      <p className="m-0 px-5 py-4 font-condensed text-[1.875rem] font-bold uppercase leading-none [overflow-wrap:anywhere] sm:text-[2.25rem]">
        {event.name}
      </p>
      {event.venue !== null && event.venue !== "" && (
        <div className="border-t border-hair">
          <PanelFacts rows={[{ label: "Venue", value: event.venue }]} />
        </div>
      )}
      {event.leaderboard.length === 0 ? (
        <PanelNote>The leaderboard is not available yet.</PanelNote>
      ) : (
        <Board rows={event.leaderboard} />
      )}
    </SidePanel>
  );
}
