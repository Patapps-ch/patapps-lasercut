// Tests vitest pour lib/depth.ts : mapping profondeur <-> EngraveParams.

import { describe, it, expect } from "vitest";
import {
  depthToParams,
  paramsToDepth,
  clamp,
  ANCHOR_LEVEL,
} from "../lib/depth";
import type { MaterialOp } from "../types";

// Preset de référence pour les tests (gravure bois typique).
const op: MaterialOp = {
  kind: "engrave",
  power: 80,
  speed: 3000,
  passes: 1,
  line_interval_mm: 0.1,
  laser_mode: "M4",
  air_assist: false,
  notes: "",
};

describe("clamp", () => {
  it("borne en bas et en haut", () => {
    expect(clamp(-5, 0, 100)).toBe(0);
    expect(clamp(150, 0, 100)).toBe(100);
    expect(clamp(42, 0, 100)).toBe(42);
  });
});

describe("depthToParams", () => {
  it("reproduit exactement le preset au niveau d'ancrage (50)", () => {
    const p = depthToParams(ANCHOR_LEVEL, op);
    expect(p.power).toBe(80);
    expect(p.speed).toBe(3000);
    expect(p.passes).toBe(1);
  });

  it("hérite line_interval_mm et laser_mode du preset", () => {
    const p = depthToParams(50, op);
    expect(p.line_interval_mm).toBe(0.1);
    expect(p.laser_mode).toBe("M4");
  });

  it("renseigne les champs par défaut du modèle EngraveParams", () => {
    const p = depthToParams(50, op);
    expect(p.bidirectional).toBe(true);
    expect(p.overscan_mm).toBe(2.0);
    expect(p.min_power).toBe(0);
  });

  it("au niveau minimum (0) : moins de puissance, plus de vitesse, 1 passe", () => {
    const p = depthToParams(0, op);
    // power = 80 * 0.4 = 32
    expect(p.power).toBe(32);
    // speed = 3000 * 1.6 = 4800
    expect(p.speed).toBe(4800);
    expect(p.passes).toBe(1);
    // gravure plus légère que l'ancrage
    expect(p.power).toBeLessThan(80);
    expect(p.speed).toBeGreaterThan(3000);
  });

  it("au niveau maximum (100) : pleine puissance, vitesse réduite, passes ajoutées", () => {
    const p = depthToParams(100, op);
    // power = clamp(80 * 1.3, 0, 100) = 100 (le curseur « plus profond » monte jusqu'à +30 % du preset)
    expect(p.power).toBe(100);
    // speed = 3000 * 0.5 = 1500
    expect(p.speed).toBe(1500);
    // passes = 1 + 3 = 4
    expect(p.passes).toBe(4);
  });

  it("la puissance croît et la vitesse décroît de façon monotone avec le niveau", () => {
    const levels = [0, 25, 50, 75, 100];
    const powers = levels.map((l) => depthToParams(l, op).power);
    const speeds = levels.map((l) => depthToParams(l, op).speed);
    for (let i = 1; i < powers.length; i++) {
      expect(powers[i]).toBeGreaterThanOrEqual(powers[i - 1]);
      expect(speeds[i]).toBeLessThanOrEqual(speeds[i - 1]);
    }
  });

  it("borne le niveau hors de [0,100]", () => {
    expect(depthToParams(-20, op)).toEqual(depthToParams(0, op));
    expect(depthToParams(200, op)).toEqual(depthToParams(100, op));
  });

  it("garde au minimum 1 passe et une vitesse >= 1", () => {
    const slow: MaterialOp = { ...op, speed: 1, passes: 1 };
    const p = depthToParams(100, slow);
    expect(p.passes).toBeGreaterThanOrEqual(1);
    expect(p.speed).toBeGreaterThanOrEqual(1);
  });
});

describe("paramsToDepth (inverse approximatif)", () => {
  it("retrouve le niveau d'ancrage à partir du preset brut", () => {
    const p = depthToParams(ANCHOR_LEVEL, op);
    expect(paramsToDepth(p, op)).toBe(50);
  });

  it("aller-retour stable sur plusieurs niveaux (à ±3)", () => {
    for (const level of [0, 25, 50, 75, 100]) {
      const p = depthToParams(level, op);
      const back = paramsToDepth(p, op);
      expect(Math.abs(back - level)).toBeLessThanOrEqual(3);
    }
  });

  it("un niveau bas donne un résultat inférieur à l'ancrage", () => {
    const p = depthToParams(10, op);
    expect(paramsToDepth(p, op)).toBeLessThan(ANCHOR_LEVEL);
  });

  it("un niveau haut donne un résultat supérieur à l'ancrage", () => {
    const p = depthToParams(90, op);
    expect(paramsToDepth(p, op)).toBeGreaterThan(ANCHOR_LEVEL);
  });

  it("borne le résultat dans [0,100] même avec des params extrêmes", () => {
    const extreme = depthToParams(50, op);
    extreme.power = 1000;
    extreme.speed = 1;
    expect(paramsToDepth(extreme, op)).toBeLessThanOrEqual(100);
    expect(paramsToDepth(extreme, op)).toBeGreaterThanOrEqual(0);
  });
});
