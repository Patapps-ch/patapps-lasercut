// JobControls : préparation et pilotage du job : Préparer, Lancer (demande la
// confirmation au parent), Cadrer, Pause, Reprendre, Stop, et le gros bouton
// ARRÊT D'URGENCE toujours visible. Inclut la barre de progression et l'ETA, le
// téléchargement du gcode et les options de lancement (homing / cadrage / puissance
// de cadrage). Composant CONTRÔLÉ : la modale de confirmation et l'état des
// options vivent chez le parent (App). Cf. ARCHITECTURE.md §5 et §10.

import { formatDuration } from "../lib/units";
import type { JobProgress, PreparedJob } from "../types";

export interface JobControlsProps {
  /** Machine connectée ? (« Lancer » désactivé sinon, §10). */
  connected: boolean;
  /** Progression du job courant (event "job"). */
  progress: JobProgress;
  /** Machine en pause = état GRBL "Hold" (pilote le bouton Pause/Reprendre).
   *  Dérivé de l'état MACHINE (status), pas de progress : pendant un Hold aucun
   *  ack ne circule, donc progress.state ne refléterait pas la pause. */
  paused: boolean;
  /** Machine en mouvement (Run / Hold / Home / Jog), y compris pendant un homing ou un
   *  cadrage lancés hors job : Stop et Pause doivent alors rester disponibles. */
  moving?: boolean;
  /** Job préparé (null tant que « Préparer » n'a pas réussi). */
  prepared: PreparedJob | null;
  /** Préparation en cours (désactive le bouton Préparer). */
  preparing: boolean;
  /** Y a-t-il quelque chose à graver ou découper ? */
  hasContent?: boolean;
  /** « Lancer » autorisé (connecté + job préparé), calculé par le parent. */
  runEnabled: boolean;
  /** Homing avant job (activé par défaut, exigence sécurité §10). */
  homeBefore: boolean;
  onHomeBeforeChange: (value: boolean) => void;
  /** Cadrage (framing) basse puissance avant gravure. */
  frameBefore: boolean;
  onFrameBeforeChange: (value: boolean) => void;
  /** Puissance de cadrage (%) basse pour l'alignement. */
  framePower: number;
  onFramePowerChange: (value: number) => void;
  /** URL de téléchargement du gcode préparé (null si aucun). */
  downloadUrl: string | null;
  /** Prépare le job (POST /job/prepare via le parent). */
  onPrepare: () => void;
  /** Demande le lancement : ouvre la modale de confirmation (parent). */
  onRequestRun: () => void;
  /** Cadre la pièce à basse puissance (framing). */
  onFrame: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  /** Arrêt d'urgence (soft-reset immédiat). */
  onEstop: () => void;
  /** Refaire à l'identique le dernier job lancé (même gcode). */
  onReplay: () => void;
  /** « Refaire le dernier » autorisé (un job a déjà tourné + connecté + libre). */
  replayEnabled: boolean;
  /** Ouvre la modale d'aperçu du tracé réel du G-code préparé. */
  onShowToolpath?: () => void;
}

