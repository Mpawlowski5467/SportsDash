import type { ReactNode } from "react";

import { Button, FollowMark, Icon, MarkedName, SectionHead, Tag, TeamBlock } from "../../components/bs";
import Select from "../../components/Select";
import { formatTime } from "../../lib/time";
import {
  dayWord,
  distance,
  flightParts,
  venueParts,
  zoneShift,
  type Trip,
  type Units,
} from "./model";
import { PlaneIcon, type PanelKit } from "./parts";

/** A team's next away game, as a journey. */
export default function TravelPanel({
  trips,
  trip,
  units,
  kit,
  onChoose,
  onFollow,
}: {
  /** Every trip on offer; more than one brings a picker. */
  trips: readonly Trip[];
  trip: Trip;
  units: Units;
  kit: PanelKit;
  onChoose: (teamId: string) => void;
  onFollow: () => void;
}) {
  const { team, game, info } = trip;
  const far = distance(info.distanceKm, units);
  const flight = flightParts(info.flightMinutes);
  const host = kit.identify(game.home, game.league_id);
  return (
    <section aria-label="Team travel">
      <SectionHead
        title="Team travel"
        note={game.phase === "scheduled" ? "Next away game" : "Away now"}
      />
      <div className="bs-sheet px-4 pb-3.5 pt-3">
        {trips.length > 1 ? (
          <Select
            fill
            ariaLabel="Team"
            value={team.team_id}
            onChange={onChoose}
            options={trips.map(({ team: option }) => ({
              id: option.team_id,
              label: option.name,
              abbreviation: option.abbreviation,
              color: option.color,
            }))}
          />
        ) : (
          <p className="m-0 flex items-center gap-2 font-bold leading-tight">
            <TeamBlock name={team.name} abbreviation={team.abbreviation} color={team.color} />
            <span className="min-w-0">
              <MarkedName
                name={team.name}
                mark={team.source === "followed" && <FollowMark className="ml-2" />}
              />
            </span>
          </p>
        )}
        <p className="m-0 mt-2 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-medium text-ink-2">
          {venueParts(team.venue).title}
          <Icon>
            <path d="M5 12h14M13 6l6 6-6 6" />
          </Icon>
          <span className="sr-only">to</span>
          {venueParts(info.destVenue).title}
          {info.inTransit && <Tag>In transit</Tag>}
        </p>
        <dl className="m-0 mt-2.5 grid grid-cols-2">
          <Stat label="Distance">
            {far.value}
            <Unit> {far.unit}</Unit>
          </Stat>
          <Stat
            label={`${dayWord(game.start_time, kit.now)}, at ${host.abbreviation ?? game.home.name}`}
          >
            {formatTime(game.start_time)}
          </Stat>
          <Stat label="Flight, about">
            {flight.hours > 0 && (
              <>
                {flight.hours}
                <Unit>h </Unit>
              </>
            )}
            {flight.minutes}
            <Unit>m</Unit>
          </Stat>
          <Stat label="Time zones">
            {zoneShift(info.tzDelta)}
            {info.tzDelta !== 0 && <Unit>h</Unit>}
          </Stat>
        </dl>
        <Button variant="ghost" className="mt-2.5 w-full" onClick={onFollow}>
          <PlaneIcon />
          Follow the flight
        </Button>
      </div>
    </section>
  );
}

function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="border-t border-hair py-1.5 pr-3 even:border-l even:pl-3">
      <dt className="bs-label text-[0.8125rem]">{label}</dt>
      <dd className="m-0 font-condensed text-3xl font-bold leading-none">{children}</dd>
    </div>
  );
}

function Unit({ children }: { children: ReactNode }) {
  return <span className="text-lg">{children}</span>;
}
