// Tests vitest pour lib/presetsIo.ts : export et import des presets personnels.

import { describe, it, expect } from "vitest";
import {
  PRESETS_EXPORT_FORMAT,
  PRESETS_EXPORT_VERSION,
  exportPresets,
  parsePresetsFile,
} from "../lib/presetsIo";
import type { MaterialPreset } from "../types";

const BUILTIN_PRESET: MaterialPreset = {
  id: "plywood_3mm",
  name: "Contreplaqué 3 mm",
  category: "Bois",
  thickness_mm: 3,
  ops: [
    {
      kind: "engrave",
      power: 80,
      speed: 3000,
      passes: 1,
      line_interval_mm: 0.1,
      laser_mode: "auto",
      air_assist: false,
      notes: "",
    },
  ],
  safety: "",
  builtin: true,
};

const CUSTOM_PRESET: MaterialPreset = {
  id: "custom_noyer_4mm",
  name: "Noyer 4 mm perso",
  category: "Bois",
  thickness_mm: 4,
  ops: [
    {
      kind: "engrave",
      power: 75,
      speed: 2800,
      passes: 1,
      line_interval_mm: 0.08,
      laser_mode: "M4",
      air_assist: false,
      notes: "Gravure fine",
    },
    {
      kind: "cut",
      power: 100,
      speed: 320,
      passes: 4,
      line_interval_mm: 0.1,
      laser_mode: "M3",
      air_assist: true,
      notes: "",
    },
  ],
  safety: "Ventiler correctement",
  builtin: false,
};

describe("presetsIo", () => {
  it("effectue un aller-retour exportPresets -> parsePresetsFile", () => {
    const json = exportPresets([CUSTOM_PRESET]);
    const raw = JSON.parse(json) as {
      format: string;
      version: number;
      exported_at: string;
      presets: MaterialPreset[];
    };

    expect(raw.format).toBe(PRESETS_EXPORT_FORMAT);
    expect(raw.version).toBe(PRESETS_EXPORT_VERSION);
    expect(Number.isNaN(Date.parse(raw.exported_at))).toBe(false);
    expect(raw.presets).toHaveLength(1);

    const parsed = parsePresetsFile(json);
    expect(parsed.errors).toEqual([]);
    expect(parsed.presets).toEqual([CUSTOM_PRESET]);
  });

  it("n'exporte pas les presets intégrés (builtin === true)", () => {
    const json = exportPresets([BUILTIN_PRESET, CUSTOM_PRESET]);
    const raw = JSON.parse(json) as { presets: MaterialPreset[] };

    expect(raw.presets).toHaveLength(1);
    expect(raw.presets[0].id).toBe(CUSTOM_PRESET.id);

    const onlyBuiltinJson = exportPresets([BUILTIN_PRESET]);
    const onlyBuiltinRaw = JSON.parse(onlyBuiltinJson) as { presets: MaterialPreset[] };
    expect(onlyBuiltinRaw.presets).toEqual([]);
  });

  it("accepte un simple tableau de presets en entrée", () => {
    const json = JSON.stringify([CUSTOM_PRESET]);
    const result = parsePresetsFile(json);

    expect(result.errors).toEqual([]);
    expect(result.presets).toEqual([CUSTOM_PRESET]);
  });

  it("préfixe par custom_ un identifiant non préfixé et force builtin à false", () => {
    const json = JSON.stringify([
      {
        ...BUILTIN_PRESET,
        id: "plywood_3mm",
        builtin: true,
      },
    ]);

    const result = parsePresetsFile(json);
    expect(result.errors).toEqual([]);
    expect(result.presets).toHaveLength(1);
    expect(result.presets[0].id).toBe("custom_plywood_3mm");
    expect(result.presets[0].builtin).toBe(false);
  });

  it("signale les presets invalides dans errors et conserve les presets valides", () => {
    const json = JSON.stringify([
      CUSTOM_PRESET,
      {
        id: "custom_puissance_ko",
        name: "Puissance trop forte",
        category: "Bois",
        ops: [{ kind: "engrave", power: 150, speed: 3000, passes: 1 }],
      },
      {
        id: "",
        name: "",
        category: "Cuir",
        ops: [{ kind: "engrave", power: 50, speed: 2000, passes: 1 }],
      },
      {
        id: "custom_ops_ko",
        name: "Op invalide",
        category: "Acrylique",
        ops: [{ kind: "engrave_cut", power: 50, speed: 0, passes: 60 }],
      },
      "pas-un-objet",
    ]);

    const result = parsePresetsFile(json);
    expect(result.presets).toEqual([CUSTOM_PRESET]);
    expect(result.errors).toHaveLength(4);
    expect(result.errors[0]).toContain("Puissance trop forte");
    expect(result.errors[1]).toContain("#3");
    expect(result.errors[2]).toContain("Op invalide");
    expect(result.errors[3]).toContain("#5");
  });

  it("renvoie une erreur 'Fichier illisible : ...' pour un JSON cassé ou inattendu", () => {
    const broken = parsePresetsFile("{json cassé");
    expect(broken.presets).toEqual([]);
    expect(broken.errors).toHaveLength(1);
    expect(broken.errors[0]).toMatch(/^Fichier illisible : /);

    const wrongRoot = parsePresetsFile("42");
    expect(wrongRoot.presets).toEqual([]);
    expect(wrongRoot.errors).toHaveLength(1);
    expect(wrongRoot.errors[0]).toMatch(/^Fichier illisible : /);

    const wrongFormat = parsePresetsFile(
      JSON.stringify({ format: "autre-format", version: 1, presets: [] }),
    );
    expect(wrongFormat.presets).toEqual([]);
    expect(wrongFormat.errors).toHaveLength(1);
    expect(wrongFormat.errors[0]).toMatch(/^Fichier illisible : /);
  });
});
