// Tests vitest pour lib/easyModes.ts : catalogue des modes faciles et application aux éléments.

import { describe, it, expect } from "vitest";
import { EASY_MODES, applyEasyModeToLayer } from "../lib/easyModes";

describe("EASY_MODES", () => {
  it("contient 4 modes aux identifiants uniques", () => {
    expect(EASY_MODES).toHaveLength(4);
    const ids = EASY_MODES.map((m) => m.id);
    expect(new Set(ids).size).toBe(4);
    expect(ids).toEqual(["led-plaque", "led-trait", "led-lithophane", "peint-au-dos"]);
  });

  it("définit des étapes et les presets attendus pour chaque mode", () => {
    for (const mode of EASY_MODES) {
      expect(mode.steps.length).toBeGreaterThan(0);
      expect(mode.presetId.length).toBeGreaterThan(0);
    }

    const litho = EASY_MODES.find((m) => m.id === "led-lithophane");
    expect(litho?.presetId).toBe("led-lithophane-opal");
    expect(litho?.mirror).toBe(false);
    expect(litho?.engraveMode).toBe("lithophane");
    expect(litho?.reliefLevels).toBe(8);
  });
});

describe("applyEasyModeToLayer", () => {
  it("ne modifie pas l'objet d'origine et renvoie une copie", () => {
    const mode = EASY_MODES.find((m) => m.id === "led-plaque")!;
    const original = {
      id: "layer-1",
      name: "motif.png",
      op: "cut",
      engrave_mode: "relief",
      relief_levels: 5,
    };
    const snapshot = { ...original };

    const result = applyEasyModeToLayer(original, mode);

    expect(result).not.toBe(original);
    expect(original).toEqual(snapshot);
    expect(result.id).toBe("layer-1");
    expect(result.name).toBe("motif.png");
  });

  it("force op à engrave et applique engrave_mode sans écraser relief_levels si non défini", () => {
    const traceMode = EASY_MODES.find((m) => m.id === "led-trait")!;
    const layer = {
      id: "layer-2",
      op: "engrave_cut",
      engrave_mode: "normal",
      relief_levels: 6,
    };

    const updated = applyEasyModeToLayer(layer, traceMode);

    expect(updated.op).toBe("engrave");
    expect(updated.engrave_mode).toBe("trace");
    expect(updated.relief_levels).toBe(6);
  });

  it("applique le mode lithophane et les couches de relief", () => {
    const lithoMode = EASY_MODES.find((m) => m.id === "led-lithophane")!;
    const layer = {
      id: "layer-3",
      op: "cut",
      engrave_mode: "normal",
      relief_levels: 4,
    };

    const updated = applyEasyModeToLayer(layer, lithoMode);

    expect(updated.op).toBe("engrave");
    expect(updated.engrave_mode).toBe("lithophane");
    expect(updated.relief_levels).toBe(8);
  });
});
