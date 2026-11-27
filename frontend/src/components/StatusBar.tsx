// StatusBar : état GRBL colorisé, positions MPos/WPos et indicateur "homed"
// (ARCHITECTURE.md §10). Composant purement présentatif (lecture seule).

import type { MachineState, MachineStatus } from "../types";

export interface StatusBarProps {
  /** État machine courant (event "state"). */
  status: MachineStatus;
}

// Libellés FR des états GRBL.
const STATE_LABELS: Record<MachineState, string> = {
  Disconnected: "Déconnecté",
  Idle: "Prêt",
  Run: "En cours",
  Hold: "En pause",
  Jog: "Déplacement",
  Alarm: "Alarme",
  Home: "Homing",
  Door: "Porte",
  Check: "Vérification",
  Sleep: "Veille",
};

// Couleur (texte + fond) associée à chaque état.
const STATE_CLASSES: Record<MachineState, string> = {
  Disconnected: "bg-slate-700 text-slate-300",
  Idle: "bg-green-600/30 text-green-300",
  Run: "bg-sky-600/30 text-sky-300",
  Hold: "bg-amber-600/30 text-amber-300",
  Jog: "bg-indigo-600/30 text-indigo-300",
  Alarm: "bg-red-600/40 text-red-200",
  Home: "bg-violet-600/30 text-violet-300",
  Door: "bg-amber-600/30 text-amber-300",
  Check: "bg-teal-600/30 text-teal-300",
  Sleep: "bg-slate-600/40 text-slate-300",
};

// Formate une coordonnée mm sur 3 décimales (signe inclus).
function fmt(v: number): string {
  return v.toFixed(3);
}

export function StatusBar({ status }: StatusBarProps) {
  const { state, mpos, wpos, homed } = status;

  return (
    <section className="rounded-lg border border-slate-700 bg-slate-800/60 p-3">
      <div className="flex items-center justify-between gap-2">
        {/* Pastille d'état colorée. */}
        <span
          className={`rounded-md px-2.5 py-1 text-xs font-bold uppercase tracking-wide ${STATE_CLASSES[state]}`}
        >
          {STATE_LABELS[state]}
        </span>

        {/* Indicateur de homing effectué cette session. */}
        <span
          className={`flex items-center gap-1.5 text-xs ${
            homed ? "text-green-400" : "text-slate-500"
          }`}
          title={
            homed
              ? "Origine machine établie ($H effectué)"
              : "Homing non effectué : requis avant gravure"
          }
        >
          <span
            className={`inline-block h-2 w-2 rounded-full ${
              homed ? "bg-green-500" : "bg-slate-600"
            }`}
            aria-hidden="true"
          />
          {homed ? "Référencé" : "Non référencé"}
        </span>
      </div>

      {/* Positions machine (MPos) et travail (WPos), en mm. */}
      <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
        <div className="rounded-md bg-slate-900/60 p-2">
          <dt className="mb-1 text-slate-400">MPos (machine)</dt>
          <dd className="font-mono text-slate-200">
            X {fmt(mpos[0])} · Y {fmt(mpos[1])}
          </dd>
        </div>
        <div className="rounded-md bg-slate-900/60 p-2">
          <dt className="mb-1 text-slate-400">WPos (travail)</dt>
          <dd className="font-mono text-slate-200">
            X {fmt(wpos[0])} · Y {fmt(wpos[1])}
          </dd>
        </div>
      </dl>

      {/* Feed et puissance (S) courants. */}
      <div className="mt-2 flex justify-between text-xs text-slate-400">
        <span>
          Vitesse :{" "}
          <span className="font-mono text-slate-200">
            {Math.round(status.feed)} mm/min
          </span>
        </span>
        <span>
          S :{" "}
          <span className="font-mono text-slate-200">
            {Math.round(status.spindle)}
          </span>
        </span>
      </div>
    </section>
  );
}

export default StatusBar;
