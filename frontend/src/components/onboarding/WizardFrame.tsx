import type { ReactNode, RefObject } from "react";

import { Button, Icon } from "../bs";
import { MastheadWordmark, SportsDashBall } from "../logo";

/** The tick on a step that is done and on a cell that is picked. */
export function Check() {
  return (
    <Icon size={18}>
      <path d="M4 12.500l5 5L20 6.500" />
    </Icon>
  );
}

export interface Props {
  // From the caller's own useModalChrome. The frame is only the markup: each
  // screen that fills it owns its chrome, so that ESC always answers to
  // whatever is on screen.
  dialogRef: RefObject<HTMLDivElement | null>;
  // The steps of this run by name, and which one is on; `at` equal to the
  // count means every step is done. Absent while there is no wizard yet.
  steps?: { names: string[]; at: number };
  // Renders the close button. Absent for a first run, which has no way out.
  onClose?: () => void;
  closeDisabled?: boolean;
  children: ReactNode;
}

/**
 * The numbered strip in the header: which steps there are, which are done
 * and which one this is. On a phone only the current one has its name.
 */
function StepStrip({ names, at }: { names: string[]; at: number }) {
  return (
    <ol
      aria-label="Steps"
      className="m-0 ml-auto flex list-none p-0 max-sm:order-3 max-sm:ml-0 max-sm:w-full"
    >
      {names.map((name, index) => {
        const current = index === at;
        const done = index < at;
        return (
          <li
            key={name}
            aria-current={current ? "step" : undefined}
            className={
              "flex min-h-9 items-center justify-center gap-2 border-2 px-3 font-condensed text-base font-bold uppercase leading-none tracking-[0.06em] sm:min-h-11 sm:px-4 " +
              (index > 0 ? "-ml-0.5 " : "") +
              (current
                ? "bs-inverse z-[1] flex-1 border-block bg-block text-on-block sm:flex-none"
                : "border-ink max-sm:flex-1 " + (done ? "text-ink" : "text-muted"))
            }
          >
            <span className="tabular-nums">{index + 1}</span>
            <span className={current ? "" : "max-sm:sr-only"}>{name}</span>
            {done && (
              <>
                <span className="max-sm:hidden">
                  <Check />
                </span>
                <span className="sr-only">, done</span>
              </>
            )}
          </li>
        );
      })}
    </ol>
  );
}

/**
 * The setup overlay's full-screen shell: masthead, steps, close button, body.
 *
 * Shared by the wizard and by the panel that stands in for it while the
 * manage-mode selection loads, so the editor opens as one screen whose body
 * fills in rather than as two that swap.
 *
 * The dialog is what scrolls, under a header that stays put, and it is also
 * what takes focus on opening, so the arrow keys work at once.
 */
export default function WizardFrame({
  dialogRef,
  steps,
  onClose,
  closeDisabled = false,
  children,
}: Props) {
  return (
    <div
      ref={dialogRef}
      tabIndex={-1}
      role="dialog"
      aria-modal="true"
      aria-label="SportsDash setup"
      className="fixed inset-0 z-50 flex scroll-pb-24 scroll-pt-28 flex-col overflow-y-auto bg-ground text-ink outline-none lg:scroll-pb-4 lg:scroll-pt-24"
    >
      <header className="sticky top-0 z-20 flex-none border-b-[3px] border-ink bg-sheet">
        <div className="mx-auto flex min-h-[4.25rem] max-w-[80rem] flex-wrap items-center gap-x-6 gap-y-2 px-4 max-sm:py-2.5 sm:px-6">
          <span className="flex items-center gap-3">
            <SportsDashBall
              className="h-7 w-7 sm:h-[2.125rem] sm:w-[2.125rem]"
            />
            <MastheadWordmark className="text-[1.375rem] sm:text-3xl" />
          </span>
          {steps !== undefined && <StepStrip {...steps} />}
          {onClose !== undefined && (
            <Button
              icon
              aria-label="Close setup"
              title="Close setup"
              onClick={onClose}
              disabled={closeDisabled}
              className={steps === undefined ? "ml-auto" : "max-sm:ml-auto"}
            >
              <Icon size={20}>
                <path d="M6 6l12 12M18 6L6 18" />
              </Icon>
            </Button>
          )}
        </div>
      </header>
      {children}
    </div>
  );
}
