// RefImageControl : image de RÉFÉRENCE (calque d'alignement). Sert UNIQUEMENT à
// aider à ajuster la coupe/le placement sur l'aperçu : elle n'est jamais gravée
// ni découpée (elle n'entre pas dans le job). Composant contrôlé (état chez App).

import { useRef, useState } from "react";
import type { RefImage } from "../types";
import { MmInput } from "./MmInput";

export interface RefImageControlProps {
  /** Image de référence courante, ou null. */
  refImage: RefImage | null;
  /** Fichier choisi (le parent lit le data URL + calcule la taille initiale). */
  onSelect: (file: File) => void;
  /** Remonte un changement (opacité, taille, position…). */
  onChange: (ref: RefImage) => void;
  /** Retire la référence. */
  onRemove: () => void;
  /** Machine connectée (active le repère gravé). */
  connected: boolean;
  /** Job en cours (désactive le repère gravé). */
  running: boolean;
  /** Grave LÉGÈREMENT le contour de la référence (gabarit) à la puissance donnée. */
  onMarkContour: (power: number) => void;
}

export function RefImageControl({
  refImage,
  onSelect,
  onChange,
  onRemove,
  connected,
  running,
  onMarkContour,
}: RefImageControlProps) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [markPower, setMarkPower] = useState(12);
  const [markConfirm, setMarkConfirm] = useState(false);
  const r = refImage;

  const pick = (e: React.ChangeEvent<HTMLInputElement>): void => {
    const f = e.target.files?.[0];
    if (f) onSelect(f);
    e.currentTarget.value = ""; // permet de re-sélectionner le même fichier
  };

  return (
    <section className="flex flex-col gap-3 rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <h2 className="text-sm font-semibold text-slate-200">Image de référence</h2>
      <p className="text-xs text-slate-500">
        Calque pour aligner ta coupe. <b className="text-slate-400">Jamais gravée ni découpée</b> -
        repère visuel uniquement.
      </p>

      <input
        ref={fileRef}
        type="file"
        accept="image/png,image/jpeg"
        className="hidden"
        onChange={pick}
      />

      {!r ? (
        <button
          type="button"
          onClick={() => fileRef.current?.click()}
          className="rounded bg-sky-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-sky-600"
        >
          Importer une référence…
        </button>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <img
              src={r.dataUrl}
              alt="référence"
              className="h-12 w-12 rounded border border-slate-600 bg-white/80 object-contain"
            />
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              className="rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
            >
              Remplacer
            </button>
            <button
              type="button"
              onClick={onRemove}
              className="rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
            >
              Retirer
            </button>
          </div>

          <Slider
            label="Opacité"
            min={10}
            max={100}
            step={5}
            value={Math.round(r.opacity * 100)}
            onChange={(v) => onChange({ ...r, opacity: v / 100 })}
            format={(v) => `${v} %`}
          />
          <div className="grid grid-cols-2 gap-2">
            <MmInput label="Largeur" value={r.width_mm} onChange={(v) => onChange({ ...r, width_mm: v })} min={1} max={100} />
            <MmInput label="Hauteur" value={r.height_mm} onChange={(v) => onChange({ ...r, height_mm: v })} min={1} max={100} />
            <MmInput label="Position X" value={r.x_mm} onChange={(v) => onChange({ ...r, x_mm: v })} min={0} max={100} />
            <MmInput label="Position Y" value={r.y_mm} onChange={(v) => onChange({ ...r, y_mm: v })} min={0} max={100} />
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => onChange({ ...r, x_mm: 0, y_mm: 0, width_mm: 100, height_mm: 100 })}
              className="flex-1 rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
            >
              Remplir la zone
            </button>
            <button
              type="button"
              onClick={() =>
                onChange({
                  ...r,
                  x_mm: Math.round((100 - r.width_mm) / 2 * 10) / 10,
                  y_mm: Math.round((100 - r.height_mm) / 2 * 10) / 10,
                })
              }
              className="flex-1 rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
            >
              Centrer
            </button>
          </div>

          <p className="text-[11px] text-slate-500">
            Glisse la <span className="text-sky-400">poignée bleue</span> (coin) sur l'aperçu pour
            la déplacer.
          </p>

          {/* Repère gravé : trace LÉGÈREMENT le contour de la référence (gabarit). */}
          <div className="space-y-1.5 rounded-md border border-emerald-700/40 bg-emerald-950/20 p-2">
            <Slider
              label="Puissance repère %"
              min={1}
              max={100}
              step={1}
              value={markPower}
              onChange={(v) => setMarkPower(Math.round(v))}
              format={(v) => `${Math.round(v)} %`}
            />
            {!markConfirm ? (
              <button
                type="button"
                onClick={() => setMarkConfirm(true)}
                disabled={!connected || running}
                className="w-full rounded-md border border-emerald-600 bg-emerald-600/20 px-2 py-1.5 text-xs font-semibold text-emerald-200 transition hover:bg-emerald-600/30 disabled:cursor-not-allowed disabled:opacity-40"
                title={connected ? "Tracer le contour de la référence en repère léger" : "Connecte la machine d'abord"}
              >
                ✏️ Graver le contour (repère léger)
              </button>
            ) : (
              <div className="space-y-1.5">
                <p className="text-xs text-amber-200">
                  Référencement ($H) puis tracé LÉGER du contour à <b>{markPower}%</b> (1 passe, M3)
                  sur le carton. Tu placeras l'objet sur le tracé ensuite. Carton inflammable :
                  surveille.
                </p>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setMarkConfirm(false);
                      onMarkContour(markPower);
                    }}
                    className="flex-1 rounded bg-emerald-700 px-3 py-1.5 text-sm font-semibold text-white hover:bg-emerald-600"
                  >
                    Confirmer
                  </button>
                  <button
                    type="button"
                    onClick={() => setMarkConfirm(false)}
                    className="flex-1 rounded bg-gray-700 px-3 py-1.5 text-sm text-white hover:bg-gray-600"
                  >
                    Annuler
                  </button>
                </div>
              </div>
            )}
            <p className="text-[11px] text-slate-500">
              Trace le contour de la référence très légèrement = gabarit de placement. Teste la
              puissance sur une chute.
            </p>
          </div>
        </>
      )}
    </section>
  );
}

export default RefImageControl;

// --- Sous-composant : curseur étiqueté -------------------------------------
interface SliderProps {
  label: string;
  min: number;
  max: number;
  step: number;
  value: number;
  onChange: (v: number) => void;
  format: (v: number) => string;
}

function Slider({ label, min, max, step, value, onChange, format }: SliderProps) {
  return (
    <label className="flex flex-col gap-1 text-sm text-slate-300">
      <span className="flex items-center justify-between">
        <span>{label}</span>
        <span className="font-mono text-xs text-slate-400">{format(value)}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        className="accent-sky-500"
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </label>
  );
}
