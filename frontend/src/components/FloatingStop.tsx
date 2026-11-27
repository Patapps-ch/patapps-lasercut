// FloatingStop : boutons STOP et ARRÊT D'URGENCE flottants, visibles en
// permanence pendant que la machine travaille (job, homing, cadrage, jog).
// Sur mobile ou après défilement, les commandes du panneau « Lancer » peuvent
// être hors écran : l'arrêt doit TOUJOURS rester à portée de doigt.

export interface FloatingStopProps {
  visible: boolean;
  onStop: () => void;
  onEstop: () => void;
}

export function FloatingStop({ visible, onStop, onEstop }: FloatingStopProps) {
  if (!visible) return null;
  return (
    <div className="fixed bottom-4 right-4 z-50 flex gap-2 rounded-xl border border-red-700/60 bg-black/80 p-2 shadow-2xl backdrop-blur">
      <button
        type="button"
        onClick={onStop}
        className="rounded-lg border border-slate-500 bg-slate-700 px-4 py-3 text-sm font-bold text-white hover:bg-slate-600"
      >
        ■ Stop
      </button>
      <button
        type="button"
        onClick={onEstop}
        className="rounded-lg bg-red-600 px-4 py-3 text-sm font-extrabold tracking-wide text-white shadow-lg ring-2 ring-red-400 hover:bg-red-500"
      >
        ⛔ ARRÊT D'URGENCE
      </button>
    </div>
  );
}
