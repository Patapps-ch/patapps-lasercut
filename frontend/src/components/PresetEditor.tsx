// PresetEditor : formulaire (modale) de création / modification d'un preset
// matériau CUSTOM. Toujours au moins une opération de gravure ; une découpe
// optionnelle. Auto-contenu : construit un MaterialPreset et le remonte via
// onSave (le parent appelle l'API). Aucun appel réseau ici.

import { useState } from "react";
import type { LaserMode, MaterialOp, MaterialPreset } from "../types";

const LASER_MODES: { v: LaserMode; label: string }[] = [
  { v: "auto", label: "Auto (M4 trait / M3 gris)" },
  { v: "M4", label: "M4 : dynamique" },
  { v: "M3", label: "M3 : constant" },
];

function genPresetId(): string {
  return typeof crypto !== "undefined" && crypto.randomUUID
    ? `custom_${crypto.randomUUID()}`
    : `custom_${Date.now()}_${Math.round(Math.random() * 1e6)}`;
}

export interface PresetEditorProps {
  /** Valeurs initiales (null = formulaire vide). */
  initial: MaterialPreset | null;
  /** true = modification d'un custom existant (conserve l'id) ; false = création. */
  isEdit: boolean;
  /** Catégories existantes (pour l'autocomplétion). */
  categories: string[];
  onSave: (preset: MaterialPreset) => void;
  onCancel: () => void;
}

