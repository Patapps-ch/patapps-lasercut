// lib/depth.ts : mapping « niveau de profondeur » <-> paramètres de gravure.
//
// Le « niveau de profondeur » est un curseur CONTINU de 0 à 100 qui décrit
// l'intensité de gravure souhaitée, du plus léger au plus profond, en partant
// d'un point de référence (le preset matériau `MaterialOp`). Concrètement il
// module trois grandeurs à partir du preset :
//   - puissance (%)   : augmente avec la profondeur,
//   - vitesse (mm/min) : diminue avec la profondeur (laser plus longtemps sur la matière),
//   - passes           : augmente par paliers pour les profondeurs élevées.
//
// CONVENTION (le contrat l'exige déterministe) : le niveau 50 reproduit
// EXACTEMENT le preset (power/speed/passes du `MaterialOp`). En dessous de 50
// on grave plus léger (moins de puissance, plus de vitesse, 1 passe), au-dessus
// on grave plus profond / on tend vers la découpe (plus de puissance, moins de
// vitesse, davantage de passes). Cela rend `depthToParams` et son inverse
// cohérents autour du point d'ancrage du preset.

import type { EngraveParams, MaterialOp } from "../types";

/** Borne `v` dans l'intervalle [min, max]. */
export function clamp(v: number, min: number, max: number): number {
  if (v < min) return min;
  if (v > max) return max;
  return v;
}

// --- Constantes de la formule (documentées, déterministes) -----------------

/** Niveau d'ancrage : à ce niveau, on reproduit exactement le preset. */
export const ANCHOR_LEVEL = 50;

/**
 * Facteurs multiplicatifs appliqués au preset aux deux extrémités du curseur.
 * Interpolation LINÉAIRE entre l'extrémité basse (level=0), l'ancrage
 * (level=50, facteur 1.0) et l'extrémité haute (level=100).
 */
const POWER_AT_MIN = 0.4; // 40 % de la puissance du preset au plus léger
const POWER_AT_MAX = 1.3; // jusqu'à 130 % du preset au plus profond (borné à 100 % absolu)
const SPEED_AT_MIN = 1.6; // 160 % de la vitesse du preset au plus léger (passe vite)
const SPEED_AT_MAX = 0.5; // 50 % de la vitesse au plus profond (passe lentement)

/**
 * Passes : 1 en dessous de l'ancrage, puis on ajoute des passes par paliers
 * au-delà. À level=100 on atteint `base_passes` du preset + PASSES_BONUS_MAX.
 */
const PASSES_BONUS_MAX = 3;

/**
 * Interpolation linéaire d'un facteur en fonction du niveau, en passant par
 * l'ancrage (1.0 au niveau 50). `lo` = facteur au niveau 0, `hi` = au niveau 100.
 */
function lerpFactor(level: number, lo: number, hi: number): number {
  const t = level / 100; // 0..1
  const anchorT = ANCHOR_LEVEL / 100; // 0.5
  if (t <= anchorT) {
    // Segment bas : lo (t=0) -> 1.0 (t=anchor)
    const k = anchorT === 0 ? 1 : t / anchorT;
    return lo + (1 - lo) * k;
  }
  // Segment haut : 1.0 (t=anchor) -> hi (t=1)
  const k = anchorT === 1 ? 1 : (t - anchorT) / (1 - anchorT);
  return 1 + (hi - 1) * k;
}

/**
 * Convertit un niveau de profondeur (0..100) + un preset matériau (`MaterialOp`)
 * en paramètres de gravure complets (`EngraveParams`).
 *
 * Formule :
 *   power = round( clamp(op.power * lerp(level, POWER_AT_MIN, POWER_AT_MAX), 0, 100) )
 *   speed = round( max(1, op.speed * lerp(level, SPEED_AT_MIN, SPEED_AT_MAX)) )
 *   passes = op.passes                                  si level <= 50
 *          = op.passes + round((level-50)/50 * PASSES_BONUS_MAX)  si level > 50
 *
 * Les autres champs (line_interval_mm, laser_mode) proviennent du preset ;
 * les champs sans équivalent dans `MaterialOp` reçoivent des valeurs par
 * défaut conformes au modèle backend (`EngraveParams`).
 */
