// DepthControl : curseur profondeur gravure↔coupe + valeurs résultantes
// (ARCHITECTURE.md §10).
//
// Composant CONTRÔLÉ : le parent (App) détient le type d'opération, le niveau de
// profondeur (0..100) et les `EngraveParams` déjà calculés (via lib/depth à
// partir du preset sélectionné). Ce composant affiche le sélecteur d'opération
// (gravure / découpe), le curseur de profondeur et TOUJOURS les valeurs
// résultantes (puissance % / vitesse / passes). AUCUN appel réseau ici.

import { useCallback } from "react";
import type { EngraveOpts, EngraveParams, LaserMode, MaterialPreset } from "../types";

export interface DepthControlProps {
  /** Niveau de profondeur courant (0..100). 50 = reproduit le preset. */
  level: number;
  /** Remonte un changement de niveau de profondeur. */
  onLevelChange: (level: number) => void;
  /** Paramètres de gravure résultants (calculés par le parent). */
  params: EngraveParams;
  /** Preset matériau sélectionné (null = aucun, valeurs neutres). */
  preset: MaterialPreset | null;
  /** Réglages fidélité/rendu (mode laser, overscan auto, compensation bidir). */
  opts: EngraveOpts;
  /** Remonte un changement des réglages fidélité. */
  onOptsChange: (opts: EngraveOpts) => void;
}

const LASER_MODE_OPTIONS: { value: LaserMode; label: string }[] = [
  { value: "auto", label: "Auto (M4 trait / M3 gris)" },
  { value: "M4", label: "M4 : puissance dynamique" },
  { value: "M3", label: "M3 : puissance constante" },
];

