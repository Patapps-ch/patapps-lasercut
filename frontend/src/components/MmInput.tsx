// MmInput : champ numérique en millimètres, précision au centième (affichage .00).
//
// Affiche toujours 2 décimales quand le champ n'est PAS en édition ; pendant la
// saisie, laisse taper librement (pas de reformatage à chaque frappe). Remonte la
// valeur clampée à [min, max] à chaque changement valide et au blur.

import { useState } from "react";

export interface MmInputProps {
  label: string;
  value: number;
  onChange: (v: number) => void;
  min?: number;
  max?: number;
  step?: number;
}

export function MmInput({ label, value, onChange, min = 0, max = 100, step = 0.01 }: MmInputProps) {
  const [focused, setFocused] = useState(false);
  const [text, setText] = useState("");

  const clampN = (v: number): number => Math.min(max, Math.max(min, v));

  return (
    <label className="flex flex-col gap-0.5 text-xs text-slate-400">
      {label}
      <input
        type="number"
        step={step}
        min={min}
        max={max}
        value={focused ? text : value.toFixed(2)}
        onFocus={() => {
          setFocused(true);
          setText(value.toFixed(2));
        }}
        onChange={(e) => {
          const raw = e.target.value;
          setText(raw);
          if (raw !== "" && Number.isFinite(Number(raw))) onChange(clampN(Number(raw)));
        }}
        onBlur={() => {
          setFocused(false);
          const v = Number(text);
          if (text !== "" && Number.isFinite(v)) onChange(clampN(v));
        }}
        className="rounded border border-slate-600 bg-slate-900/60 px-2 py-1 text-sm text-slate-100"
      />
    </label>
  );
}

export default MmInput;
