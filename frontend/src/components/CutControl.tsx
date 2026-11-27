// CutControl : réglages de DÉCOUPE partagés par tous les éléments en mode
// « Découper » (étape 2). Affiché par App uniquement quand au moins un élément
// se découpe (ou qu'un œillet manuel est actif). Composant contrôlé, aucun
// appel réseau ici.

import type { ChangeEvent } from "react";
import type { CutParams, HoleKind, HoleSpec, MaterialPreset } from "../types";

export interface CutControlProps {
  cut: CutParams;
  onCutChange: (cut: CutParams) => void;
  hole: HoleSpec;
  onHoleChange: (hole: HoleSpec) => void;
  preset: MaterialPreset | null;
}

const HOLE_MODES: { value: HoleKind; label: string }[] = [
  { value: "none", label: "Aucun" },
  { value: "round", label: "Rond" },
  { value: "slot", label: "Fente" },
];

type NumericHoleKey =
  | "x_mm"
  | "y_mm"
  | "diameter_mm"
  | "slot_length_mm"
  | "slot_width_mm"
  | "angle_deg";

// Champs numériques éditables des CutParams (exclut laser_mode / shape).
type NumericCutKey =
  | "power"
  | "speed"
  | "passes"
  | "margin_mm"
  | "threshold"
  | "smoothing"
  | "tabs"
  | "tab_width_mm";