export function JobControls({
  connected,
  progress,
  paused,
  moving = false,
  prepared,
  preparing,
  hasContent = true,
  runEnabled,
  homeBefore,
  onHomeBeforeChange,
  frameBefore,
  onFrameBeforeChange,
  framePower,
  onFramePowerChange,
  downloadUrl,
  onPrepare,
  onRequestRun,
  onFrame,
  onPause,
  onResume,
  onStop,
  onEstop,
  onReplay,
  replayEnabled,
  onShowToolpath,
}: JobControlsProps) {
  const running = progress.running;
  // Stop / Pause : actifs pendant un job ET pendant un homing ou un cadrage.
  const active = running || moving;
  const hasJob = prepared !== null;

  // « Lancer » : autorisé par le parent + aucun job en cours.
  const canRun = runEnabled && !running;
  // « Cadrer » : connecté + job préparé + aucun job en cours.
  const canFrame = connected && hasJob && !running;

  // Barre de progression : pourcentage borné 0..100.
  const pct = Math.max(0, Math.min(100, progress.percent));

  return (
    <section className="rounded-lg border border-slate-700 bg-slate-800/60 p-3">
      <h2 className="mb-3 text-sm font-semibold text-slate-200">Travail</h2>

      {/* Ligne 1 : Préparer + Lancer. */}
      <div className="mb-2 grid grid-cols-2 gap-2">
        <button
          type="button"
          disabled={preparing}
          onClick={onPrepare}
          className="rounded-md border border-slate-600 bg-slate-700/50 px-3 py-2 text-sm font-semibold text-slate-100 transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {preparing ? "Préparation…" : "Préparer"}
        </button>
        <button
          type="button"
          disabled={!canRun}
          onClick={onRequestRun}
          className="rounded-md bg-green-600 px-3 py-2 text-sm font-semibold text-white transition hover:bg-green-500 disabled:cursor-not-allowed disabled:opacity-40"
          title={
            !connected
              ? "Connectez la machine d'abord"
              : !hasJob
                ? "Préparez un job d'abord"
                : "Lancer la gravure"
          }
        >
          Lancer
        </button>
      </div>
      {!hasJob && !preparing && !running && hasContent && (
        <p className="mb-2 text-[11px] text-slate-400">
          « Préparer » vérifie le job sans rien lancer. « Lancer » prépare tout seul si besoin, puis demande confirmation.
        </p>
      )}

      {/* Options de lancement : homing / cadrage / puissance de cadrage. */}
      <div className="mb-2 space-y-1.5 rounded-md border border-slate-700 bg-slate-900/40 p-2">
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={homeBefore}
            onChange={(e) => onHomeBeforeChange(e.target.checked)}
            className="h-3.5 w-3.5 accent-sky-500"
          />
          Référencer ($H) avant le job
          <span className="text-slate-500">(recommandé)</span>
        </label>
        <label className="flex items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={frameBefore}
            onChange={(e) => onFrameBeforeChange(e.target.checked)}
            className="h-3.5 w-3.5 accent-sky-500"
          />
          Cadrer avant gravure
        </label>
        <label className="flex items-center justify-between gap-2 text-xs text-slate-300">
          <span>Puissance de cadrage</span>
          <span className="flex items-center gap-2">
            <input
              type="range"
              min={1}
              max={30}
              step={1}
              value={framePower}
              onChange={(e) => onFramePowerChange(Number(e.target.value))}
              className="w-24 accent-amber-500"
            />
            <span className="w-8 text-right font-mono text-slate-200">
              {framePower} %
            </span>
          </span>
        </label>
        <button
          type="button"
          disabled={!canFrame}
          onClick={onFrame}
          className="w-full rounded-md border border-amber-600 bg-amber-600/15 px-3 py-1.5 text-xs font-semibold text-amber-200 transition hover:bg-amber-600/25 disabled:cursor-not-allowed disabled:opacity-40"
          title="Tracer le contour à basse puissance pour aligner la pièce"
        >
          Cadrer maintenant
        </button>
      </div>

      {/* Ligne 2 : Pause / Reprendre + Stop. */}
      <div className="mb-3 grid grid-cols-2 gap-2">
        {paused ? (
          <button
            type="button"
            disabled={!connected || !active}
            onClick={onResume}
            className="rounded-md border border-sky-600 bg-sky-600/20 px-3 py-2 text-sm font-semibold text-sky-200 transition hover:bg-sky-600/30 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Reprendre
          </button>
        ) : (
          <button
            type="button"
            disabled={!connected || !active}
            onClick={onPause}
            className="rounded-md border border-amber-600 bg-amber-600/20 px-3 py-2 text-sm font-semibold text-amber-200 transition hover:bg-amber-600/30 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Pause
          </button>
        )}
        <button
          type="button"
          disabled={!connected || !active}
          onClick={onStop}
          className="rounded-md border border-slate-500 bg-slate-600/40 px-3 py-2 text-sm font-semibold text-slate-200 transition hover:bg-slate-600 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Stop
        </button>
      </div>

      {/* Barre de progression + ETA. */}
      <div className="mb-3">
        <div className="mb-1 flex items-center justify-between text-xs text-slate-400">
          <span>
            {running
              ? `Ligne ${progress.line} / ${progress.total}`
              : hasJob
                ? `${prepared.line_count} lignes prêtes`
                : "Aucun job"}
          </span>
          <span className="font-mono text-slate-200">{pct.toFixed(1)} %</span>
        </div>
        <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-900">
          <div
            className="h-full rounded-full bg-green-500 transition-[width] duration-200"
            style={{ width: `${pct}%` }}
          />
        </div>
        <div className="mt-1 flex items-center justify-between text-xs text-slate-400">
          <span>
            Écoulé :{" "}
            <span className="font-mono text-slate-300">
              {formatDuration(progress.elapsed_s)}
            </span>
          </span>
          <span>
            Restant (ETA) :{" "}
            <span className="font-mono text-slate-300">
              {running
                ? formatDuration(progress.eta_s)
                : hasJob
                  ? formatDuration(prepared.est_time_s)
                  : "-"}
            </span>
          </span>
        </div>
      </div>

      {/* Refaire le dernier job lancé (même gcode, re-homing imposé). */}
      <button
        type="button"
        disabled={!replayEnabled}
        onClick={onReplay}
        className="mb-3 w-full rounded-md border border-indigo-600 bg-indigo-600/15 px-3 py-1.5 text-xs font-semibold text-indigo-200 transition hover:bg-indigo-600/25 disabled:cursor-not-allowed disabled:opacity-40"
        title="Relancer la dernière gravure à l'identique (référencement imposé : vérifiez la pièce)"
      >
        🔁 Refaire le dernier
      </button>

      {/* Visualisation du tracé et téléchargement du gcode préparé. */}
      {(onShowToolpath || downloadUrl) && (
        <div
          className={`mb-3 grid gap-2 ${onShowToolpath && downloadUrl ? "grid-cols-2" : "grid-cols-1"}`}
        >
          {onShowToolpath && (
            <button
              type="button"
              disabled={!hasJob}
              onClick={onShowToolpath}
              className="w-full rounded-md border border-slate-600 bg-slate-700/40 px-3 py-1.5 text-center text-xs font-medium text-slate-200 transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
              title={hasJob ? "Visualiser le tracé réel du G-code" : "Préparez un job d'abord"}
            >
              👁 Voir le tracé
            </button>
          )}
          {downloadUrl && (
            <a
              href={downloadUrl}
              download
              className="block w-full rounded-md border border-slate-600 bg-slate-700/40 px-3 py-1.5 text-center text-xs font-medium text-slate-200 transition hover:bg-slate-700"
            >
              Télécharger le gcode (.nc)
            </a>
          )}
        </div>
      )}

      {/* ARRÊT D'URGENCE : toujours visible et actif (§0, §10). */}
      <button
        type="button"
        onClick={onEstop}
        className="w-full rounded-md border-2 border-red-400 bg-red-600 px-3 py-3 text-base font-extrabold uppercase tracking-wide text-white shadow-lg transition hover:bg-red-500 active:bg-red-700"
        title="Arrêt immédiat : coupe le laser et réinitialise (état Alarme)"
      >
        ⛔ Arrêt d'urgence
      </button>
    </section>
  );
}

export default JobControls;
