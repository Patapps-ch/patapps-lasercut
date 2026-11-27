// ToolsPanel : outils avancés repliés par défaut (étape 3) : découpe de la
// plaque 100×100 (gabarit) et grille de test matière. Regroupe les fonctions
// utiles mais rares pour ne pas encombrer le flux principal.

import { useState } from "react";
import type { CutParams } from "../types";
import { TestGridPanel } from "./TestGridPanel";

export interface ToolsPanelProps {
  connected: boolean;
  running: boolean;
  /** Réglages de découpe courants (affichés dans la confirmation zone 100×100). */
  cut: CutParams;
  /** Découpe directe d'un carré 100×100 absolu (homing puis coupe). */
  onCutZone: () => void;
  /** Lance un gcode préparé (grille de test) via la machine. */
  onRun: (gcodeId: string) => void;
}

export function ToolsPanel({ connected, running, cut, onCutZone, onRun }: ToolsPanelProps) {
  const [zoneConfirm, setZoneConfirm] = useState(false);

  return (
    <div className="flex flex-col gap-3">
      {/* Découpe de la plaque : carré 100×100 mm absolu (préparer une plaque support). */}
      <div className="space-y-1.5">
        <p className="text-xs font-medium text-slate-300">Découper une plaque 100×100</p>
        {!zoneConfirm ? (
          <button
            type="button"
            onClick={() => setZoneConfirm(true)}
            disabled={!connected || running}
            className="w-full rounded-md border border-red-600 bg-red-600/20 px-2 py-1.5 text-xs font-semibold text-red-200 transition hover:bg-red-600/30 disabled:cursor-not-allowed disabled:opacity-40"
            title={connected ? "Référencement puis découpe d'un carré 100×100 mm" : "Connecte la machine d'abord"}
          >
            ✂️ Découper la zone 100×100 (homing inclus)
          </button>
        ) : (
          <div className="space-y-1.5">
            <p className="text-xs text-amber-200">
              Référencement ($H) puis découpe d'un carré <b>100×100 mm absolu</b> à{" "}
              <b>{cut.power}%</b> / {cut.speed} mm/min / {cut.passes} passe(s). Matière inflammable
              : lunettes + surveillance.
            </p>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => {
                  setZoneConfirm(false);
                  onCutZone();
                }}
                className="flex-1 rounded bg-emerald-700 px-2 py-1.5 text-xs font-semibold text-white hover:bg-emerald-600"
              >
                Confirmer
              </button>
              <button
                type="button"
                onClick={() => setZoneConfirm(false)}
                className="flex-1 rounded bg-gray-700 px-2 py-1.5 text-xs text-white hover:bg-gray-600"
              >
                Annuler
              </button>
            </div>
          </div>
        )}
      </div>

      <div className="border-t border-slate-700 pt-2">
        <TestGridPanel connected={connected} running={running} onRun={onRun} />
      </div>
    </div>
  );
}

export default ToolsPanel;
