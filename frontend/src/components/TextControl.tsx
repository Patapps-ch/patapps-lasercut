// TextControl : texte gravé personnalisé (nom, date, message). Composant contrôlé.
// Le texte est gravé (rendu côté backend via Pillow) ; l'aperçu canvas le montre
// à sa position. Vide = aucun texte gravé.

import type { ChangeEvent } from "react";
import type { Placement, TextSpec } from "../types";

export interface TextControlProps {
  text: TextSpec;
  onTextChange: (text: TextSpec) => void;
  placement: Placement;
}

type NumericTextKey = "x_mm" | "y_mm" | "height_mm";

export function TextControl({ text, onTextChange, placement }: TextControlProps) {
  const num =
    (key: NumericTextKey) =>
    (e: ChangeEvent<HTMLInputElement>): void => {
      const v = Number(e.target.value);
      if (Number.isFinite(v)) onTextChange({ ...text, [key]: v });
    };

  // Place le texte en bas-gauche du dessin (2 mm de marge).
  const placeBottom = (): void =>
    onTextChange({ ...text, x_mm: placement.x_mm + 2, y_mm: placement.y_mm + 2 });

  return (
    <section className="flex flex-col gap-2 rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <h2 className="text-sm font-semibold text-slate-200">Texte gravé</h2>

      <textarea
        value={text.text}
        placeholder="Nom, date, message… (gravé)"
        rows={2}
        onChange={(e) => onTextChange({ ...text, text: e.target.value })}
        className="w-full resize-y rounded border border-slate-600 bg-slate-900/60 px-2 py-1 text-sm text-slate-100"
      />

      {text.text.trim() !== "" && (
        <>
          <div className="grid grid-cols-3 gap-2">
            <Field label="Hauteur mm" value={text.height_mm} step="0.5" onChange={num("height_mm")} />
            <Field label="X mm" value={text.x_mm} step="1" onChange={num("x_mm")} />
            <Field label="Y mm" value={text.y_mm} step="1" onChange={num("y_mm")} />
          </div>
          <div className="flex items-center justify-between">
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={text.bold}
                onChange={(e) => onTextChange({ ...text, bold: e.target.checked })}
                className="h-3.5 w-3.5 accent-amber-500"
              />
              Gras
            </label>
            <button
              type="button"
              onClick={placeBottom}
              className="rounded border border-slate-600 bg-slate-700/40 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
            >
              Placer en bas du dessin
            </button>
          </div>
          <p className="text-xs text-slate-500">
            Hauteur ≥ 3 mm conseillée pour rester lisible. Le texte est gravé (pas découpé).
          </p>
        </>
      )}
    </section>
  );
}

export default TextControl;

interface FieldProps {
  label: string;
  value: number;
  onChange: (e: ChangeEvent<HTMLInputElement>) => void;
  step?: string;
}

function Field({ label, value, onChange, step }: FieldProps) {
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