export function depthToParams(level: number, op: MaterialOp): EngraveParams {
  const lvl = clamp(level, 0, 100);

  const power = Math.round(
    clamp(op.power * lerpFactor(lvl, POWER_AT_MIN, POWER_AT_MAX), 0, 100),
  );
  const speed = Math.round(
    Math.max(1, op.speed * lerpFactor(lvl, SPEED_AT_MIN, SPEED_AT_MAX)),
  );

  let passes = op.passes;
  if (lvl > ANCHOR_LEVEL) {
    const extra = Math.round(
      ((lvl - ANCHOR_LEVEL) / (100 - ANCHOR_LEVEL)) * PASSES_BONUS_MAX,
    );
    passes = op.passes + extra;
  }
  passes = Math.max(1, passes);

  return {
    power,
    speed,
    passes,
    line_interval_mm: op.line_interval_mm,
    laser_mode: op.laser_mode,
    bidirectional: true,
    overscan_mm: 2.0,
    auto_overscan: true,
    accel_mm_s2: 300,
    bidir_offset_mm: 0,
    skip_white_mm: 4.0,
    min_power: 0,
  };
}

/**
 * Inverse APPROXIMATIF : retrouve le niveau de profondeur (0..100) qui, passé à
 * `depthToParams(level, op)`, produit des paramètres proches de `params`.
 *
 * Choix de l'estimateur : la VITESSE est la seule grandeur qui varie de façon
 * monotone sur TOUT l'intervalle (SPEED_AT_MIN au niveau 0 → 1.0 à l'ancrage →
 * SPEED_AT_MAX au niveau 100). C'est donc l'estimateur principal, fiable de 0 à
 * 100. La PUISSANCE ne varie qu'en dessous de l'ancrage (POWER_AT_MAX = 1.0 la
 * rend plate au-dessus) : on ne s'en sert que dans le segment bas, pour affiner.
 * Les PASSES sont quantifiées (paliers entiers) et n'apportent pas de précision
 * supplémentaire : on les ignore ici.
 *
 * Garantie de cohérence : `paramsToDepth(depthToParams(L, op), op)` ≈ L
 * (à ±1–2 près, l'écart venant des arrondis entiers de power/speed).
 */
export function paramsToDepth(params: EngraveParams, op: MaterialOp): number {
  // Estimateur principal : la vitesse (monotone sur [0,100]).
  const levelFromSpeed = invertFactor(
    op.speed === 0 ? 1 : params.speed / op.speed,
    SPEED_AT_MIN,
    SPEED_AT_MAX,
  );

  // Sous l'ancrage, la puissance varie aussi -> on moyenne pour affiner.
  // Au-dessus, elle est plate (non informative) -> vitesse seule.
  if (levelFromSpeed < ANCHOR_LEVEL) {
    const levelFromPower = invertFactor(
      op.power === 0 ? 1 : params.power / op.power,
      POWER_AT_MIN,
      POWER_AT_MAX,
    );
    return clamp(Math.round((levelFromSpeed + levelFromPower) / 2), 0, 100);
  }
  return clamp(Math.round(levelFromSpeed), 0, 100);
}

/**
 * Inverse de `lerpFactor` : retrouve le niveau (0..100) qui produit le facteur
 * `f`, en gérant les deux segments (sous / au-dessus de l'ancrage). Robuste si
 * `lo == 1` ou `hi == 1` (segment plat -> renvoie l'ancrage).
 */
function invertFactor(f: number, lo: number, hi: number): number {
  const anchorT = ANCHOR_LEVEL / 100; // 0.5
  // Détermine de quel côté de 1.0 se situe le facteur cible.
  // lo et hi sont des facteurs aux extrémités ; on choisit le segment dont
  // l'intervalle [min(extrémité,1), max(extrémité,1)] contient f.
  const loMin = Math.min(lo, 1);
  const loMax = Math.max(lo, 1);
  const inLowSegment = f >= loMin && f <= loMax;

  if (inLowSegment && lo !== 1) {
    // f = lo + (1-lo)*k  =>  k = (f-lo)/(1-lo) ,  t = k*anchorT
    const k = clamp((f - lo) / (1 - lo), 0, 1);
    return k * anchorT * 100;
  }
  if (hi !== 1) {
    // f = 1 + (hi-1)*k  =>  k = (f-1)/(hi-1) ,  t = anchorT + k*(1-anchorT)
    const k = clamp((f - 1) / (hi - 1), 0, 1);
    return (anchorT + k * (1 - anchorT)) * 100;
  }
  // Segment plat : aucune information -> ancrage.
  return ANCHOR_LEVEL;
}
