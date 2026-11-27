// lib/shapes.ts : géométrie d'aperçu (mm) pour le trou d'accroche (œillet).
// Miroir des primitives backend (vector.circle_path / slot_path) afin que
// l'aperçu rouge corresponde EXACTEMENT au G-code de découpe généré.

import type { CutParams, HoleSpec, Placement } from "../types";

/** Polyligne fermée d'un rectangle à coins arrondis (coin bas-gauche). */
export function roundedRectPath(
  x0: number,
  y0: number,
  w: number,
  h: number,
  r: number,
  segments = 16,
): [number, number][] {
  const rr = Math.max(0, Math.min(r, Math.min(w, h) / 2));
  const n = Math.max(2, segments);
  const pts: [number, number][] = [];
  const arc = (cx: number, cy: number, a0: number, a1: number): void => {
    for (let i = 0; i <= n; i++) {
      const a = a0 + ((a1 - a0) * i) / n;
      pts.push([cx + rr * Math.cos(a), cy + rr * Math.sin(a)]);
    }
  };
  arc(x0 + w - rr, y0 + rr, -Math.PI / 2, 0);
  arc(x0 + w - rr, y0 + h - rr, 0, Math.PI / 2);
  arc(x0 + rr, y0 + h - rr, Math.PI / 2, Math.PI);
  arc(x0 + rr, y0 + rr, Math.PI, (3 * Math.PI) / 2);
  pts.push(pts[0]);
  return pts;
}

/** Contour-étiquette (forme paramétrique) pour l'aperçu, ou null si silhouette. */
export function tagOutline(cut: CutParams, p: Placement): [number, number][] | null {
  if (cut.shape === "silhouette") return null;
  const m = Math.max(0, cut.margin_mm);
  const sx = p.x_mm - m;
  const sy = p.y_mm - m;
  const sw = p.width_mm + 2 * m;
  const sh = p.height_mm + 2 * m;
  if (cut.shape === "rounded_rect") return roundedRectPath(sx, sy, sw, sh, cut.corner_radius_mm);
  if (cut.shape === "pill") return roundedRectPath(sx, sy, sw, sh, Math.min(sw, sh) / 2);
  // circle : cercle CIRCONSCRIT (diamètre = diagonale de l'emprise) -> englobe
  // réellement le dessin (ne rogne pas les coins). Cohérent avec job.py.
  const side = Math.hypot(sw, sh);
  const cx = p.x_mm + p.width_mm / 2;
  const cy = p.y_mm + p.height_mm / 2;
  return roundedRectPath(cx - side / 2, cy - side / 2, side, side, side / 2);
}

/** Polyligne fermée approchant un cercle (centre, rayon) en mm. */
export function circlePath(
  cx: number,
  cy: number,
  r: number,
  segments = 64,
): [number, number][] {
  const rr = Math.max(0.05, r);
  const n = Math.max(12, segments);
  const pts: [number, number][] = [];
  for (let i = 0; i < n; i++) {
    const a = (2 * Math.PI * i) / n;
    pts.push([cx + rr * Math.cos(a), cy + rr * Math.sin(a)]);
  }
  pts.push(pts[0]);
  return pts;
}

/** Polyligne fermée d'une fente/capsule (longueur totale × largeur), tournée. */
export function slotPath(
  cx: number,
  cy: number,
  length: number,
  width: number,
  angleDeg = 0,
  segments = 24,
): [number, number][] {
  const w = Math.max(0.05, width);
  const r = w / 2;
  const half = Math.max(0, (length - w) / 2);
  const n = Math.max(6, segments);
  const local: [number, number][] = [];
  for (let i = 0; i <= n; i++) {
    const a = -Math.PI / 2 + (Math.PI * i) / n;
    local.push([half + r * Math.cos(a), r * Math.sin(a)]);
  }
  for (let i = 0; i <= n; i++) {
    const a = Math.PI / 2 + (Math.PI * i) / n;
    local.push([-half + r * Math.cos(a), r * Math.sin(a)]);
  }
  local.push(local[0]);
  const ca = Math.cos((angleDeg * Math.PI) / 180);
  const sa = Math.sin((angleDeg * Math.PI) / 180);
  return local.map(([lx, ly]) => [cx + lx * ca - ly * sa, cy + lx * sa + ly * ca]);
}

/** Polyligne d'aperçu du trou d'accroche, ou null si aucun. */
export function holePreview(hole: HoleSpec): [number, number][] | null {
  if (hole.kind === "round") {
    return circlePath(hole.x_mm, hole.y_mm, Math.max(0.2, hole.diameter_mm) / 2);
  }
  if (hole.kind === "slot") {
    return slotPath(hole.x_mm, hole.y_mm, hole.slot_length_mm, hole.slot_width_mm, hole.angle_deg);
  }
  return null;
}
