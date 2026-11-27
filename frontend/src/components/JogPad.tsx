// JogPad : pavé de déplacement manuel X/Y, choix du pas (0.1/1/10 mm),
// vitesse (feed) réglable, boutons Home ($H) et "Définir origine"
// (G10 L20 P1 X0 Y0). Cf. ARCHITECTURE.md §10 et §5.

import { useState } from "react";

export interface JogPadProps {
  /** Vrai si la machine est connectée (sinon contrôles désactivés). */
  connected: boolean;
  /** Déplacement relatif : dx/dy en mm, feed en mm/min ($J=G91). */
  onJog: (dx: number, dy: number, feed: number) => void;
  /** Lance le homing ($H). */
  onHome: () => void;
  /** Définit l'origine de travail à la position courante. */
  onSetOrigin: () => void;
  /** Optionnel : annule un jog en cours (0x85). */
  onJogCancel?: () => void;
}

// Pas de déplacement disponibles (mm).
const STEPS_MM = [0.1, 1, 10] as const;

export function JogPad({
  connected,
  onJog,
  onHome,
  onSetOrigin,
  onJogCancel,
}: JogPadProps) {
  // Pas et vitesse de jog, gérés localement (état d'UI).
  const [step, setStep] = useState<number>(1);
  const [feed, setFeed] = useState<number>(2000);

  const jog = (dx: number, dy: number) => onJog(dx * step, dy * step, feed);

  // Style commun des boutons de direction.
  const dirBtn =
    "flex h-11 items-center justify-center rounded-md border border-slate-600 bg-slate-700/50 text-slate-100 transition hover:bg-slate-600 disabled:cursor-not-allowed disabled:opacity-40";

  return (
    <section className="rounded-lg border border-slate-700 bg-slate-800/60 p-3">
      <h2 className="mb-3 text-sm font-semibold text-slate-200">
        Déplacement manuel
      </h2>

      {/* Croix directionnelle : Y+ en haut, Y- en bas, X-/X+ sur les côtés. */}
      <div className="mx-auto grid w-44 grid-cols-3 gap-1.5">
        <span />
        <button
          type="button"
          disabled={!connected}
          onClick={() => jog(0, 1)}
          className={dirBtn}
          aria-label="Déplacer Y plus"
          title={`Y +${step} mm`}
        >
          ▲
        </button>
        <span />

        <button
          type="button"
          disabled={!connected}
          onClick={() => jog(-1, 0)}
          className={dirBtn}
          aria-label="Déplacer X moins"
          title={`X -${step} mm`}
        >
          ◀
        </button>
        {/* Centre : ramène l'outil à l'origine de travail (X0 Y0). */}
        <button
          type="button"
          disabled={!connected}
          onClick={onSetOrigin}
          className="flex h-11 items-center justify-center rounded-md border border-sky-600 bg-sky-600/20 text-[11px] font-semibold leading-tight text-sky-200 transition hover:bg-sky-600/30 disabled:cursor-not-allowed disabled:opacity-40"
          title="Définir l'origine de travail à la position actuelle"
        >
          Origine
        </button>
        <button
          type="button"
          disabled={!connected}
          onClick={() => jog(1, 0)}
          className={dirBtn}
          aria-label="Déplacer X plus"
          title={`X +${step} mm`}
        >
          ▶
        </button>

        <span />
        <button
          type="button"
          disabled={!connected}
          onClick={() => jog(0, -1)}
          className={dirBtn}
          aria-label="Déplacer Y moins"
          title={`Y -${step} mm`}
        >
          ▼
        </button>
        <span />
      </div>

      {/* Sélecteur de pas (0.1 / 1 / 10 mm). */}
      <div className="mt-4">
        <label className="mb-1 block text-xs text-slate-400">Pas (mm)</label>
        <div className="flex gap-2">
          {STEPS_MM.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setStep(s)}
              className={`flex-1 rounded-md border px-2 py-1.5 text-xs font-medium transition ${
                step === s
                  ? "border-sky-500 bg-sky-600/30 text-sky-200"
                  : "border-slate-600 bg-slate-700/40 text-slate-300 hover:bg-slate-700"
              }`}
            >
              {s}
            </button>
          ))}
        </div>
      </div>

      {/* Vitesse de déplacement (feed) réglable. */}
      <div className="mt-3">
        <label className="mb-1 block text-xs text-slate-400">
          Vitesse : <span className="font-mono text-slate-200">{feed}</span> mm/min
        </label>
        <input
          type="range"
          min={100}
          max={6000}
          step={100}
          value={feed}
          onChange={(e) => setFeed(Number.parseInt(e.target.value, 10))}
          className="w-full accent-sky-500"
        />
      </div>

      {/* Actions globales : Home et Définir origine. */}
      <div className="mt-4 grid grid-cols-2 gap-2">
        <button
          type="button"
          disabled={!connected}
          onClick={onHome}
          className="rounded-md border border-violet-600 bg-violet-600/20 px-3 py-2 text-sm font-semibold text-violet-200 transition hover:bg-violet-600/30 disabled:cursor-not-allowed disabled:opacity-40"
          title="Référencement machine ($H)"
        >
          Home ($H)
        </button>
        <button
          type="button"
          disabled={!connected}
          onClick={onSetOrigin}
          className="rounded-md border border-sky-600 bg-sky-600/20 px-3 py-2 text-sm font-semibold text-sky-200 transition hover:bg-sky-600/30 disabled:cursor-not-allowed disabled:opacity-40"
          title="Définir l'origine de travail ici"
        >
          Définir origine
        </button>
      </div>

      {/* Annulation d'un jog en cours (optionnel). */}
      {onJogCancel && (
        <button
          type="button"
          disabled={!connected}
          onClick={onJogCancel}
          className="mt-2 w-full rounded-md border border-slate-600 bg-slate-700/40 px-3 py-1.5 text-xs font-medium text-slate-300 transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
          title="Annuler le déplacement manuel en cours"
        >
          Annuler le déplacement
        </button>
      )}
    </section>
  );
}

export default JogPad;
