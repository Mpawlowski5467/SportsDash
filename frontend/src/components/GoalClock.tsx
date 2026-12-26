import type { CSSProperties } from "react";

import { goalClock, goalsBySide, scorerLines } from "../lib/goalClock";
import type { Game, GameSummary, Goal } from "../types";
import { TeamBlock, teamFill } from "./bs";

const SIDES = ["away", "home"] as const;

/**
 * A soccer match's goals: a strip per team from kick-off to the end of added
 * time with a mark for every goal, and the scorers under it, away on the
 * left as in the rest of the box score. Added time is shaded, and extra time
 * is there when it was played. Renders nothing without goals.
 *
 * The strip is a picture of the minutes written beside the names, so it is
 * hidden from assistive technology and the names carry the team instead.
 */
export default function GoalClock({
  game,
  summary,
}: {
  game: Game;
  summary: GameSummary;
}) {
  const sides = goalsBySide(summary.goals, game);
  if (sides === null) return null;
  // Not a count of the periods: a cup can go from 90 minutes to penalties.
  const extraTime = summary.periods.some(({ label }) => label.startsWith("ET"));
  const clock = goalClock(summary.goals, extraTime);

  return (
    <div>
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">
        Goals
      </h3>
      <div aria-hidden="true">
        {SIDES.map((side) => (
          <div key={side} className="flex items-center gap-3">
            <TeamBlock
              name={game[side].name}
              abbreviation={game[side].abbreviation}
              color={game[side].color}
            />
            <div
              className={
                "relative h-[1.875rem] min-w-0 flex-1 border border-rule bg-tint" +
                (side === "home" ? " border-t-0" : "")
              }
            >
              {clock.added.map(({ left, width }) => (
                <span
                  key={left}
                  className="absolute inset-y-0 bg-hair"
                  style={{ left: `${left}%`, width: `${width}%` }}
                />
              ))}
              {sides[side].map((goal, index) => {
                const left = clock.place(goal.minute);
                return (
                  left !== null && (
                    <span
                      key={index}
                      className="bs-goal"
                      style={goalStyle(game[side].color, left)}
                    />
                  )
                );
              })}
            </div>
          </div>
        ))}
        {/* Starts where the strips do: a 34px block and a 12px gap in. */}
        <div className="relative mb-2.5 ml-[2.875rem] mt-[3px] h-5 font-condensed text-sm font-semibold leading-5 text-muted tabular-nums">
          {clock.marks.map(({ label, left }) => (
            <span
              key={label}
              // On the narrowest phones 105' would run into 120'.
              className={"absolute" + (label === "105'" ? " max-[22rem]:hidden" : "")}
              // The last one ends with the strip where a phone is too narrow.
              style={{ left: `min(${left}%, calc(100% - 1.375rem))` }}
            >
              {label}
            </span>
          ))}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-x-5">
        {SIDES.map((side) => (
          <div key={side} className="min-w-0">
            {sides[side].length > 0 && (
              <>
                <h4 className="sr-only">{game[side].name}</h4>
                <Scorers goals={sides[side]} />
              </>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function Scorers({ goals }: { goals: Goal[] }) {
  return (
    <ul className="m-0 list-none space-y-1 p-0 text-sm leading-5">
      {scorerLines(goals).map((line, index) => (
        <li key={index} className="wrap-anywhere">
          <span className="font-semibold text-ink">{line.player}</span>{" "}
          {line.goals.map(({ minute, note }, nth) => (
            <span key={nth} className="text-ink-2 tabular-nums">
              {/* A minute stays in one piece; the line breaks between them. */}
              <span className="whitespace-nowrap">
                {minute}
                {note !== null && <span className="ml-1">({note})</span>}
                {nth < line.goals.length - 1 && ","}
              </span>{" "}
            </span>
          ))}
        </li>
      ))}
    </ul>
  );
}

/** The team's colour as on its block, which High contrast darkens or lifts. */
function goalStyle(color: string | null | undefined, left: number): CSSProperties {
  return {
    // Whole at either end of the strip.
    left: `clamp(4px, ${left}%, calc(100% - 4px))`,
    "--bs-team-fill": teamFill(color)?.fill,
    "--bs-team-fill-aaa": teamFill(color, 7)?.fill,
  } as CSSProperties;
}
