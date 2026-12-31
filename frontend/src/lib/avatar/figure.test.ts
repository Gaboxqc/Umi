import { describe, expect, it } from "vitest";
import { figureBoxes } from "./figure";

const size = { width: 100, height: 60 };
const square = (x0: number, y0: number, x1: number, y1: number) => (
  { points: [x0, y0, x1, y0, x1, y1, x0, y1], triangles: [0, 1, 2, 0, 2, 3] });

describe("where clicks reach her (S2, D2)", () => {
  it("follows her outline row by row, not the box around all of her", () => {
    const head = square(40, 0, 60, 19), skirt = square(20, 20, 80, 39);
    expect(figureBoxes([head, skirt], size, 20)).toEqual([
      { x: 40, y: 0, width: 20, height: 20 },
      { x: 20, y: 20, width: 60, height: 20 },
    ]);
  });

  it("is cut to the window when she is zoomed in", () => {
    expect(figureBoxes([square(-50, -50, 300, 300)], size, 30)).toEqual([
      { x: 0, y: 0, width: 100, height: 30 },
      { x: 0, y: 30, width: 100, height: 30 },
    ]);
  });

  it("is empty when nothing of her is drawn there", () => {
    expect(figureBoxes([], size)).toEqual([]);
    expect(figureBoxes([square(200, 0, 300, 50)], size)).toEqual([]);
    expect(figureBoxes([{ points: [NaN, NaN, NaN, NaN, NaN, NaN], triangles: [0, 1, 2] }], size)).toEqual([]);
  });
});
