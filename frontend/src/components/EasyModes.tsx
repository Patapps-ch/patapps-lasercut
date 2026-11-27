// EasyModes : panneau des modes faciles (LED et rétroéclairage) avec check-list guidée.

import { useEffect, useMemo, useState } from "react";
import { EASY_MODES } from "../lib/easyModes";
import type { EasyModeId } from "../lib/easyModes";

export interface EasyModesProps {
  active: EasyModeId | null;
  onApply: (id: EasyModeId) => void;
  onExit: () => void;
  hasElements: boolean;
}

export function EasyModes({ active, onApply, onExit, hasElements }: EasyModesProps) {
  const [open, setOpen] = useState(active === null);
  const [checkedSteps, setCheckedSteps] = useState<Record<number, boolean>>({});

  useEffect(() => {
    setOpen(active === null);
    setCheckedSteps({});
  }, [active]);

  const activeMode = useMemo(
    () => (active ? EASY_MODES.find((m) => m.id === active) ?? null : null),
    [active],
  );

  const toggleStep = (index: number) => {
    setCheckedSteps((prev) => ({ ...prev, [index]: !prev[index] }));
  };

  return (
    <div className="flex flex-col gap-2">
      {activeMode && (
        <section className="flex flex-col gap-2.5 rounded-lg border border-amber-500/70 bg-amber-500/10 p-3 text-xs text-amber-100">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-amber-200">
              {activeMode.icon} Mode facile : {activeMode.title}
            </h2>
            <button
              type="button"
              onClick={onExit}
              className="rounded border border-amber-400/60 bg-amber-950/50 px-2 py-1 text-[11px] font-medium text-amber-100 transition hover:bg-amber-900/60"
            >
              Quitter le mode facile
            </button>
          </div>

          {!hasElements && (
            <p className="rounded border border-amber-400/50 bg-amber-950/40 px-2.5 py-1.5 text-xs font-medium text-amber-200">
              Importe maintenant ton image, ton SVG ou ton DXF (étape 1).
            </p>
          )}

          <ol className="flex flex-col gap-1.5">
            {activeMode.steps.map((step, index) => {
              const checked = Boolean(checkedSteps[index]);
              return (
                <li key={index}>
                  <label className="flex cursor-pointer items-start gap-2 leading-snug">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleStep(index)}
                      className="mt-0.5 accent-amber-400"
                    />
                    <span className={checked ? "text-amber-200/60 line-through" : "text-amber-50"}>
                      <span className="font-semibold text-amber-300">{index + 1}.</span> {step}
                    </span>
                  </label>
                </li>
              );
            })}
          </ol>

          <p className="text-[11px] text-amber-200/90">
            Tous tes éléments sont gravés avec ces réglages
          </p>
        </section>
      )}

      <section className="rounded-lg border border-slate-700 bg-slate-800/50">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-sm font-semibold text-slate-200 transition hover:text-white"
        >
          <span>✨ Modes faciles : LED et rétroéclairage</span>
          <span className="text-xs text-slate-400">{open ? "▾" : "▸"}</span>
        </button>

        {open && (
          <div className="flex flex-col gap-2.5 px-3 pb-3">
            <p className="text-xs leading-snug text-slate-400">
              Un clic règle le matériau, le miroir et le mode de gravure ; suis ensuite la liste.
            </p>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {EASY_MODES.map((mode) => {
                const isSelected = mode.id === active;
                return (
                  <article
                    key={mode.id}
                    className={[
                      "flex flex-col justify-between gap-2 rounded-md border p-2.5",
                      isSelected
                        ? "border-amber-500/70 bg-amber-500/10"
                        : "border-slate-700 bg-slate-900/60",
                    ].join(" ")}
                  >
                    <div className="flex flex-col gap-1">
                      <h3 className="flex items-start gap-1.5 text-xs font-semibold leading-tight text-slate-100">
                        <span aria-hidden="true">{mode.icon}</span>
                        <span>{mode.title}</span>
                      </h3>
                      <p className="text-[11px] leading-snug text-slate-300">{mode.summary}</p>
                      <p className="text-[10px] leading-snug text-slate-400">{mode.material}</p>
                    </div>

                    <button
                      type="button"
                      onClick={() => onApply(mode.id)}
                      className={[
                        "w-full rounded px-2 py-1 text-xs font-semibold transition",
                        isSelected
                          ? "bg-amber-500 text-slate-950 hover:bg-amber-400"
                          : "bg-cyan-600 text-white hover:bg-cyan-500",
                      ].join(" ")}
                    >
                      Utiliser
                    </button>
                  </article>
                );
              })}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export default EasyModes;
