import { useEffect, useState } from "react";

/** Up-to-two-letter initials from a player's name (e.g. "Cole Palmer" → "CP"). */
function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

interface Props {
  /** The player's headshot/cutout URL, or null when none is stored. */
  photoUrl?: string | null;
  /** Full player name — drives the alt text and the initials fallback. */
  name: string;
}

/**
 * A player's headshot beside a row of the leaders board: `photo_url` cropped
 * to a square, or their initials in the same square when there is no URL or
 * the image fails to load, so the row never shifts.
 */
export default function PlayerAvatar({
  photoUrl,
  name,
}: Props) {
  const [failed, setFailed] = useState(false);

  // Reset the error latch when the URL changes so a previously-broken image
  // doesn't suppress a new, valid one if the node is reused.
  useEffect(() => {
    setFailed(false);
  }, [photoUrl]);

  const showImage = !!photoUrl && !failed;

  if (showImage) {
    return (
      <img
        src={photoUrl as string}
        alt=""
        aria-hidden="true"
        loading="lazy"
        width={36}
        height={36}
        onError={() => setFailed(true)}
        className="h-9 w-9 shrink-0 bg-hair object-cover object-top"
      />
    );
  }

  return (
    <span
      aria-hidden="true"
      // The hover fill, not the rule grey: High contrast lifts its rules
      // so far that ink on them drops under 7:1.
      className="inline-flex h-9 w-9 shrink-0 items-center justify-center border border-rule bg-hover text-[0.8125rem] font-semibold tracking-wide text-ink"
    >
      {initials(name)}
    </span>
  );
}
