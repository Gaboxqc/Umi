// Where her figure really is inside her window (Stage E D2). The model's own bounds are its whole canvas, empty margins
// included, so on another PC she blocked the desktop icons next to her (friend's test, 2026-12-30). This reads
// the triangles that are drawn and gives one box per thin row, which together follow her outline.
export interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** One drawn part of the model: its points in window pixels (x, y, x, y, ...) and its triangles (indices). */
export interface Part {
  points: ArrayLike<number>;
  triangles: ArrayLike<number>;
}

export const ROW = 12;              // pixels; thin enough to follow her outline, few enough to compare every 50 ms

/** One box per row of the window that holds some of her, cut to the window. */
export function figureBoxes(parts: Iterable<Part>, size: { width: number; height: number }, row = ROW): Box[] {
  const rows = Math.max(0, Math.ceil(size.height / row));
  const left = new Array<number>(rows).fill(Infinity);
  const right = new Array<number>(rows).fill(-Infinity);
  for (const { points, triangles } of parts) {
    for (let t = 0; t + 2 < triangles.length; t += 3) {
      const a = triangles[t] * 2, b = triangles[t + 1] * 2, c = triangles[t + 2] * 2;
      const x0 = Math.min(points[a], points[b], points[c]), x1 = Math.max(points[a], points[b], points[c]);
      const y0 = Math.min(points[a + 1], points[b + 1], points[c + 1]);
      const y1 = Math.max(points[a + 1], points[b + 1], points[c + 1]);
      if (!(x1 > x0 && y1 > y0)) continue;                   // flat, or not a number
      const last = Math.min(rows - 1, Math.floor(y1 / row));
      for (let r = Math.max(0, Math.floor(y0 / row)); r <= last; r++) {
        if (x0 < left[r]) left[r] = x0;
        if (x1 > right[r]) right[r] = x1;
      }
    }
  }
  const boxes: Box[] = [];
  for (let r = 0; r < rows; r++) {
    const x0 = Math.max(0, left[r]), x1 = Math.min(size.width, right[r]);
    if (x1 > x0) boxes.push({ x: x0, y: r * row, width: x1 - x0, height: row });
  }
  return boxes;
}
