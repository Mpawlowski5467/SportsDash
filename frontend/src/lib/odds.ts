/** American odds with an explicit sign (+144 / -175); "—" when unpriced. */
export function formatMoneyline(value: number | null): string {
  if (value === null) return "—";
  return value > 0 ? `+${value}` : `${value}`;
}

/** Home point spread with an explicit sign (-1.5 / +3); "PK" at zero. */
export function formatSpread(value: number): string {
  if (value === 0) return "PK";
  return value > 0 ? `+${value}` : `${value}`;
}
