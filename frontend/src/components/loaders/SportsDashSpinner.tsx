import SportsDashBall from "../logo/SportsDashBall";

export interface SportsDashSpinnerProps {
  /** Diameter of the mark in px. */
  size?: number;
  /** What it says under the mark, and to a screen reader. */
  label?: string;
  className?: string;
}

/**
 * The everyday spinner: the mark rolling, on an uneven easing (`.sd-roll` in
 * index.css) that gives it a real roll rather than a flat mechanical spin.
 * With motion reduced it stands still.
 */
export default function SportsDashSpinner({
  size = 88,
  label = "Loading",
  className,
}: SportsDashSpinnerProps) {
  return (
    <div
      role="status"
      className={
        "inline-flex flex-col items-center gap-3.5" +
        (className ? ` ${className}` : "")
      }
    >
      <span className="sd-roll inline-flex">
        <SportsDashBall size={size} />
      </span>
      <span className="bs-label">{label}</span>
    </div>
  );
}
