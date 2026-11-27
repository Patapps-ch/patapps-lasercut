// Tests vitest pour lib/grid.ts : calcul des positions de répétition en grille.

import { describe, it, expect } from "vitest";
import { gridPositions } from "../lib/grid";

describe("gridPositions", () => {
  it("2x1 depuis (10,10) taille 20x30 gap 5 renvoie une copie en (35,10)", () => {
    const res = gridPositions({ x_mm: 10, y_mm: 10, width_mm: 20, height_mm: 30 }, 2, 1, 5);
    expect(res.positions).toEqual([{ x_mm: 35, y_mm: 10 }]);
    expect(res.fitsCols).toBe(3);
    expect(res.fitsRows).toBe(2);
  });

  it("3x3 renvoie 8 positions dans l'ordre rangée par rangée (sans l'original)", () => {
    const res = gridPositions({ x_mm: 0, y_mm: 0, width_mm: 15, height_mm: 20 }, 3, 3, 5);
    expect(res.positions).toHaveLength(8);
    expect(res.positions).toEqual([
      { x_mm: 20, y_mm: 0 },
      { x_mm: 40, y_mm: 0 },
      { x_mm: 0, y_mm: 25 },
      { x_mm: 20, y_mm: 25 },
      { x_mm: 40, y_mm: 25 },
      { x_mm: 0, y_mm: 50 },
      { x_mm: 20, y_mm: 50 },
      { x_mm: 40, y_mm: 50 },
    ]);
  });

  it("réduit une grille trop grande à ce qui tient dans la plaque", () => {
    const base = { x_mm: 10, y_mm: 10, width_mm: 25, height_mm: 25 };
    const res = gridPositions(base, 10, 10, 5, 100);
    expect(res.fitsCols).toBe(3);
    expect(res.fitsRows).toBe(3);
    expect(res.positions).toHaveLength(8);
    for (const p of res.positions) {
      expect(p.x_mm + base.width_mm).toBeLessThanOrEqual(100);
      expect(p.y_mm + base.height_mm).toBeLessThanOrEqual(100);
    }
  });

  it("colle les éléments quand gap vaut 0", () => {
    const res = gridPositions({ x_mm: 0, y_mm: 0, width_mm: 20, height_mm: 30 }, 3, 2, 0);
    expect(res.fitsCols).toBe(5);
    expect(res.fitsRows).toBe(3);
    expect(res.positions).toEqual([
      { x_mm: 20, y_mm: 0 },
      { x_mm: 40, y_mm: 0 },
      { x_mm: 0, y_mm: 30 },
      { x_mm: 20, y_mm: 30 },
      { x_mm: 40, y_mm: 30 },
    ]);
  });

  it("borne cols/rows dans 1..20 et gap dans 0..50", () => {
    const capped = gridPositions({ x_mm: 0, y_mm: 0, width_mm: 2, height_mm: 2 }, 30, 1, 0, 100);
    expect(capped.positions).toHaveLength(19);
    expect(capped.fitsCols).toBe(50);

    const low = gridPositions({ x_mm: 0, y_mm: 0, width_mm: 10, height_mm: 10 }, 0, -2, -5);
    expect(low.positions).toEqual([]);
    expect(low.fitsCols).toBe(10);
    expect(low.fitsRows).toBe(10);

    const bigGap = gridPositions({ x_mm: 0, y_mm: 0, width_mm: 10, height_mm: 10 }, 2, 1, 80, 100);
    expect(bigGap.positions).toEqual([{ x_mm: 60, y_mm: 0 }]);
  });

  it("garantit fitsCols/fitsRows >= 1 et ne renvoie aucune case hors plaque", () => {
    const edge = gridPositions({ x_mm: 70, y_mm: 70, width_mm: 25, height_mm: 25 }, 3, 3, 5, 100);
    expect(edge.fitsCols).toBe(1);
    expect(edge.fitsRows).toBe(1);
    expect(edge.positions).toEqual([]);

    const overflow = gridPositions({ x_mm: 90, y_mm: 90, width_mm: 20, height_mm: 20 }, 2, 2, 0, 100);
    expect(overflow.fitsCols).toBe(1);
    expect(overflow.fitsRows).toBe(1);
    expect(overflow.positions).toEqual([]);
  });
});
