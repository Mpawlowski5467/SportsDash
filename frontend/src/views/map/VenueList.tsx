import { useState } from "react";

import { SectionHead, TeamBlock } from "../../components/bs";
import { formatTime } from "../../lib/time";
import type { MapTeam } from "../../types";
import { teamMarkerLabel, venueMarkerLabel } from "./labels";
import {
  dayWord,
  leadGame,
  sortStadiums,
  sortVenues,
  venueParts,
  whenTag,
  type MapMode,
} from "./model";
import { LiveWords, Pair, PlaceRow, type PanelKit } from "./parts";
import type { MapVenueGroup } from "./travel";

/** More than this and the list would push the travel panel off the page. */
const FIRST = 12;

/**
 * Every place on the map as a list, shown while none is selected: the way
 * in for a keyboard, and for a pin that is folded into a count.
 */
export default function VenueList({
  mode,
  venues,
  stadiums,
  kit,
  onPickVenue,
  onPickStadium,
}: {
  mode: MapMode;
  venues: readonly MapVenueGroup[];
  stadiums: readonly MapTeam[];
  kit: PanelKit;
  onPickVenue: (venue: MapVenueGroup) => void;
  onPickStadium: (team: MapTeam) => void;
}) {
  const [all, setAll] = useState(false);
  const games = mode === "games";
  const total = games ? venues.length : stadiums.length;
  if (total === 0) return null;
  const end = all ? total : FIRST;
  return (
    <>
      <SectionHead
        title={games ? "All venues" : "All stadiums"}
        note="Pick one here or on the map"
      />
      <div className="bs-sheet">
        <ul className="m-0 list-none divide-y divide-hair p-0">
          {games
            ? sortVenues(venues).slice(0, end).map((venue) => (
                <li key={venue.key}>
                  <VenueRow venue={venue} kit={kit} onPick={() => onPickVenue(venue)} />
                </li>
              ))
            : sortStadiums(stadiums).slice(0, end).map((team) => (
                <li key={team.team_id}>
                  <PlaceRow
                    id={`team:${team.team_id}`}
                    title={venueParts(team.venue).title}
                    sub={`${team.name} · ${kit.leagueName(team)}`}
                    label={teamMarkerLabel(team, false, false)}
                    onPick={() => onPickStadium(team)}
                  >
                    <TeamBlock
                      name={team.name}
                      abbreviation={team.abbreviation}
                      color={team.color}
                    />
                  </PlaceRow>
                </li>
              ))}
        </ul>
        {total > FIRST && (
          <button
            type="button"
            onClick={() => setAll((open) => !open)}
            className="bs-focus-inset min-h-11 w-full cursor-pointer border-0 border-t border-hair bg-transparent font-condensed text-base font-bold uppercase tracking-[0.06em] text-ink hover:bg-hover"
          >
            {all ? "Show fewer" : `Show all ${total}`}
          </button>
        )}
      </div>
    </>
  );
}

function VenueRow({
  venue,
  kit,
  onPick,
}: {
  venue: MapVenueGroup;
  kit: PanelKit;
  onPick: () => void;
}) {
  const game = leadGame(venue.games);
  if (game === undefined) return null;
  const more = venue.games.length - 1;
  const live = whenTag(game, kit.now).kind === "live";
  return (
    <PlaceRow
      id={`venue:${venue.key}`}
      title={venueParts(venue.venue).title}
      sub={
        <>
          {live ? (
            <LiveWords text={game.period_label} />
          ) : (
            `${dayWord(game.start_time, kit.now)}, ${formatTime(game.start_time)}`
          )}
          {more > 0 && ` · ${more} more`}
        </>
      }
      label={venueMarkerLabel(venue, kit.now)}
      onPick={onPick}
    >
      <Pair game={game} kit={kit} />
    </PlaceRow>
  );
}
