// TestGridPanel : grille de test matière (calibration puissance × vitesse).
// Grave une matrice de carrés : colonnes = puissance, lignes = vitesse, valeurs
// gravées en bordure. On repère le meilleur carré et on note ses réglages.
// (Les tests bidir / min-power / focus ont été retirés de l'UI : endpoints
// backend conservés.) Auto-contenu : prépare via l'API, lance via onRun.

import { useState, type ChangeEvent } from "react";

import { gcodeUrl, prepareTestGrid } from "../api/client";
import type { TestGridPrepared, TestGridSpec } from "../types";

// Réglages par défaut (miroir des défauts backend TestGridSpec).
const DEFAULT_SPEC: TestGridSpec = {
  power_min: 10,
  power_max: 90,
  power_steps: 5,
  speed_min: 1000,
  speed_max: 4000,
  speed_steps: 4,
  cell_mm: 8,
  gap_mm: 3,
  origin_x: 18,
  origin_y: 10,
  line_interval_mm: 0.12,
  overscan_mm: 5,
  laser_mode: "M4",
  passes: 1,
  s_max: 1000,
  labels: true,
  return_home: true,
};

export interface TestGridPanelProps {
  connected: boolean;
  running: boolean;
  /** Lance un gcode préparé (avec homing) via la machine. */
  onRun: (gcodeId: string) => void;
}

type NumKey = "power_min" | "power_max" | "power_steps" | "speed_min" | "speed_max" | "speed_steps";

export function TestGridPanel({ connected, running, onRun }: TestGridPanelProps) {
  const [spec, setSpec] = useState<TestGridSpec>(DEFAULT_SPEC);
  const [prepared, setPrepared] = useState<TestGridPrepared | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const num =
    (key: NumKey) =>
    (e: ChangeEvent<HTMLInputElement>): void => {
      const v = Number(e.target.value);
      if (Number.isFinite(v)) {
        setSpec((s) => ({ ...s, [key]: v }));
        setPrepared(null); // toute modification invalide la préparation
      }
    };

  const prepare = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    try {
      setPrepared(await prepareTestGrid(spec));
    } catch (e) {
      setPrepared(null);
      setError(e instanceof Error ? e.message : "Préparation impossible");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2">
      <p className="text-xs font-medium text-slate-300">Test matière (grille P × V)</p>
      <p className="text-[11px] text-slate-500">
        Grave une matrice de carrés étiquetés : colonnes = puissance, lignes = vitesse. Repère le
        meilleur carré et reporte ses valeurs.
      </p>
      <div className="grid grid-cols-3 gap-2">
        <Field label="P min %" value={spec.power_min} onChange={num("power_min")} />
        <Field label="P max %" value={spec.power_max} onChange={num("power_max")} />
        <Field label="Colonnes" value={spec.power_steps} onChange={num("power_steps")} />
        <Field label="V min" value={spec.speed_min} onChange={num("speed_min")} />
        <Field label="V max" value={spec.speed_max} onChange={num("speed_max")} />
        <Field label="Lignes" value={spec.speed_steps} onChange={num("speed_steps")} />
      </div>
      {error && <p className="text-xs text-red-300">{error}</p>}
      <div className="flex gap-2">
        <button
          type="button"
          onClick={prepare}
          disabled={busy}
          className="flex-1 rounded bg-slate-700 px-2 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-600 disabled:opacity-40"
        >
          {busy ? "Préparation…" : "Préparer la grille"}
        </button>
        <button
          type="button"
          onClick={() => prepared && onRun(prepared.gcode_id)}
          disabled={!prepared || !connected || running}
          title={connected ? "Graver la grille (homing inclus)" : "Connecte la machine d'abord"}
          className="flex-1 rounded bg-emerald-700 px-2 py-1.5 text-xs font-semibold text-white hover:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Graver
        </button>
      </div>
      {prepared && (
        <p className="text-[11px] text-slate-400">
          ≈ {Math.round(prepared.est_time_s / 60)} min · P: {prepared.powers.join("/")} % · V:{" "}
          {prepared.speeds.join("/")} mm/min ·{" "}
          <a href={gcodeUrl(prepared.gcode_id)} className="text-cyan-400 underline" download>
            .nc
          </a>
          {prepared.warnings.map((w) => (
            <span key={w} className="block text-amber-300">
              ⚠ {w}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

export default TestGridPanel;

function Field({
  label,
  value,
  onChange,
}: {
  label: string;
  value: number;
  onChange: (e: ChangeEvent<HTMLInputElement>) => void;
}) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-slate-400">
      {label}
      <input
        type="number"
        value={value}
        onChange={onChange}
        className="rounded border border-slate-600 bg-slate-900/60 px-2 py-1 text-sm text-slate-100"
      />
    </label>
  );
}
