/** Finds room on the board. New things never cover old ones (section 7.2). */

export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

export const GAP = 60;
const COLUMNS = 4;
const CELL_GAP = 24;

export function overlaps(a: Box, b: Box, margin = 0): boolean {
  return (
    a.x < b.x + b.width + margin &&
    b.x < a.x + a.width + margin &&
    a.y < b.y + b.height + margin &&
    b.y < a.y + a.height + margin
  );
}

export function around(boxes: Box[]): Box | null {
  if (!boxes.length) return null;
  const x = Math.min(...boxes.map((b) => b.x));
  const y = Math.min(...boxes.map((b) => b.y));
  return {
    x,
    y,
    width: Math.max(...boxes.map((b) => b.x + b.width)) - x,
    height: Math.max(...boxes.map((b) => b.y + b.height)) - y,
  };
}

/** The first thing lands here: a new viewer sees 0,0 in the corner, under Jitsi's own menu and toolbar. */
const START = { x: 80, y: 90 };

/** The free area to the right of everything, level with the top of the board. */
export function toTheRight(existing: Box[]): { x: number; y: number } {
  const all = around(existing);
  return all ? { x: all.x + all.width + GAP, y: all.y } : { ...START };
}

/** Above everything, where the brainstorm question goes. */
export function above(existing: Box[], height: number): { x: number; y: number } {
  const all = around(existing);
  return all ? { x: all.x, y: all.y - height - GAP } : { ...START };
}

/** The next free cell of the sticky grid. The grid starts where the first sticky is. */
export function nextSticky(existing: Box[], stickies: Box[], size: { width: number; height: number }) {
  const origin = stickies.length ? around(stickies)! : { ...toTheRight(existing) };
  for (let i = 0; ; i++) {
    const spot = {
      x: origin.x + (i % COLUMNS) * (size.width + CELL_GAP),
      y: origin.y + Math.floor(i / COLUMNS) * (size.height + CELL_GAP),
      ...size,
    };
    if (!existing.some((box) => overlaps(spot, box, CELL_GAP / 2))) return { x: spot.x, y: spot.y };
  }
}

/** One column for each group: a heading, then its stickies below it. */
export function columns(start: { x: number; y: number }, groups: Box[][], heading: number) {
  let x = start.x;
  return groups.map((boxes) => {
    const width = Math.max(200, ...boxes.map((b) => b.width));
    let y = start.y + heading + CELL_GAP;
    const spots = boxes.map((box) => {
      const spot = { x, y };
      y += box.height + CELL_GAP;
      return spot;
    });
    const column = { heading: { x, y: start.y }, spots };
    x += width + GAP;
    return column;
  });
}

/** Puts boxes in rows, left to right, without changing their size. */
export function rows(start: { x: number; y: number }, boxes: Box[], maxWidth = 1600) {
  let { x, y } = start;
  let tallest = 0;
  return boxes.map((box) => {
    if (x > start.x && x + box.width > start.x + maxWidth) {
      x = start.x;
      y += tallest + GAP;
      tallest = 0;
    }
    const spot = { x, y };
    x += box.width + GAP;
    tallest = Math.max(tallest, box.height);
    return spot;
  });
}