export function DepthControl({
  level,
  onLevelChange,
  params,
  preset,
  opts,
  onOptsChange,
}: DepthControlProps) {
  const handleDepth = useCallback(
    (v: number) => onLevelChange(Math.round(v)),
    [onLevelChange],
  );

  const patchOpts = useCallback(
    (p: Partial<EngraveOpts>) => onOptsChange({ ...opts, ...p }),
    [opts, onOptsChange],
  );

  return (
    <section className="flex flex-col gap-3 rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <h2 className="text-sm font-semibold text-slate-200">Gravure : profondeur</h2>

      {!preset && (
        <p className="text-xs text-slate-500">
          Aucun matériau sélectionné : valeurs de gravure par défaut.
        </p>
      )}

      {/* Curseur gravure légère ↔ découpe */}
      <div className="flex flex-col gap-1">
        <div className="flex justify-between text-xs text-slate-400">
          <span>Gravure légère</span>
          <span>Gravure profonde</span>
          <span>Découpe</span>
        </div>
        <input
          type="range"
          min={0}
          max={100}
          step={1}
          value={level}
          className="accent-amber-500"
          onChange={(e) => handleDepth(Number(e.target.value))}
        />
        <div className="text-center font-mono text-xs text-slate-400">
          Niveau {level} / 100
        </div>
      </div>

      {/* Valeurs résultantes (toujours affichées) */}
      <dl className="grid grid-cols-3 gap-2 rounded border border-slate-700 bg-slate-900/60 p-2 text-center">
        <Result label="Puissance" value={`${params.power} %`} />
        <Result label="Vitesse" value={`${params.speed}`} unit="mm/min" />
        <Result label="Passes" value={`${params.passes}`} />
      </dl>

      {/* Fidélité / rendu : mode laser, overscan auto, compensation bidir. */}
      <details className="rounded border border-slate-700 bg-slate-900/40 p-2">
        <summary className="cursor-pointer text-xs font-medium text-slate-300">
          Fidélité / rendu (avancé)
        </summary>
        <div className="mt-2 flex flex-col gap-2">
          <label className="flex flex-col gap-1 text-xs text-slate-300">
            Mode laser
            <select
              className="rounded border border-slate-600 bg-slate-900 px-2 py-1 text-sm text-slate-100"
              value={opts.laser_mode}
              onChange={(e) => patchOpts({ laser_mode: e.target.value as LaserMode })}
            >
              {LASER_MODE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </label>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              className="h-3.5 w-3.5 accent-cyan-500"
              checked={opts.bidirectional}
              onChange={(e) => patchOpts({ bidirectional: e.target.checked })}
            />
            Balayage aller-retour (bidirectionnel)
          </label>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              className="h-3.5 w-3.5 accent-cyan-500"
              checked={opts.auto_overscan}
              onChange={(e) => patchOpts({ auto_overscan: e.target.checked })}
            />
            Overscan auto (depuis l'accélération)
            <span className="text-slate-500">anti sur-brûlure des bords</span>
          </label>

          {opts.auto_overscan ? (
            <label className="flex items-center justify-between gap-2 text-xs text-slate-300">
              <span>Accélération machine</span>
              <span className="flex items-center gap-1">
                <input
                  type="number"
                  min={50}
                  step={50}
                  value={opts.accel_mm_s2}
                  onChange={(e) => patchOpts({ accel_mm_s2: Number(e.target.value) || 300 })}
                  className="w-20 rounded border border-slate-600 bg-slate-900 px-2 py-1 text-right font-mono text-slate-100"
                />
                <span className="text-slate-500">mm/s²</span>
              </span>
            </label>
          ) : (
            <label className="flex items-center justify-between gap-2 text-xs text-slate-300">
              <span>Overscan manuel</span>
              <span className="flex items-center gap-1">
                <input
                  type="number"
                  min={0}
                  step={0.5}
                  value={opts.overscan_mm}
                  onChange={(e) => patchOpts({ overscan_mm: Math.max(0, Number(e.target.value) || 0) })}
                  className="w-20 rounded border border-slate-600 bg-slate-900 px-2 py-1 text-right font-mono text-slate-100"
                />
                <span className="text-slate-500">mm</span>
              </span>
            </label>
          )}

          <label className="flex items-center justify-between gap-2 text-xs text-slate-300">
            <span>Décalage bidir</span>
            <span className="flex items-center gap-1">
              <input
                type="number"
                step={0.01}
                value={opts.bidir_offset_mm}
                onChange={(e) => patchOpts({ bidir_offset_mm: Number(e.target.value) || 0 })}
                className="w-20 rounded border border-slate-600 bg-slate-900 px-2 py-1 text-right font-mono text-slate-100"
              />
              <span className="text-slate-500">mm</span>
            </span>
          </label>
          <p className="text-[11px] text-slate-500">
            Le décalage bidir corrige le dédoublement des bords. Trouve sa valeur
            avec le « Test décalage bidir » (panneau Test matière) et reporte-la ici.
          </p>

          <label className="flex items-center justify-between gap-2 text-xs text-slate-300">
            <span>Saut du blanc ≥</span>
            <span className="flex items-center gap-1">
              <input
                type="number"
                min={0}
                step={0.5}
                value={opts.skip_white_mm}
                onChange={(e) => patchOpts({ skip_white_mm: Math.max(0, Number(e.target.value) || 0) })}
                className="w-20 rounded border border-slate-600 bg-slate-900 px-2 py-1 text-right font-mono text-slate-100"
              />
              <span className="text-slate-500">mm</span>
            </span>
          </label>
          <p className="text-[11px] text-slate-500">
            Les plages blanches plus larges que ce seuil sont franchies en rapide
            (gain de temps) ; les plus petites en continu (moins de saccades).
          </p>
        </div>
      </details>
    </section>
  );
}

export default DepthControl;

// --- Sous-composant : valeur résultante étiquetée --------------------------

function Result({
  label,
  value,
  unit,
}: {
  label: string;
  value: string;
  unit?: string;
}) {
  return (
    <div className="flex flex-col">
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className="font-mono text-sm text-amber-300">
        {value}
        {unit && <span className="ml-1 text-xs text-slate-500">{unit}</span>}
      </dd>
    </div>
  );
}