export function CutControl({ cut, onCutChange, hole, onHoleChange, preset }: CutControlProps) {
  const num =
    (key: NumericCutKey) =>
    (e: ChangeEvent<HTMLInputElement>): void => {
      const v = Number(e.target.value);
      onCutChange({ ...cut, [key]: Number.isFinite(v) ? v : cut[key] });
    };

  const holeNum =
    (key: NumericHoleKey) =>
    (e: ChangeEvent<HTMLInputElement>): void => {
      const v = Number(e.target.value);
      if (Number.isFinite(v)) onHoleChange({ ...hole, [key]: v });
    };

  // Reprend les valeurs de découpe du preset matériau sélectionné (op "cut").
  const presetCut = preset?.ops.find((o) => o.kind === "cut") ?? null;
  const applyPresetCut = (): void => {
    if (!presetCut) return;
    onCutChange({
      ...cut,
      power: presetCut.power,
      speed: presetCut.speed,
      passes: presetCut.passes,
      laser_mode: presetCut.laser_mode,
    });
  };

  return (
    <section className="flex flex-col gap-3 rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <h2 className="text-sm font-semibold text-slate-200">✂ Découpe</h2>
      <p className="text-[11px] text-slate-500">
        Réglages appliqués à <b className="text-slate-400">tous les éléments découpés</b> (contour
        orange sur l'aperçu).
      </p>

      <div className="grid grid-cols-2 gap-2">
        <CutField label="Puissance %" value={cut.power} onChange={num("power")} />
        <CutField label="Vitesse mm/min" value={cut.speed} onChange={num("speed")} />
        <CutField label="Passes" value={cut.passes} onChange={num("passes")} />
        <CutField label="Marge mm" value={cut.margin_mm} step="0.1" onChange={num("margin_mm")} />
      </div>

      {/* Ponts de maintien : la pièce reste attachée à la plaque (à couper au cutter). */}
      <div className="mt-2 rounded border border-slate-700 bg-slate-900/40 p-2">
        <div className="mb-1 text-xs font-semibold text-slate-300">🔗 Ponts de maintien</div>
        <div className="grid grid-cols-2 gap-2">
          <CutField label="Nombre (0 = aucun)" value={cut.tabs ?? 0} step="1" onChange={num("tabs")} />
          <CutField label="Largeur mm" value={cut.tab_width_mm ?? 1} step="0.1" onChange={num("tab_width_mm")} />
        </div>
        <label className="mt-2 flex items-center justify-between gap-2 text-xs text-slate-300">
          <span>Ponts sur</span>
          <select
            value={cut.tabs_target ?? "pieces"}
            onChange={(e) => onCutChange({ ...cut, tabs_target: e.target.value as "pieces" | "islands" })}
            className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 text-slate-100"
          >
            <option value="pieces">les pièces (elles restent dans la plaque)</option>
            <option value="islands">les îlots : pochoir (intérieur des lettres)</option>
          </select>
        </label>
        <p className="mt-1 text-[10px] text-slate-500">
          Pièces : petites attaches sur le contour extérieur, pour que la pièce ne tombe ni ne bouge pendant la
          découpe (on la libère ensuite au cutter) ; ses trous intérieurs tombent normalement. Pochoir : on garde la
          plaque et les lettres tombent ; ce sont alors les îlots (intérieur d'un « O », d'un « A ») qui sont retenus.
          Visibles dans « 👁 Voir le tracé ».
        </p>
      </div>

      {presetCut && (
        <button
          type="button"
          onClick={applyPresetCut}
          className="rounded border border-slate-600 bg-slate-700/40 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
        >
          Reprendre la découpe du preset ({presetCut.power} % / {presetCut.speed} mm/min /{" "}
          {presetCut.passes}×)
        </button>
      )}

      <p className="rounded border border-slate-700 bg-slate-800/40 px-2 py-1.5 text-[11px] text-slate-500">
        💡 L'<b className="text-orange-300">œillet d'accroche auto</b> se règle désormais <b>par
        élément</b> (dans son menu, quand il est découpé).
      </p>

      {/* Réglages fins (silhouette) + œillet manuel : repliés par défaut. */}
      <details className="text-xs text-slate-300">
        <summary className="cursor-pointer text-slate-400 hover:text-slate-200">
          Réglages avancés (silhouette, œillet manuel)
        </summary>
        <div className="mt-2 space-y-2">
          <div className="grid grid-cols-2 gap-2">
            <CutField label="Seuil silhouette" value={cut.threshold} onChange={num("threshold")} />
            <CutField label="Lissage (courbe)" value={cut.smoothing} onChange={num("smoothing")} />
          </div>
          <p className="text-[11px] text-slate-500">
            Lissage 0 = anguleux · 2 = courbe lisse (recommandé) · 3 = très arrondi.
          </p>

          {/* Œillet MANUEL : un trou unique placé à la main (rond ou fente). */}
          <p className="pt-1 text-xs font-medium text-slate-300">Œillet manuel (trou unique)</p>
          <div className="flex gap-1.5">
            {HOLE_MODES.map((h) => (
              <button
                key={h.value}
                type="button"
                onClick={() => onHoleChange({ ...hole, kind: h.value })}
                className={`flex-1 rounded-md border px-2 py-1 text-xs font-medium transition ${
                  hole.kind === h.value
                    ? "border-orange-500 bg-orange-600/25 text-orange-200"
                    : "border-slate-600 bg-slate-700/40 text-slate-300 hover:bg-slate-700"
                }`}
              >
                {h.label}
              </button>
            ))}
          </div>
          {hole.kind !== "none" && (
            <>
              <div className="grid grid-cols-3 gap-2">
                {hole.kind === "round" && (
                  <CutField label="Ø mm" value={hole.diameter_mm} step="0.5" onChange={holeNum("diameter_mm")} />
                )}
                {hole.kind === "slot" && (
                  <>
                    <CutField label="Long. mm" value={hole.slot_length_mm} step="0.5" onChange={holeNum("slot_length_mm")} />
                    <CutField label="Larg. mm" value={hole.slot_width_mm} step="0.5" onChange={holeNum("slot_width_mm")} />
                    <CutField label="Angle °" value={hole.angle_deg} step="15" onChange={holeNum("angle_deg")} />
                  </>
                )}
                <CutField label="Centre X" value={hole.x_mm} step="1" onChange={holeNum("x_mm")} />
                <CutField label="Centre Y" value={hole.y_mm} step="1" onChange={holeNum("y_mm")} />
              </div>
              <p className="text-[11px] text-slate-500">
                Glisse le point rouge sur l'aperçu pour le placer. Percé avant les contours ; garde
                ≥ 2 mm de matière jusqu'au bord.
              </p>
            </>
          )}
        </div>
      </details>
    </section>
  );
}

export default CutControl;

interface CutFieldProps {
  label: string;
  value: number;
  onChange: (e: ChangeEvent<HTMLInputElement>) => void;
  step?: string;
}

function CutField({ label, value, onChange, step }: CutFieldProps) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-slate-400">
      {label}
      <input
        type="number"
        value={value}
        step={step}
        onChange={onChange}
        className="rounded border border-slate-600 bg-slate-900/60 px-2 py-1 text-sm text-slate-100"
      />
    </label>
  );
}
