import type { ReactNode } from "react";

import Portal from "../Portal";
import { useModalChrome } from "../modalChrome";
import Button, { Icon } from "./Button";
import SectionHead from "./SectionHead";

/**
 * A sheet down the right edge, over the page dimmed behind it: the box
 * score, a tournament's leaderboard, a team's page. On a phone it is the
 * whole screen.
 *
 * It is a modal dialog, mounted while it is open and unmounted to close it.
 * Escape (when it is the topmost overlay), Close and a click on the dimmed
 * page all call `onClose`; Tab stays inside; the page behind does not
 * scroll; focus goes back to what opened it.
 *
 * The sheet itself is what scrolls, under a head that stays put, and it is
 * also what takes focus on opening. So the arrow keys scroll it at once,
 * with no extra Tab stop, in browsers that never focus a scrolling box by
 * themselves.
 */
export default function SidePanel({
  label,
  title,
  note,
  onClose,
  children,
}: {
  /** The dialog's name: "Box score, Detroit Lions at Minnesota Vikings". */
  label: string;
  /** The word on the tab: "Box score". */
  title: string;
  /** Beside the tab: the league. */
  note?: ReactNode;
  onClose: () => void;
  children: ReactNode;
}) {
  const dialogRef = useModalChrome(onClose);
  return (
    <Portal>
      <div className="fixed inset-0 z-50 overflow-hidden">
        <div
          aria-hidden="true"
          onClick={onClose}
          className="sd-scrim-in absolute inset-0 bg-black/60"
        />
        <div
          ref={dialogRef}
          tabIndex={-1}
          role="dialog"
          aria-modal="true"
          aria-label={label}
          className="sd-panel-in absolute inset-y-0 right-0 w-[35rem] max-w-full scroll-pt-16 overflow-y-auto overscroll-contain bg-sheet text-ink outline-none sm:border-l-[3px] sm:border-ink"
        >
          <SectionHead
            title={title}
            note={note}
            asideAlign="start"
            aside={
              <Button
                icon
                aria-label="Close"
                onClick={onClose}
                className="border-t-0"
              >
                <Icon size={20}>
                  <path d="M6 6l12 12M18 6L6 18" />
                </Icon>
              </Button>
            }
            className="sticky top-0 z-10 flex-nowrap border-b border-b-rule bg-sheet"
          />
          {children}
        </div>
      </div>
    </Portal>
  );
}

/** A tinted band heading the part of the panel under it. */
export function PanelBand({
  title,
  summary,
}: {
  title: ReactNode;
  summary?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t-2 border-ink bg-tint px-5 py-2">
      <h3 className="m-0 flex min-w-0 items-center gap-2.5 font-condensed text-base font-bold uppercase leading-5 tracking-[0.08em]">
        {title}
      </h3>
      {summary !== undefined && summary !== "" && (
        <span className="text-sm leading-5 text-ink-2">{summary}</span>
      )}
    </div>
  );
}

/** A key and a value to a row: where a game is, where to watch it. */
export function PanelFacts({
  rows,
}: {
  rows: readonly { label: string; value: ReactNode }[];
}) {
  return (
    <table className="w-full border-collapse text-sm">
      <tbody>
        {rows.map(({ label, value }) => (
          <tr key={label} className="border-t border-hair first:border-t-0">
            <th
              scope="row"
              className="bs-label w-[8rem] py-2 pl-5 pr-3 text-left align-top"
            >
              {label}
            </th>
            <td className="py-2 pr-5 font-medium [overflow-wrap:anywhere]">
              {value}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** A line where the content would be: nothing yet, nothing at all, a failure. */
export function PanelNote({
  children,
  onRetry,
}: {
  children: ReactNode;
  /** Makes the line an alert with a Retry under it. */
  onRetry?: () => void;
}) {
  return (
    <div
      role={onRetry === undefined ? undefined : "alert"}
      className="border-t-2 border-ink px-5 py-6"
    >
      <p
        className={
          "m-0 " + (onRetry === undefined ? "text-ink-2" : "font-medium text-alert")
        }
      >
        {children}
      </p>
      {onRetry !== undefined && (
        <Button variant="solid" className="mt-4" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}
