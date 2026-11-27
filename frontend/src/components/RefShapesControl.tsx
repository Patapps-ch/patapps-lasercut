// RefShapesControl : formes de RÉFÉRENCE (rectangle / rond) à taille exacte (mm).
// Repères géométriques visuels pour aligner/positionner. Purement locales : NON
// gravées (elles n'entrent pas dans le job). Composant contrôlé (état chez App).

import { useState } from "react";
import type { RefShape, RefShapeKind } from "../types";
import { MmInput } from "./MmInput";

export interface RefShapesControlProps {
  shapes: RefShape[];
  onAdd: (kind: RefShapeKind) => void;
  onUpdate: (id: string, patch: Partial<RefShape>) => void;
  onRemove: (id: string) => void;
  /** Machine connectée (active la gravure du repère). */
  connected: boolean;
  /** Job en cours (désactive la gravure). */
  running: boolean;
  /** Grave LÉGÈREMENT le contour d'une forme (gabarit) à la puissance donnée. */
  onMarkShape: (shape: RefShape, power: number) => void;
}

const round1 = (v: number): number => Math.round(v * 10) / 10;

export function RefShapesControl({
  shapes,
  onAdd,
  onUpdate,
  onRemove,
  connected,
  running,
  onMarkShape,
}: RefShapesControlProps) {
  const [markPower, setMarkPower] = useState(12);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  return (
    <section className="flex flex-col gap-3 rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <h2 className="text-sm font-semibold text-slate-200">Formes de référence</h2>
      <p className="text-[11px] text-slate-500">
        Repères géométriques pour aligner. <b className="text-slate-400">Non gravés</b> : à taille
        exacte (mm).
      </p>

      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => onAdd("rect")}
          className="flex-1 rounded border border-violet-600 bg-violet-600/15 px-2 py-1.5 text-xs font-semibold text-violet-200 hover:bg-violet-600/25"
        >
          ▭ + Rectangle
        </button>
        <button
          type="button"
          onClick={() => onAdd("circle")}
          className="flex-1 rounded border border-violet-600 bg-violet-600/15 px-2 py-1.5 text-xs font-semibold text-violet-200 hover:bg-violet-600/25"
        >
          ◯ + Rond
        </button>
      </div>

      {shapes.length > 0 && (
        <label className="flex flex-col gap-1 text-xs text-slate-300">
          <span className="flex items-center justify-between">
            <span>Puissance repère % (gravure)</span>
            <span className="font-mono text-slate-400">{markPower} %</span>
          </span>
          <input
            type="range"
            min={1}
            max={100}
            step={1}
            value={markPower}
            onChange={(e) => setMarkPower(Number(e.target.value))}
            className="accent-emerald-500"
          />
        </label>
      )}

      {shapes.length === 0 ? (
        <p className="text-[11px] text-slate-500">Aucune forme. Ajoute un rectangle ou un rond.</p>
      ) : (
        shapes.map((s) => (
          <div key={s.id} className="space-y-1.5 rounded border border-slate-700 bg-slate-900/40 p-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-violet-200">
                {s.kind === "rect" ? "▭ Rectangle" : "◯ Rond"}
              </span>
              <button
                type="button"
                onClick={() => onRemove(s.id)}
                title="Supprimer cette forme"
                className="rounded border border-slate-600 px-2 py-0.5 text-xs text-slate-300 hover:bg-red-700"
              >
                ✕
              </button>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {s.kind === "rect" ? (
                <>
                  <MmInput label="Largeur" value={s.width_mm} onChange={(v) => onUpdate(s.id, { width_mm: v })} min={1} max={100} />
                  <MmInput label="Hauteur" value={s.height_mm} onChange={(v) => onUpdate(s.id, { height_mm: v })} min={1} max={100} />
                </>
              ) : (
                <MmInput
                  label="Diamètre"
                  value={s.width_mm}
                  onChange={(v) => onUpdate(s.id, { width_mm: v, height_mm: v })}
                  min={1}
                  max={100}
                />
              )}
              <MmInput label="Position X" value={s.x_mm} onChange={(v) => onUpdate(s.id, { x_mm: v })} min={0} max={100} />
              <MmInput label="Position Y" value={s.y_mm} onChange={(v) => onUpdate(s.id, { y_mm: v })} min={0} max={100} />
            </div>
            <button
              type="button"
              onClick={() =>
                onUpdate(s.id, {
                  x_mm: round1((100 - s.width_mm) / 2),
                  y_mm: round1((100 - s.height_mm) / 2),
                })
              }
              className="w-full rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
            >
              Centrer
            </button>

            {/* Gravure du contour de la forme en repère léger (gabarit). */}
            {confirmId === s.id ? (
              <div className="space-y-1.5">
                <p className="text-[11px] text-amber-200">
                  Homing puis tracé LÉGER de cette forme à <b>{markPower}%</b> (1 passe, M3).
                  Surveille (matière inflammable).
                </p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setConfirmId(null);
                      onMarkShape(s, markPower);
                    }}
                    className="flex-1 rounded bg-emerald-700 px-2 py-1 text-xs font-semibold text-white hover:bg-emerald-600"
                  >
                    Confirmer
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmId(null)}
                    className="flex-1 rounded bg-gray-700 px-2 py-1 text-xs text-white hover:bg-gray-600"
                  >
                    Annuler
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmId(s.id)}
                disabled={!connected || running}
                className="w-full rounded border border-emerald-600 bg-emerald-600/20 px-2 py-1.5 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-600/30 disabled:cursor-not-allowed disabled:opacity-40"
                title={connected ? "Tracer cette forme en repère léger" : "Connecte la machine d'abord"}
              >
                ✏️ Graver (repère léger)
              </button>
            )}
          </div>
        ))
      )}
    </section>
  );
}

export default RefShapesControl;
