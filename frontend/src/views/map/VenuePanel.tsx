import { useEffect, useMemo, useRef, useState, type RefObject } from "react";

import { SectionHead, SpotChip } from "../../components/bs";
import { useGameOdds } from "../../hooks";
import { formatTime } from "../../lib/time";
import type { MapGame, MapTeam } from "../../types";
import {
  dayWord,
  favoriteWords,
  leadGame,
  matchup,
  plural,
  spanWords,
} from "./model";
import { Band, CloseButton, GameRow, SideLines, VenueHead, type PanelKit } from "./parts";
import type { MapVenueGroup } from "./travel";

/**
 * The venue behind a pin in "Upcoming games": where it is, who it is home
 * to, and every game there. One game stands open with its sides and score;
 * the others open in its place.
 */
export default function VenuePanel({
  venue,
  home,
  kit,
  onClose,
  onOpenGame,
}: {
  venue: MapVenueGroup;
  /** The plotted team the venue is home to, when there is one. */
  home: MapTeam | null;
  kit: PanelKit;
  onClose: () => void;
  onOpenGame: (gameId: string) => void;
}) {
  const { games } = venue;
  const lead = leadGame(games)?.game_id;
  // The game the reader opened; the venue's lead game until they do, and
  // again once the one they opened has left the payload.
  const [chosen, setChosen] = useState<string | null>(null);
  const open = games.some((game) => game.game_id === chosen) ? chosen : lead;
  const opened = useRef<HTMLButtonElement | null>(null);
  // The row that was pressed is gone: the focus moves to what it opened.
  useEffect(() => {
    if (chosen !== null) opened.current?.focus();
  }, [chosen]);

  // Only a game still to be decided has a line worth reading.
  const oddsIds = useMemo(
    () =>
      games
        .filter((game) => game.phase === "scheduled" || game.phase === "in_progress")
        .map((game) => game.game_id),
    [games],
  );
  const { data: odds } = useGameOdds(oddsIds);

  const live = games.some((game) => game.phase === "in_progress");
  return (
    <>
      <SectionHead
        title="Selected venue"
        note={(live ? "Live · " : "") + plural(games.length, "game")}
        aside={<CloseButton onClose={onClose} />}
        asideAlign="start"
      />
      <div className="bs-sheet">
        <VenueHead venue={venue.venue} team={home} />
        <Band title="At this venue" summary={spanWords(games, kit.now)} />
        <ul className="m-0 list-none divide-y divide-hair p-0">
          {games.map((game) => (
            <li key={game.game_id}>
              {game.game_id === open ? (
                <OpenGame
                  game={game}
                  kit={kit}
                  favorite={favoriteWords(game, odds?.[game.game_id])}
                  buttonRef={opened}
                  onOpen={() => onOpenGame(game.game_id)}
                />
              ) : (
                <GameRow
                  game={game}
                  kit={kit}
                  expands
                  label={`${matchup(game)}, ${dayWord(game.start_time, kit.now)}, ${formatTime(game.start_time)}`}
                  onOpen={() => setChosen(game.game_id)}
                />
              )}
            </li>
          ))}
        </ul>
      </div>
    </>
  );
}

function OpenGame({
  game,
  kit,
  favorite,
  buttonRef,
  onOpen,
}: {
  game: MapGame;
  kit: PanelKit;
  favorite: string | null;
  buttonRef: RefObject<HTMLButtonElement | null>;
  onOpen: () => void;
}) {
  const live = game.phase === "in_progress";
  const state = live
    ? game.period_label
    : game.phase === "final"
      ? "Final"
      : formatTime(game.start_time);
  const action = game.phase === "scheduled" ? "Game details" : "Box score";
  return (
    <div className="px-4 pb-3.5 pt-3">
      <p className="m-0 flex items-center justify-between gap-3 font-condensed text-lg font-bold uppercase leading-none tracking-[0.04em]">
        <span className="inline-flex items-center gap-2">
          {live && <SpotChip>Live</SpotChip>}
          {dayWord(game.start_time, kit.now)}
        </span>
        <span className="text-[1.375rem] tracking-normal">{state}</span>
      </p>
      <SideLines game={game} kit={kit} />
      <p className="m-0 mt-1.5 text-sm text-ink-2">
        {[kit.leagueName(game), favorite].filter(Boolean).join(" · ")}
      </p>
      <button
        ref={buttonRef}
        type="button"
        aria-label={`${action}: ${matchup(game)}`}
        onClick={onOpen}
        className="bs-btn bs-btn--solid mt-2.5 w-full"
      >
        {action}
      </button>
    </div>
  );
}
