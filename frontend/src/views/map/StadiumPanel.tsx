import { useState } from "react";

import { Button, SectionHead } from "../../components/bs";
import { formatDateTime, formatTime } from "../../lib/time";
import type { MapGame, MapTeam } from "../../types";
import { dayWord, isAtHome, matchup, plural } from "./model";
import { Band, CloseButton, GameRow, VenueHead, type PanelKit } from "./parts";

/**
 * The stadium behind a pin in "Stadiums": the ground's facts, what is on
 * there, and the way to the team's own page. A competition's team is
 * plotted where its next match is, and the panel says so.
 */
export default function StadiumPanel({
  team,
  games,
  kit,
  onClose,
  onOpenGame,
  onOpenTeam,
}: {
  team: MapTeam;
  /** What is on at this ground, soonest first. */
  games: readonly MapGame[];
  kit: PanelKit;
  onClose: () => void;
  onOpenGame: (gameId: string) => void;
  onOpenTeam: () => void;
}) {
  const facts: [string, string][] = [];
  if (team.capacity !== null) {
    facts.push(["Capacity", team.capacity.toLocaleString("en-US")]);
  }
  if (team.opened !== null) facts.push(["Opened", String(team.opened)]);
  if (team.surface) facts.push(["Surface", team.surface]);
  const past = games.some((game) => game.phase === "final");

  return (
    <>
      <SectionHead
        title="Selected stadium"
        note={kit.leagueName(team)}
        aside={<CloseButton onClose={onClose} />}
        asideAlign="start"
      />
      <div className="bs-sheet">
        {team.image_url && <Photo key={team.image_url} src={team.image_url} />}
        <VenueHead venue={team.venue} team={team} />
        {facts.length > 0 && (
          <dl className="m-0">
            {facts.map(([label, value]) => (
              <div
                key={label}
                className="flex items-baseline justify-between gap-3 border-t border-hair px-4 py-1.5"
              >
                <dt className="bs-label">{label}</dt>
                <dd className="m-0 text-right font-semibold">{value}</dd>
              </div>
            ))}
          </dl>
        )}
        {!isAtHome(team) && (
          <>
            <Band title="Next match" />
            <p className="m-0 px-4 py-3 font-semibold">
              vs {team.next_opponent}
              {team.next_match_time !== null && (
                <span className="block text-sm font-medium text-ink-2">
                  {formatDateTime(team.next_match_time)}
                </span>
              )}
            </p>
          </>
        )}
        {games.length > 0 && (
          <>
            <Band
              title={past ? "At this stadium" : "Next at this stadium"}
              summary={plural(games.length, "game")}
            />
            <ul className="m-0 list-none divide-y divide-hair p-0">
              {games.map((game) => (
                <li key={game.game_id}>
                  <GameRow
                    game={game}
                    kit={kit}
                    label={`Game details: ${matchup(game)}, ${dayWord(game.start_time, kit.now)}, ${formatTime(game.start_time)}`}
                    onOpen={() => onOpenGame(game.game_id)}
                  />
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="border-t border-hair px-4 py-3.5">
          <Button className="w-full" onClick={onOpenTeam}>
            Team page
          </Button>
        </div>
      </div>
    </>
  );
}

/** The stadium's photo. One that will not load leaves no gap. */
function Photo({ src }: { src: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return (
    <img
      src={src}
      alt=""
      onError={() => setFailed(true)}
      className="block h-36 w-full object-cover"
    />
  );
}
