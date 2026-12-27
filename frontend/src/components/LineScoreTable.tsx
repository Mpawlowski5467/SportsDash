import { shortSide } from "../lib/labels";
import type { Game } from "../types";
import { leadingSide, type LineScore, type SideKey } from "../views/today/model";
import { ScrollRegion } from "./bs";

/** Period by period, away over home, with the running total at the end. */
export default function LineScoreTable({
  game,
  line,
  /** The inset of the first column: the sheet's own. */
  inset = "px-4 sm:px-6",
}: {
  game: Game;
  line: LineScore;
  inset?: string;
}) {
  const leader = leadingSide(game);
  const rows: { key: SideKey; total: number | null }[] = [
    { key: "away", total: line.awayTotal },
    { key: "home", total: line.homeTotal },
  ];
  return (
    <ScrollRegion label="Line score" className="@container border-t-2 border-ink">
      {/* As wide as its columns need and no wider: nine innings, or two
          halves. A fixed width sized for baseball would push a soccer
          score off a phone. */}
      <table
        className="w-full border-collapse text-center tabular-nums"
        style={{ minWidth: `${6 + line.columns.length * 2.25 + 3.5}rem` }}
      >
        <caption className="sr-only">
          Line score, {game.away.name} at {game.home.name}
        </caption>
        <thead>
          <tr className="bs-label">
            <th scope="col" className={`${inset} py-2 text-left font-semibold`}>
              {game.sport === "baseball" ? "Inning" : "Period"}
            </th>
            {line.columns.map((column) => (
              <th
                key={column.label}
                scope="col"
                aria-current={column.current ? "true" : undefined}
                className={
                  "w-9 px-1 py-2 " +
                  (column.current
                    ? "bg-spot font-bold text-on-spot shadow-[inset_0_0_0_1px_var(--bs-spot-edge)]"
                    : "font-semibold")
                }
              >
                {column.label}
              </th>
            ))}
            <th
              scope="col"
              className="w-14 border-l border-rule py-2 pl-0 pr-3 font-bold text-ink"
            >
              {line.totalLabel}
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ key, total }) => (
            <tr key={key} className="border-t border-hair">
              <th
                scope="row"
                className={
                  `${inset} py-[0.8125rem] text-left ` +
                  (leader === null || leader === key
                    ? "font-bold text-ink"
                    : "font-medium text-ink-2")
                }
              >
                {/* The code where the table is tight, the name where there
                    is room; the name is always what is read out. */}
                <span aria-hidden="true" className="@xl:hidden">
                  {shortSide(game, game[key])}
                </span>
                <span className="sr-only @xl:not-sr-only">{game[key].name}</span>
              </th>
              {line.columns.map((column) => (
                <td
                  key={column.label}
                  className={column.current ? "bg-ground" : undefined}
                >
                  {column[key] ?? ""}
                </td>
              ))}
              <td className="border-l border-rule pr-3 font-bold">{total ?? ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </ScrollRegion>
  );
}
