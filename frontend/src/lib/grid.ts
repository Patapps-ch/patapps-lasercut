// lib/grid.ts : calcul des positions d'une grille d'exemplaires sur la plaque.

export interface GridPlacement {
  x_mm: number;
  y_mm: number;
}

const EPS = 1e-9;

function clampInt(v: number, min: number, max: number): number {
  if (!Number.isFinite(v)) return min;
  return Math.max(min, Math.min(max, Math.round(v)));
}

function clampFloat(v: number, min: number, max: number): number {
  if (!Number.isFinite(v)) return min;
  return Math.max(min, Math.min(max, v));
}

function round2(v: number): number {
  return Math.round(v * 100) / 100;
}

function maxFits(origin: number, size: number, gap: number, bed: number): number {
  const step = size + gap;
  if (size <= 0 || step <= 0) return 1;
  const remaining = bed - origin - size;
  if (remaining < -EPS) return 1;
  return 1 + Math.max(0, Math.floor((remaining + EPS) / step));
}

/**
 * Calcule les positions des copies d'un élément répété en grille à partir de
 * sa position d'origine (coin bas-gauche), colonnes vers la droite, rangées
 * vers le haut. Exclut la case (0,0) (l'original) et limite le résultat à ce
 * qui tient dans la plaque.
 */
export function gridPositions(
  base: { x_mm: number; y_mm: number; width_mm: number; height_mm: number },
  cols: number,
  rows: number,
  gapMm: number,
  bed = 100,
): { positions: GridPlacement[]; fitsCols: number; fitsRows: number } {
  const targetCols = clampInt(cols, 1, 20);
  const targetRows = clampInt(rows, 1, 20);
  const gap = clampFloat(gapMm, 0, 50);

  const fitsCols = maxFits(base.x_mm, base.width_mm, gap, bed);
  const fitsRows = maxFits(base.y_mm, base.height_mm, gap, bed);

  const usedCols = Math.min(targetCols, fitsCols);
  const usedRows = Math.min(targetRows, fitsRows);

  const stepX = base.width_mm + gap;
  const stepY = base.height_mm + gap;

  const positions: GridPlacement[] = [];
  for (let r = 0; r < usedRows; r += 1) {
    for (let c = 0; c < usedCols; c += 1) {
      if (r === 0 && c === 0) continue;
      positions.push({
        x_mm: round2(base.x_mm + c * stepX),
        y_mm: round2(base.y_mm + r * stepY),
      });
    }
  }

  return { positions, fitsCols, fitsRows };
}
