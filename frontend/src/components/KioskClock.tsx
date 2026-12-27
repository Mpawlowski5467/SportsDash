import { useEffect, useState } from "react";

import { useToday } from "../hooks";
import { SpotChip } from "./bs";
import { MastheadWordmark, SportsDashBall } from "./logo";

/** Local wall-clock, ticking every second for the big idle display. */
function useTick(): Date {
  const [now, setNow] = useState<Date>(() => new Date());
  useEffect(() => {
    const interval = window.setInterval(() => setNow(new Date()), 1_000);
    return () => window.clearInterval(interval);
  }, []);
  return now;
}

/** The time as the clock sets it: the figures, and "AM" or "PM" apart. */
function clockParts(now: Date): { time: string; period: string | null } {
  const parts = new Intl.DateTimeFormat([], {
    hour: "numeric",
    minute: "2-digit",
  }).formatToParts(now);
  const period = parts.find((part) => part.type === "dayPeriod")?.value ?? null;
  const time = parts
    .filter((part) => part.type !== "dayPeriod")
    .map((part) => part.value)
    .join("")
    .trim();
  return { time, period };
}

/**
 * Full-screen idle clock overlay for kiosk mode.
 *
 * Shown by Layout after ~90s of no interaction (kiosk only). A large local
 * time and date, and how many of today's games are on and to come, from
 * `useToday`. It is a passive screensaver: any interaction flips the
 * parent's idle state back to active and unmounts this overlay, so there
 * is no dismiss button here — the whole surface just absorbs nothing and
 * lets the document-level activity listeners do the work.
 */
export default function KioskClock() {
  const now = useTick();
  const games = useToday().data?.games ?? [];
  const live = games.filter((game) => game.phase === "in_progress").length;
  const upcoming = games.filter((game) => game.phase === "scheduled").length;
  const { time, period } = clockParts(now);
  const date = now.toLocaleDateString(undefined, {
    weekday: "long",
    month: "long",
    day: "numeric",
  });

  return (
    <div
      className="fixed inset-0 z-[100] flex select-none flex-col bg-ground text-ink"
      aria-hidden="true"
    >
      <div className="flex flex-none items-center gap-3 border-b-[3px] border-ink bg-sheet px-4 py-4 sm:px-8">
        <SportsDashBall
          className="h-7 w-7 sm:h-[2.125rem] sm:w-[2.125rem]"
        />
        <MastheadWordmark className="text-[1.375rem] sm:text-3xl" />
      </div>
      <div className="flex min-h-0 flex-1 flex-col justify-center px-4 sm:px-8">
        {/* As large as the narrower of the two ways it can run out of room. */}
        <p className="m-0 whitespace-nowrap font-condensed text-[min(34vw,58vh)] font-bold leading-[0.82] tabular-nums tracking-[-0.01em]">
          {time}
          {period !== null && (
            <span className="ml-[0.08em] text-[0.3em] tracking-normal text-ink-2">
              {period}
            </span>
          )}
        </p>
        <div className="mt-[4vh] flex flex-wrap items-center justify-between gap-x-10 gap-y-3 border-t-[3px] border-ink pt-[2.5vh] font-condensed text-[clamp(1.5rem,3.4vw,3.25rem)] font-bold uppercase leading-none">
          <span>{date}</span>
          <span className="flex items-center gap-x-[0.7em] font-semibold text-ink-2">
            {live > 0 && (
              <span className="flex items-center gap-[0.35em] text-ink">
                <SpotChip className="text-[0.6em]">Live</SpotChip>
                {live} on now
              </span>
            )}
            <span>{upcoming === 0 ? "No more games today" : `${upcoming} to come today`}</span>
          </span>
        </div>
      </div>
    </div>
  );
}
