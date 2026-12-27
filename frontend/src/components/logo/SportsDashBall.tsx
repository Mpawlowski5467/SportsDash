/**
 * The SportsDash ball mark: a circle split into six 60° wedges, one to a
 * sport, with the separators, ring and hub drawn in `currentColor`, so they
 * are ink on a light sheet and light on a dark one.
 *
 * The six wedge GROUPS carry stable classes `sd-w1`..`sd-w6` and the
 * separators/ring/hub group `sd-wsep`, so the boot splash can stagger their
 * assembly purely from CSS without this component needing to know about it.
 */

export interface SportsDashBallProps {
  /**
   * Rendered size in px (square). Sizing classes on `className` win over
   * it, which is how the masthead sizes the mark in rem.
   */
  size?: number;
  className?: string;
}

/** The six wedges and their fills, clockwise from the top. */
const WEDGES: ReadonlyArray<{ sport: string; d: string; fill: string }> = [
  { sport: "basketball", d: "M60,60 L60,8 A52,52 0 0 1 105,34 Z", fill: "#E8643C" },
  { sport: "soccer", d: "M60,60 L105,34 A52,52 0 0 1 105,86 Z", fill: "#F4F1EC" },
  { sport: "tennis", d: "M60,60 L105,86 A52,52 0 0 1 60,112 Z", fill: "#C9D14A" },
  { sport: "volleyball", d: "M60,60 L60,112 A52,52 0 0 1 15,86 Z", fill: "#3B6FD4" },
  { sport: "baseball", d: "M60,60 L15,86 A52,52 0 0 1 15,34 Z", fill: "#F4EFE6" },
  { sport: "football", d: "M60,60 L15,34 A52,52 0 0 1 60,8 Z", fill: "#9A6A43" },
];

/** The six radial separators, over the wedges' edges. */
const SEPARATORS = "M60,60 L60,8 M60,60 L105,34 M60,60 L105,86 M60,60 L60,112 M60,60 L15,86 M60,60 L15,34";

export default function SportsDashBall({ size = 120, className }: SportsDashBallProps) {
  return (
    <svg
      viewBox="0 0 120 120"
      width={size}
      height={size}
      className={className}
      style={{ display: "block" }}
      aria-hidden="true"
    >
      {WEDGES.map((wedge, index) => (
        <g key={wedge.sport} className={`sd-w${index + 1}`}>
          <path d={wedge.d} fill={wedge.fill} />
        </g>
      ))}
      <g className="sd-wsep" stroke="currentColor" strokeWidth="4" strokeLinecap="round">
        <path d={SEPARATORS} />
        <circle cx="60" cy="60" r="52" fill="none" />
        <circle cx="60" cy="60" r="6" fill="currentColor" stroke="none" />
      </g>
    </svg>
  );
}
