// Tests vitest pour lib/units.ts : conversions mm<->px et formatage de durée.

import { describe, it, expect } from "vitest";
import {
  mmToPx,
  pxToMm,
  bedScale,
  formatDuration,
  clamp,
  BED_SIZE_MM,
} from "../lib/units";

describe("BED_SIZE_MM", () => {
  it("vaut 100 mm (zone du Pixi 10W)", () => {
    expect(BED_SIZE_MM).toBe(100);
  });
});

describe("clamp", () => {
  it("borne correctement", () => {
    expect(clamp(-1, 0, 10)).toBe(0);
    expect(clamp(11, 0, 10)).toBe(10);
    expect(clamp(5, 0, 10)).toBe(5);
  });
});

describe("mmToPx / pxToMm", () => {
  it("convertit mm -> px à l'échelle donnée", () => {
    // 5 px/mm : 10 mm = 50 px
    expect(mmToPx(10, 5)).toBe(50);
    expect(mmToPx(0, 5)).toBe(0);
  });

  it("convertit px -> mm à l'échelle donnée", () => {
    expect(pxToMm(50, 5)).toBe(10);
  });

  it("est réversible (aller-retour identité)", () => {
    const scale = 4.2;
    for (const mm of [0, 12.5, 100]) {
      expect(pxToMm(mmToPx(mm, scale), scale)).toBeCloseTo(mm, 9);
    }
  });

  it("pxToMm renvoie 0 si l'échelle est nulle (pas de division par zéro)", () => {
    expect(pxToMm(50, 0)).toBe(0);
  });
});

describe("bedScale", () => {
  it("calcule px/mm pour faire tenir la zone 100x100 dans un canvas carré", () => {
    // canvas de 600 px -> 6 px/mm
    expect(bedScale(600)).toBe(6);
    // la zone fait alors 600 px de côté
    expect(mmToPx(BED_SIZE_MM, bedScale(600))).toBe(600);
  });
});

describe("formatDuration", () => {
  it("formate en mm:ss sous une heure", () => {
    expect(formatDuration(0)).toBe("00:00");
    expect(formatDuration(5)).toBe("00:05");
    expect(formatDuration(75)).toBe("01:15");
    expect(formatDuration(599)).toBe("09:59");
    expect(formatDuration(3599)).toBe("59:59");
  });

  it("formate en h:mm à partir d'une heure", () => {
    expect(formatDuration(3600)).toBe("1:00");
    expect(formatDuration(3725)).toBe("1:02"); // 1 h 02 min 05 s -> "1:02"
    expect(formatDuration(7380)).toBe("2:03"); // 2 h 03 min
    expect(formatDuration(36000)).toBe("10:00"); // 10 h
  });

  it("arrondit les secondes fractionnaires", () => {
    expect(formatDuration(74.6)).toBe("01:15");
    expect(formatDuration(0.4)).toBe("00:00");
  });

  it("traite les valeurs négatives ou non finies comme 0", () => {
    expect(formatDuration(-10)).toBe("00:00");
    expect(formatDuration(Number.NaN)).toBe("00:00");
    expect(formatDuration(Number.POSITIVE_INFINITY)).toBe("00:00");
  });
});
