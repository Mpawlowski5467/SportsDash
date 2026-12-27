/**
 * The wizard's grids of things to pick: cells of one sheet, parted by
 * hairlines. The grid runs a pixel past the sheet on the right and at the
 * foot, where the sheet clips the last cells' own lines.
 */
export const CELL_GRID =
  "-mb-px -mr-px grid grid-cols-1 min-[24rem]:grid-cols-2 [&>*]:border-b [&>*]:border-r [&>*]:border-hair";

/** A cell: the ink block once it is picked. */
export function cellClass(picked: boolean): string {
  return (
    "bs-focus-inset " +
    (picked ? "bs-inverse bg-block text-on-block" : "bg-sheet hover:bg-tint")
  );
}
