import assert from "node:assert/strict";
import { test } from "node:test";
import { above, columns, nextSticky, overlaps, rows, toTheRight, type Box } from "../src/layout.ts";

const box = (x: number, y: number, width = 200, height = 120): Box => ({ x, y, width, height });
const free = (spot: { x: number; y: number }, size: Box, others: Box[]) =>
  others.every((o) => !overlaps({ ...size, ...spot }, o));

test("an empty board starts at the origin", () => {
  assert.deepEqual(toTheRight([]), { x: 80, y: 90 });
  assert.deepEqual(above([], 40), { x: 80, y: 90 });
});

test("a new drawing goes to the right of everything", () => {
  const board = [box(-300, 50), box(900, -80, 50, 900), box(100, 400)];
  assert.deepEqual(toTheRight(board), { x: 1010, y: -80 });
  assert.ok(free(toTheRight(board), box(0, 0, 5000, 5000), board));
});

test("the question goes above everything", () => {
  const board = [box(0, 0), box(10, -200)];
  assert.ok(free(above(board, 40), box(0, 0, 900, 40), board));
});

test("fifty stickies never touch each other or other people's items", () => {
  const people = [box(0, 0, 500, 300), box(760, 130, 90, 90)];
  const stickies: Box[] = [];
  for (let i = 0; i < 50; i++) {
    const spot = nextSticky([...people, ...stickies], stickies, { width: 200, height: 120 });
    const placed = box(spot.x, spot.y);
    assert.ok([...people, ...stickies].every((o) => !overlaps(placed, o)), `sticky ${i}`);
    stickies.push(placed);
  }
});

test("a person's item inside the grid is skipped", () => {
  const first = box(0, 0);
  const inTheWay = box(230, 10, 30, 30);
  const spot = nextSticky([first, inTheWay], [first], { width: 200, height: 120 });
  assert.ok(free(spot, box(0, 0), [first, inTheWay]));
});

test("groups become columns that do not overlap", () => {
  const groups = [[box(0, 0), box(0, 0, 300, 90)], [box(0, 0)], [box(0, 0), box(0, 0), box(0, 0)]];
  const placed = columns({ x: 100, y: 100 }, groups, 40).flatMap((c, g) =>
    c.spots.map((s, i) => ({ ...groups[g][i], ...s })),
  );
  placed.forEach((a, i) => placed.slice(i + 1).forEach((b) => assert.ok(!overlaps(a, b))));
  assert.ok(placed.every((p) => p.y >= 140));
});

test("tidying keeps sizes and never overlaps", () => {
  const items = Array.from({ length: 20 }, (_, i) => box(0, 0, 100 + i * 40, 80 + (i % 3) * 200));
  const placed = rows({ x: 0, y: 0 }, items).map((s, i) => ({ ...items[i], ...s }));
  placed.forEach((a, i) => placed.slice(i + 1).forEach((b) => assert.ok(!overlaps(a, b))));
});
