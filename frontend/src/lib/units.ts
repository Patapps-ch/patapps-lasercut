// lib/units.ts : conversions d'unités et formatage pour l'UI.
//
// La zone de travail du Pixi 10W est de 100×100 mm (ARCHITECTURE.md §0).
// Le canvas de prévisualisation affiche cette zone à une ÉCHELLE donnée
// (pixels par millimètre). Toutes les conversions mm<->px utilisent cette
// échelle ; la zone fait donc `BED_SIZE_MM * scale` pixels de côté.

/** Taille de la zone utile du graveur, en millimètres (carrée). */
export const BED_SIZE_MM = 100;

/**
 * Borne `v` dans l'intervalle [min, max]. (Réexporté ici pour l'usage canvas ;
 * `lib/depth.ts` a son propre `clamp` identique pour rester autonome.)
 */
export function clamp(v: number, min: number, max: number): number {
  if (v < min) return min;
  if (v > max) return max;
  return v;
}

/**
 * Convertit des millimètres en pixels canvas.
 * @param mm    valeur en millimètres
 * @param scale échelle en pixels par millimètre (px/mm)
 */
export function mmToPx(mm: number, scale: number): number {
  return mm * scale;
}

/**
 * Convertit des pixels canvas en millimètres.
 * @param px    valeur en pixels
 * @param scale échelle en pixels par millimètre (px/mm)
 */
export function pxToMm(px: number, scale: number): number {
  if (scale === 0) return 0;
  return px / scale;
}

/**
 * Calcule l'échelle (px/mm) pour faire tenir la zone 100×100 mm dans un canvas
 * de `canvasSizePx` pixels de côté. Pratique pour dimensionner la preview.
 */
export function bedScale(canvasSizePx: number): number {
  return canvasSizePx / BED_SIZE_MM;
}

/**
 * Formate une durée en secondes vers une chaîne lisible :
 *   - moins d'une heure  -> "mm:ss"   (ex: 75 s -> "01:15")
 *   - une heure ou plus  -> "h:mm"    (ex: 3725 s -> "1:02")
 * Les valeurs négatives ou non finies sont traitées comme 0. Les secondes sont
 * arrondies à l'entier le plus proche avant formatage.
 */
export function formatDuration(s: number): string {
  if (!Number.isFinite(s) || s < 0) s = 0;
  const total = Math.round(s);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;

  if (hours >= 1) {
    // Format "h:mm" : les minutes sur 2 chiffres, l'heure sans padding.
    return `${hours}:${String(minutes).padStart(2, "0")}`;
  }
  // Format "mm:ss" : minutes et secondes sur 2 chiffres.
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}
