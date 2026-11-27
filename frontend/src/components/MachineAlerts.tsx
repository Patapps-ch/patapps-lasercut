// MachineAlerts : messages de la machine (erreurs, alarmes, avis) affichés en
// surimpression. Indispensable : la console GRBL est repliée, et un « gravure
// stoppée » ou « liaison perdue » ne doit JAMAIS passer inaperçu.
//   - erreur / alarme : restent jusqu'à fermeture manuelle ;
//   - avis : disparaissent seuls après quelques secondes.

import { useEffect } from "react";
import type { MachineAlert } from "../hooks/useMachine";

const NOTICE_TTL_MS = 8000;

const STYLE: Record<MachineAlert["level"], { box: string; icon: string; label: string }> = {
  error: { box: "border-red-500 bg-red-950/95 text-red-100", icon: "⛔", label: "Erreur" },
  alarm: { box: "border-orange-500 bg-orange-950/95 text-orange-100", icon: "🚨", label: "Alarme" },
  notice: { box: "border-sky-600 bg-slate-900/95 text-slate-100", icon: "ℹ️", label: "Info" },
};

export interface MachineAlertsProps {
  alerts: MachineAlert[];
  onDismiss: (id: number) => void;
}

export function MachineAlerts({ alerts, onDismiss }: MachineAlertsProps) {
  // Les simples avis s'effacent tout seuls ; erreurs et alarmes restent.
  useEffect(() => {
    const timers = alerts
      .filter((a) => a.level === "notice")
      .map((a) => {
        const left = Math.max(0, NOTICE_TTL_MS - (Date.now() - a.ts));
        return setTimeout(() => onDismiss(a.id), left);
      });
    return () => timers.forEach(clearTimeout);
  }, [alerts, onDismiss]);

  if (alerts.length === 0) return null;
  return (
    <div
      className="fixed right-4 top-4 z-50 flex w-[min(26rem,calc(100vw-2rem))] flex-col gap-2"
      role="alert"
      aria-live="assertive"
    >
      {alerts.map((a) => {
        const s = STYLE[a.level];
        return (
          <div key={a.id} className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-sm shadow-lg ${s.box}`}>
            <span aria-hidden="true">{s.icon}</span>
            <div className="flex-1">
              <div className="text-xs font-semibold uppercase tracking-wide opacity-80">{s.label}</div>
              <div className="leading-snug">{a.message}</div>
            </div>
            <button
              type="button"
              onClick={() => onDismiss(a.id)}
              className="rounded px-1.5 text-base leading-none opacity-70 hover:bg-white/10 hover:opacity-100"
              aria-label="Fermer le message"
            >
              ✕
            </button>
          </div>
        );
      })}
    </div>
  );
}
