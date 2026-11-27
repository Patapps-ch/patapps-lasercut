// lib/presetsIo.ts : export et import JSON des presets matériaux personnels.

import type { LaserMode, MaterialOp, MaterialPreset } from "../types";

export const PRESETS_EXPORT_FORMAT = "pixiforge-presets";
export const PRESETS_EXPORT_VERSION = 1;
const CUSTOM_ID_PREFIX = "custom_";

export interface PresetsExportBundle {
  format: typeof PRESETS_EXPORT_FORMAT;
  version: typeof PRESETS_EXPORT_VERSION;
  exported_at: string;
  presets: MaterialPreset[];
}

export interface ParsePresetsResult {
  presets: MaterialPreset[];
  errors: string[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function isLaserMode(value: unknown): value is LaserMode {
  return value === "M4" || value === "M3" || value === "auto";
}

function validateOp(rawOp: unknown, opIndex: number): { op: MaterialOp | null; error: string | null } {
  const opLabel = `opération #${opIndex + 1}`;
  if (!isRecord(rawOp)) {
    return { op: null, error: `${opLabel} invalide` };
  }

  const kind = rawOp.kind;
  if (kind !== "engrave" && kind !== "cut") {
    return { op: null, error: `${opLabel} : type invalide (attendu "engrave" ou "cut")` };
  }

  const power = rawOp.power;
  if (typeof power !== "number" || !Number.isInteger(power) || power < 0 || power > 100) {
    return { op: null, error: `${opLabel} : puissance invalide (nombre entier de 0 à 100)` };
  }

  const speed = rawOp.speed;
  if (typeof speed !== "number" || !Number.isInteger(speed) || speed < 1 || speed > 30000) {
    return { op: null, error: `${opLabel} : vitesse invalide (nombre entier de 1 à 30000)` };
  }

  const passes = rawOp.passes;
  if (
    typeof passes !== "number" ||
    !Number.isFinite(passes) ||
    !Number.isInteger(passes) ||
    passes < 1 ||
    passes > 50
  ) {
    return { op: null, error: `${opLabel} : nombre de passes hors limites (1..50)` };
  }

  const rawInterval = rawOp.line_interval_mm;
  if (
    rawInterval !== undefined &&
    (typeof rawInterval !== "number" || !Number.isFinite(rawInterval) || rawInterval < 0.02 || rawInterval > 2)
  ) {
    return { op: null, error: `${opLabel} : intervalle de ligne hors limites (0,02 à 2 mm)` };
  }
  const lineInterval = typeof rawInterval === "number" ? rawInterval : 0.1;

  const laserMode: LaserMode = isLaserMode(rawOp.laser_mode)
    ? rawOp.laser_mode
    : kind === "cut"
      ? "M3"
      : "auto";

  const airAssist = typeof rawOp.air_assist === "boolean" ? rawOp.air_assist : false;
  const notes = typeof rawOp.notes === "string" ? rawOp.notes : "";

  return {
    op: {
      kind,
      power,
      speed,
      passes,
      line_interval_mm: lineInterval,
      laser_mode: laserMode,
      air_assist: airAssist,
      notes,
    },
    error: null,
  };
}

/**
 * Exporte uniquement les presets personnels (`builtin === false`) en JSON indenté.
 */
export function exportPresets(presets: MaterialPreset[]): string {
  const customPresets = presets.filter((preset) => preset.builtin === false);
  const bundle: PresetsExportBundle = {
    format: PRESETS_EXPORT_FORMAT,
    version: PRESETS_EXPORT_VERSION,
    exported_at: new Date().toISOString(),
    presets: customPresets,
  };
  return JSON.stringify(bundle, null, 2);
}

/**
 * Analyse et valide un fichier JSON de presets (format bundle pixiforge-presets
 * ou simple tableau de presets). Force `builtin: false` et préfixe les ids par
 * `custom_` si nécessaire pour ne jamais écraser un preset intégré.
 */
export function parsePresetsFile(text: string): ParsePresetsResult {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (err) {
    const detail = err instanceof Error && err.message ? err.message : "JSON invalide";
    return {
      presets: [],
      errors: [`Fichier illisible : ${detail}`],
    };
  }

  let rawItems: unknown[];
  if (Array.isArray(parsed)) {
    rawItems = parsed;
  } else if (isRecord(parsed)) {
    if (parsed.format !== undefined && parsed.format !== PRESETS_EXPORT_FORMAT) {
      return {
        presets: [],
        errors: [`Fichier illisible : format non reconnu (${String(parsed.format)}).`],
      };
    }
    if (parsed.version !== undefined && parsed.version !== PRESETS_EXPORT_VERSION) {
      return {
        presets: [],
        errors: [`Fichier illisible : version non prise en charge (${String(parsed.version)}).`],
      };
    }
    if (!Array.isArray(parsed.presets)) {
      return {
        presets: [],
        errors: ["Fichier illisible : champ « presets » absent ou invalide."],
      };
    }
    rawItems = parsed.presets;
  } else {
    return {
      presets: [],
      errors: ["Fichier illisible : objet ou tableau JSON attendu."],
    };
  }

  const validPresets: MaterialPreset[] = [];
  const errors: string[] = [];

  for (let i = 0; i < rawItems.length; i += 1) {
    const item = rawItems[i];
    if (!isRecord(item)) {
      errors.push(`Preset #${i + 1} : objet invalide.`);
      continue;
    }

    const rawName = typeof item.name === "string" ? item.name.trim() : "";
    const label = rawName ? `Preset « ${rawName} »` : `Preset #${i + 1}`;
    const issues: string[] = [];

    const rawId = typeof item.id === "string" ? item.id.trim() : "";
    if (!rawId) {
      issues.push("identifiant manquant");
    }

    if (!rawName) {
      issues.push("nom manquant");
    }

    const rawCategory = typeof item.category === "string" ? item.category.trim() : "";
    if (!rawCategory) {
      issues.push("catégorie manquante");
    }

    const validOps: MaterialOp[] = [];
    if (!Array.isArray(item.ops) || item.ops.length === 0) {
      issues.push("au moins une opération requise");
    } else {
      for (let j = 0; j < item.ops.length; j += 1) {
        const { op, error } = validateOp(item.ops[j], j);
        if (error) {
          issues.push(error);
        } else if (op) {
          validOps.push(op);
        }
      }
    }

    if (issues.length > 0) {
      errors.push(`${label} : ${issues.join(" ; ")}.`);
      continue;
    }

    const safeId = rawId.startsWith(CUSTOM_ID_PREFIX) ? rawId : `${CUSTOM_ID_PREFIX}${rawId}`;
    const thickness =
      typeof item.thickness_mm === "number" && Number.isFinite(item.thickness_mm)
        ? item.thickness_mm
        : null;
    const safety = typeof item.safety === "string" ? item.safety : "";

    validPresets.push({
      id: safeId,
      name: rawName,
      category: rawCategory,
      thickness_mm: thickness,
      ops: validOps,
      safety,
      builtin: false,
    });
  }

  return { presets: validPresets, errors };
}
