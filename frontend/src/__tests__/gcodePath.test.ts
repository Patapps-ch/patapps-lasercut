// Tests vitest pour lib/gcodePath.ts : parseur G-code GRBL pour simulation du tracé.

import { describe, it, expect } from "vitest";
import { parseGcode } from "../lib/gcodePath";

describe("parseGcode", () => {
  it("parse un carré de 4 G1 à S500 après M4 S0 + un G0", () => {
    const gcode = [
      "G90",
      "G21",
      "G0 X10 Y20",
      "M4 S0",
      "G1 X30 S500 F1000",
      "G1 Y40",
      "G1 X10",
      "G1 Y20",
      "M5",
    ].join("\n");

    const res = parseGcode(gcode);
    const burns = res.segments.filter((seg) => seg.burn);
    const travels = res.segments.filter((seg) => !seg.burn);

    expect(res.segments).toHaveLength(5);
    expect(burns).toHaveLength(4);
    expect(travels).toHaveLength(1);
    expect(res.burnMm).toBeCloseTo(80, 6);
    expect(res.travelMm).toBeCloseTo(Math.hypot(10, 20), 6);
    expect(res.bbox).toEqual([10, 20, 30, 40]);
    expect(res.sMax).toBe(500);
  });

  it("M5 coupe le laser : un G1 après M5 n'est pas une brûlure", () => {
    const gcode = [
      "M3 S400",
      "G1 X10",
      "M5",
      "G1 X25",
    ].join("\n");

    const res = parseGcode(gcode);

    expect(res.segments).toHaveLength(2);
    expect(res.segments[0].burn).toBe(true);
    expect(res.segments[0].s).toBe(400);
    expect(res.segments[1].burn).toBe(false);
    expect(res.segments[1].s).toBe(0);
    expect(res.burnMm).toBeCloseTo(10, 6);
    expect(res.travelMm).toBeCloseTo(15, 6);
    expect(res.bbox).toEqual([0, 0, 10, 0]);
  });

  it("gère le mouvement modal : G1 X10 S300 puis X20 est une brûlure", () => {
    const gcode = [
      "M4 S0",
      "G1 X10 S300",
      "X20",
    ].join("\n");

    const res = parseGcode(gcode);

    expect(res.segments).toHaveLength(2);
    expect(res.segments[0]).toEqual({ x0: 0, y0: 0, x1: 10, y1: 0, burn: true, s: 300 });
    expect(res.segments[1]).toEqual({ x0: 10, y0: 0, x1: 20, y1: 0, burn: true, s: 300 });
    expect(res.burnMm).toBeCloseTo(20, 6);
    expect(res.travelMm).toBe(0);
    expect(res.bbox).toEqual([0, 0, 20, 0]);
  });

  it("ignore les commentaires, lignes vides et lignes $, et gère G91 relatif puis retour G90", () => {
    const gcode = [
      "",
      "   ",
      "; commentaire complet",
      "(commentaire parenthèses)",
      "$H",
      "$J=G91 X50 F1000",
      "g0 x10 y10 ; déplacement initial",
      "m4 s250",
      "G91",
      "G1 X5 (avance relative X)",
      "Y15 ; avance relative Y",
      "G90",
      "G1 X10 Y10",
    ].join("\n");

    const res = parseGcode(gcode);

    expect(res.segments).toHaveLength(4);
    expect(res.segments[0]).toEqual({ x0: 0, y0: 0, x1: 10, y1: 10, burn: false, s: 0 });
    expect(res.segments[1]).toEqual({ x0: 10, y0: 10, x1: 15, y1: 10, burn: true, s: 250 });
    expect(res.segments[2]).toEqual({ x0: 15, y0: 10, x1: 15, y1: 25, burn: true, s: 250 });
    expect(res.segments[3]).toEqual({ x0: 15, y0: 25, x1: 10, y1: 10, burn: true, s: 250 });
    expect(res.burnMm).toBeCloseTo(5 + 15 + Math.hypot(5, 15), 6);
    expect(res.travelMm).toBeCloseTo(Math.hypot(10, 10), 6);
    expect(res.bbox).toEqual([10, 10, 15, 25]);
    expect(res.sMax).toBe(250);
  });

  it("ne crée pas de segment si la position ne change pas et traite G1 S0 comme déplacement", () => {
    const gcode = [
      "M4 S500",
      "G1 X0 Y0",
      "G1 X10 S0",
    ].join("\n");

    const res = parseGcode(gcode);

    expect(res.segments).toHaveLength(1);
    expect(res.segments[0].burn).toBe(false);
    expect(res.burnMm).toBe(0);
    expect(res.travelMm).toBeCloseTo(10, 6);
    expect(res.bbox).toBeNull();
  });
});
