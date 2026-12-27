import SportsDashBall from "../logo/SportsDashBall";

/**
 * The end of setup, while the backend fetches what was just followed.
 *
 * It says what is happening and moves; it does not say how far along it is,
 * because nothing reports that. With motion reduced the mark stands still
 * and the sliding bar, which would then read as a part-filled one, is gone.
 */
export default function SetupLoader() {
  return (
    <div
      role="status"
      className="mx-auto flex w-full max-w-[52rem] flex-1 flex-col justify-center gap-6 px-4 py-12 sm:flex-row sm:items-center sm:gap-10 sm:px-6"
    >
      <span className="sd-breathe inline-flex flex-none">
        <SportsDashBall className="h-20 w-20 sm:h-36 sm:w-36" />
      </span>
      <div className="min-w-0 flex-1">
        <h1 className="m-0 font-condensed text-[2.5rem] font-bold uppercase leading-[0.9] sm:text-[3.5rem]">
          Setting up your dashboard
        </h1>
        <p className="m-0 mt-3 max-w-prose text-pretty text-ink-2">
          Fetching games, tables and squads for everything you follow. The
          dashboard opens as soon as the first games are in, or in twenty
          seconds at most.
        </p>
        <div className="mt-6 h-3.5 overflow-hidden border-2 border-ink bg-sheet motion-reduce:hidden">
          <div className="sd-slide h-full w-1/4 bg-block" />
        </div>
      </div>
    </div>
  );
}