export function PresetEditor({ initial, isEdit, categories, onSave, onCancel }: PresetEditorProps) {
  const eng0 = initial?.ops.find((o) => o.kind === "engrave");
  const cut0 = initial?.ops.find((o) => o.kind === "cut");

  const [name, setName] = useState(initial?.name ?? "");
  const [category, setCategory] = useState(initial?.category ?? "Perso");
  const [thickness, setThickness] = useState(initial?.thickness_mm != null ? String(initial.thickness_mm) : "");
  // Gravure (toujours présente).
  const [ePower, setEPower] = useState(eng0?.power ?? 100);
  const [eSpeed, setESpeed] = useState(eng0?.speed ?? 3000);
  const [ePasses, setEPasses] = useState(eng0?.passes ?? 1);
  const [eInterval, setEInterval] = useState(eng0?.line_interval_mm ?? 0.1);
  const [eMode, setEMode] = useState<LaserMode>(eng0?.laser_mode ?? "auto");
  // Découpe (optionnelle).
  const [includeCut, setIncludeCut] = useState(!!cut0);
  const [cPower, setCPower] = useState(cut0?.power ?? 100);
  const [cSpeed, setCSpeed] = useState(cut0?.speed ?? 350);
  const [cPasses, setCPasses] = useState(cut0?.passes ?? 3);
  const [cMode, setCMode] = useState<LaserMode>(cut0?.laser_mode ?? "M3");
  const [safety, setSafety] = useState(initial?.safety ?? "");

  const save = (): void => {
    const ops: MaterialOp[] = [
      {
        kind: "engrave",
        power: ePower,
        speed: eSpeed,
        passes: ePasses,
        line_interval_mm: eInterval,
        laser_mode: eMode,
        air_assist: false,
        notes: "",
      },
    ];
    if (includeCut) {
      ops.push({
        kind: "cut",
        power: cPower,
        speed: cSpeed,
        passes: cPasses,
        line_interval_mm: 0.1,
        laser_mode: cMode,
        air_assist: false,
        notes: "",
      });
    }
    const th = thickness.trim() === "" ? null : Number(thickness);
    onSave({
      id: isEdit && initial ? initial.id : genPresetId(),
      name: name.trim() || "Sans nom",
      category: category.trim() || "Perso",
      thickness_mm: th != null && Number.isFinite(th) ? th : null,
      ops,
      safety: safety.trim(),
      builtin: false,
    });
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      onClick={onCancel}
    >
      <div
        className="max-h-[90vh] w-full max-w-md overflow-y-auto rounded-lg border border-slate-600 bg-slate-800 p-4"
        onClick={(e) => e.stopPropagation()}
      >
        <h3 className="mb-3 text-sm font-semibold text-slate-100">
          {isEdit ? "Modifier le preset" : "Nouveau preset"}
        </h3>

        <div className="space-y-2">
          <Field label="Nom">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Ex : Contreplaqué 3 mm perso"
              className="w-full rounded border border-slate-600 bg-slate-900 px-2 py-1 text-sm text-slate-100"
            />
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Catégorie">
              <input
                value={category}
                list="preset-categories"
                onChange={(e) => setCategory(e.target.value)}
                className="w-full rounded border border-slate-600 bg-slate-900 px-2 py-1 text-sm text-slate-100"
              />
              <datalist id="preset-categories">
                {categories.map((c) => (
                  <option key={c} value={c} />
                ))}
              </datalist>
            </Field>
            <Field label="Épaisseur mm (option.)">
              <input
                type="number"
                step="0.1"
                value={thickness}
                onChange={(e) => setThickness(e.target.value)}
                className="w-full rounded border border-slate-600 bg-slate-900 px-2 py-1 text-sm text-slate-100"
              />
            </Field>
          </div>

          {/* Gravure */}
          <fieldset className="rounded border border-emerald-700/40 bg-emerald-950/15 p-2">
            <legend className="px-1 text-xs font-semibold text-emerald-200">🔥 Gravure</legend>
            <div className="grid grid-cols-2 gap-2">
              <NumField label="Puissance %" value={ePower} onChange={setEPower} />
              <NumField label="Vitesse mm/min" value={eSpeed} onChange={setESpeed} />
              <NumField label="Passes" value={ePasses} onChange={setEPasses} />
              <NumField label="Intervalle mm" value={eInterval} step={0.01} onChange={setEInterval} />
            </div>
            <ModeSelect label="Mode laser" value={eMode} onChange={setEMode} />
          </fieldset>

          {/* Découpe (optionnelle) */}
          <fieldset className="rounded border border-orange-700/40 bg-orange-950/15 p-2">
            <legend className="px-1 text-xs font-semibold text-orange-200">
              <label className="flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={includeCut}
                  onChange={(e) => setIncludeCut(e.target.checked)}
                  className="h-3.5 w-3.5 accent-orange-500"
                />
                ✂ Découpe (optionnelle)
              </label>
            </legend>
            {includeCut && (
              <>
                <div className="grid grid-cols-2 gap-2">
                  <NumField label="Puissance %" value={cPower} onChange={setCPower} />
                  <NumField label="Vitesse mm/min" value={cSpeed} onChange={setCSpeed} />
                  <NumField label="Passes" value={cPasses} onChange={setCPasses} />
                </div>
                <ModeSelect label="Mode laser" value={cMode} onChange={setCMode} />
              </>
            )}
          </fieldset>

          <Field label="Sécurité / notes (option.)">
            <textarea
              value={safety}
              rows={2}
              onChange={(e) => setSafety(e.target.value)}
              placeholder="Ex : fumées toxiques, non coupable, air assist recommandé…"
              className="w-full resize-y rounded border border-slate-600 bg-slate-900 px-2 py-1 text-sm text-slate-100"
            />
          </Field>
        </div>

        <div className="mt-3 flex gap-2">
          <button
            type="button"
            disabled={!name.trim()}
            onClick={save}
            className="flex-1 rounded bg-cyan-600 px-3 py-2 text-sm font-semibold text-white hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Enregistrer
          </button>
          <button
            type="button"
            onClick={onCancel}
            className="flex-1 rounded bg-gray-700 px-3 py-2 text-sm text-white hover:bg-gray-600"
          >
            Annuler
          </button>
        </div>
      </div>
    </div>
  );
}

export default PresetEditor;

// --- Sous-composants ---------------------------------------------------------
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-slate-400">
      {label}
      {children}
    </label>
  );
}

function NumField({
  label,
  value,
  onChange,
  step = 1,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
  step?: number;
}) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-slate-400">
      {label}
      <input
        type="number"
        step={step}
        value={value}
        onChange={(e) => {
          const v = Number(e.target.value);
          if (Number.isFinite(v)) onChange(v);
        }}
        className="rounded border border-slate-600 bg-slate-900 px-2 py-1 text-sm text-slate-100"
      />
    </label>
  );
}

function ModeSelect({
  label,
  value,
  onChange,
}: {
  label: string;
  value: LaserMode;
  onChange: (v: LaserMode) => void;
}) {
  return (
    <label className="mt-1 flex items-center justify-between gap-2 text-xs text-slate-400">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as LaserMode)}
        className="rounded border border-slate-600 bg-slate-900 px-1.5 py-1 text-slate-100"
      >
        {LASER_MODES.map((m) => (
          <option key={m.v} value={m.v}>
            {m.label}
          </option>
        ))}
      </select>
    </label>
  );
}
