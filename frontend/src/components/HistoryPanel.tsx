// HistoryPanel : panneau compact affichant l'historique des derniers jobs
// exécutés (date, statut, résumé, durée réelle, estimation et écart).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { getHistory } from "../api/client";
import type { JobHistoryEntry } from "../types";

export interface HistoryPanelProps {
  /** Incrémenté par App lorsqu'un job se termine pour déclencher un rechargement. */
  refreshKey: number;
}

const MAX_DISPLAYED = 20;

// Date locale courte au format « 24/11 03:20 ».
function formatShortDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const dd = String(d.getDate()).padStart(2, "0");
  const mo = String(d.getMonth() + 1).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${dd}/${mo} ${hh}:${mm}`;
}

// Durée lisible en français (ex : « 4 min 23 s », « 42 s », « 1 h 05 min 12 s »).
function formatDurationFr(seconds: number): string {
  const safe = Number.isFinite(seconds) && seconds > 0 ? Math.round(seconds) : 0;
  const h = Math.floor(safe / 3600);
  const m = Math.floor((safe % 3600) / 60);
  const s = safe % 60;
  if (h > 0) {
    return `${h} h ${String(m).padStart(2, "0")} min ${String(s).padStart(2, "0")} s`;
  }
  if (m > 0) {
    return `${m} min ${String(s).padStart(2, "0")} s`;
  }
  return `${s} s`;
}

// Couleur de la pastille selon le statut du job.
function statusDotClass(status: string): string {
  if (status === "terminé") return "bg-emerald-500";
  if (status === "interrompu") return "bg-orange-500";
  return "bg-slate-500";
}

export function HistoryPanel({ refreshKey }: HistoryPanelProps) {
  const [entries, setEntries] = useState<JobHistoryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reqSeqRef = useRef(0);

  const load = useCallback(async () => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setError(null);
    try {
      const list = await getHistory(50);
      if (seq !== reqSeqRef.current) return;
      setEntries(list);
    } catch (e) {
      if (seq !== reqSeqRef.current) return;
      setError(e instanceof Error ? e.message : "Chargement de l'historique impossible");
    } finally {
      if (seq === reqSeqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    return () => {
      reqSeqRef.current += 1;
    };
  }, [load, refreshKey]);

  const displayed = useMemo(() => entries.slice(0, MAX_DISPLAYED), [entries]);

  // Moyenne des rapports réel/estimé sur les jobs « terminé » avec estimation valide.
  const calibrationSummary = useMemo(() => {
    const valid = entries.filter(
      (e): e is JobHistoryEntry & { est_time_s: number } =>
        e.status === "terminé" &&
        e.est_time_s !== null &&
        Number.isFinite(e.est_time_s) &&
        e.est_time_s > 0 &&
        Number.isFinite(e.elapsed_s) &&
        e.elapsed_s >= 0,
    );
    if (valid.length < 3) return null;
    const avgRatio =
      valid.reduce((acc, e) => acc + e.elapsed_s / e.est_time_s, 0) / valid.length;
    const diffPct = Math.round((avgRatio - 1) * 100);
    return {
      count: valid.length,
      absPct: Math.abs(diffPct),
      direction: diffPct >= 0 ? "au-dessus" : "au-dessous",
      highDelta: Math.abs(diffPct) > 20,
    };
  }, [entries]);

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] text-slate-400">
          {loading
            ? "Chargement…"
            : displayed.length > 0
              ? `${displayed.length} dernier${displayed.length > 1 ? "s" : ""} job${displayed.length > 1 ? "s" : ""}`
              : ""}
        </span>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="rounded border border-slate-600 bg-slate-700/50 px-2 py-0.5 text-[11px] font-medium text-slate-200 transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Actualiser
        </button>
      </div>

      {error && <p className="text-[11px] text-red-300">{error}</p>}

      {!loading && !error && displayed.length === 0 ? (
        <p className="text-xs text-slate-500">Aucun job lancé pour l'instant.</p>
      ) : (
        displayed.length > 0 && (
          <ul className="flex max-h-72 flex-col gap-1.5 overflow-y-auto pr-0.5">
            {displayed.map((entry, idx) => {
              const hasEst =
                entry.est_time_s !== null &&
                Number.isFinite(entry.est_time_s) &&
                entry.est_time_s >= 0;
              const deltaPct =
                hasEst && entry.est_time_s !== null && entry.est_time_s > 0
                  ? Math.round(((entry.elapsed_s - entry.est_time_s) / entry.est_time_s) * 100)
                  : null;
              const deltaHigh = deltaPct !== null && Math.abs(deltaPct) > 20;

              return (
                <li
                  key={`${entry.date}-${idx}`}
                  className="rounded border border-slate-700/80 bg-slate-900/50 px-2 py-1.5 text-xs"
                >
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`inline-block h-2 w-2 shrink-0 rounded-full ${statusDotClass(entry.status)}`}
                      title={entry.status}
                      aria-label={entry.status}
                    />
                    <span className="shrink-0 font-mono text-[11px] text-slate-400">
                      {formatShortDate(entry.date)}
                    </span>
                    <span
                      className="min-w-0 flex-1 truncate text-slate-200"
                      title={entry.summary || "(sans résumé)"}
                    >
                      {entry.summary || "(sans résumé)"}
                    </span>
                    {entry.mirror && (
                      <span
                        className="shrink-0"
                        title="Gravure miroir (face arrière)"
                        aria-label="Miroir"
                      >
                        🪞
                      </span>
                    )}
                  </div>

                  <div className="mt-0.5 flex flex-wrap items-baseline gap-x-1.5 pl-3.5 text-[11px] text-slate-400">
                    <span className="font-mono text-slate-200">
                      {formatDurationFr(entry.elapsed_s)}
                    </span>
                    {hasEst && entry.est_time_s !== null && (
                      <span>
                        (estimé {formatDurationFr(entry.est_time_s)}
                        {deltaPct !== null && (
                          <>
                            ,{" "}
                            <span
                              className={
                                deltaHigh ? "font-medium text-orange-400" : "text-slate-300"
                              }
                            >
                              {deltaPct > 0 ? `+${deltaPct}` : deltaPct} %
                            </span>
                          </>
                        )}
                        )
                      </span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )
      )}

      {calibrationSummary && (
        <p className="border-t border-slate-700 pt-2 text-[11px] text-slate-400">
          Sur les {calibrationSummary.count} derniers jobs terminés, la durée réelle est en moyenne{" "}
          <span
            className={
              calibrationSummary.highDelta ? "font-medium text-orange-400" : "text-slate-200"
            }
          >
            {calibrationSummary.absPct} %
          </span>{" "}
          {calibrationSummary.direction} de l'estimation.
        </p>
      )}
    </div>
  );
}

export default HistoryPanel;
