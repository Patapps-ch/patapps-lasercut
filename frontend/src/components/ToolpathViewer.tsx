// ToolpathViewer : modale de simulation du tracé à partir du vrai G-code du job.
// Dessine les déplacements (pointillés gris, ou trait plein léger > 20 000 segments)
// et les brûlures (5 niveaux du jaune pâle au rouge) sur la plaque 100 x 100 mm,
// avec rendu incrémental, surcouche dédiée à la tête, curseur et relecture animée.

import { useEffect, useMemo, useRef, useState } from "react";

import { parseGcode, type ParsedPath } from "../lib/gcodePath";
import { BED_SIZE_MM } from "../lib/units";

export interface ToolpathViewerProps {
  open: boolean;
  gcodeUrl: string | null;
  onClose: () => void;
}

const CANVAS_SIZE = 520;
const PAD_PX = 20;
const BED_PX = CANVAS_SIZE - PAD_PX * 2;
const REPLAY_DURATION_MS = 8000;
const SOLID_TRAVEL_THRESHOLD = 20_000;

// 5 niveaux quantifiés de puissance : jaune pâle -> rouge.
const BURN_COLORS = [
  "#fef08a",
  "#facc15",
  "#fb923c",
  "#f97316",
  "#ef4444",
] as const;

function formatLength(mm: number): string {
  if (mm >= 1000) return `${(mm / 1000).toFixed(2)} m`;
  return `${mm.toFixed(1)} mm`;
}

function formatBbox(bbox: [number, number, number, number] | null): string {
  if (!bbox) return "Aucune brûlure";
  const [x0, y0, x1, y1] = bbox;
  const w = x1 - x0;
  const h = y1 - y0;
  return `X ${x0.toFixed(1)}..${x1.toFixed(1)} · Y ${y0.toFixed(1)}..${y1.toFixed(1)} mm (${w.toFixed(1)} × ${h.toFixed(1)} mm)`;
}

function toX(xMm: number): number {
  return PAD_PX + (xMm / BED_SIZE_MM) * BED_PX;
}

function toY(yMm: number): number {
  return PAD_PX + BED_PX - (yMm / BED_SIZE_MM) * BED_PX;
}

function drawBackground(ctx: CanvasRenderingContext2D): void {
  ctx.clearRect(0, 0, CANVAS_SIZE, CANVAS_SIZE);

  // Fond général et zone de la plaque 100 x 100 mm.
  ctx.fillStyle = "#0f172a";
  ctx.fillRect(0, 0, CANVAS_SIZE, CANVAS_SIZE);
  ctx.fillStyle = "#0b1120";
  ctx.fillRect(PAD_PX, PAD_PX, BED_PX, BED_PX);

  ctx.save();
  // Quadrillage léger tous les 10 mm.
  ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let mm = 10; mm < BED_SIZE_MM; mm += 10) {
    const gx = toX(mm);
    const gy = toY(mm);
    ctx.moveTo(gx, PAD_PX);
    ctx.lineTo(gx, PAD_PX + BED_PX);
    ctx.moveTo(PAD_PX, gy);
    ctx.lineTo(PAD_PX + BED_PX, gy);
  }
  ctx.stroke();

  // Cadre de la plaque 100 x 100 mm.
  ctx.strokeStyle = "#64748b";
  ctx.lineWidth = 1.5;
  ctx.strokeRect(PAD_PX, PAD_PX, BED_PX, BED_PX);

  // Repères discrets des axes (origine en bas à gauche).
  ctx.fillStyle = "#64748b";
  ctx.font = "10px monospace";
  ctx.fillText("0", PAD_PX - 12, PAD_PX + BED_PX + 4);
  ctx.fillText("100 X", PAD_PX + BED_PX - 26, PAD_PX + BED_PX + 14);
  ctx.fillText("100 Y", 2, PAD_PX + 8);
  ctx.restore();
}

function drawSegmentsRange(
  ctx: CanvasRenderingContext2D,
  parsed: ParsedPath,
  from: number,
  to: number,
): void {
  if (to <= from) return;
  const { segments, sMax } = parsed;
  const solidTravel = segments.length > SOLID_TRAVEL_THRESHOLD;

  // 1. Déplacements laser éteint : pointillés gris jusqu'à 20 000 segments,
  //    trait plein très léger (alpha 0,15) au-delà pour préserver la fluidité.
  ctx.save();
  ctx.strokeStyle = solidTravel
    ? "rgba(226, 232, 240, 0.15)"
    : "rgba(226, 232, 240, 0.35)";
  ctx.lineWidth = 0.75;
  if (!solidTravel) {
    ctx.setLineDash([4, 4]);
  }
  ctx.beginPath();
  let hasTravel = false;
  for (let i = from; i < to; i++) {
    const seg = segments[i];
    if (seg.burn) continue;
    ctx.moveTo(toX(seg.x0), toY(seg.y0));
    ctx.lineTo(toX(seg.x1), toY(seg.y1));
    hasTravel = true;
  }
  if (hasTravel) ctx.stroke();
  ctx.restore();

  // 2. Brûlures : couleur selon s / sMax quantifiée en 5 niveaux (jaune pâle -> rouge).
  ctx.save();
  ctx.lineWidth = 1.5;
  ctx.lineCap = "round";
  for (let level = 0; level < BURN_COLORS.length; level++) {
    ctx.strokeStyle = BURN_COLORS[level];
    ctx.beginPath();
    let hasAny = false;
    for (let i = from; i < to; i++) {
      const seg = segments[i];
      if (!seg.burn) continue;
      const ratio = sMax > 0 ? Math.max(0, Math.min(1, seg.s / sMax)) : 1;
      const bucket = Math.min(
        BURN_COLORS.length - 1,
        Math.floor(ratio * BURN_COLORS.length),
      );
      if (bucket !== level) continue;
      ctx.moveTo(toX(seg.x0), toY(seg.y0));
      ctx.lineTo(toX(seg.x1), toY(seg.y1));
      hasAny = true;
    }
    if (hasAny) ctx.stroke();
  }
  ctx.restore();
}

function drawHead(
  ctx: CanvasRenderingContext2D,
  parsed: ParsedPath,
  count: number,
): void {
  ctx.clearRect(0, 0, CANVAS_SIZE, CANVAS_SIZE);
  const headX = count > 0 ? parsed.segments[count - 1].x1 : 0;
  const headY = count > 0 ? parsed.segments[count - 1].y1 : 0;
  ctx.beginPath();
  ctx.arc(toX(headX), toY(headY), 4, 0, Math.PI * 2);
  ctx.fillStyle = "#38bdf8";
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = "#ffffff";
  ctx.stroke();
}

export function ToolpathViewer({ open, gcodeUrl, onClose }: ToolpathViewerProps) {
  const [parsed, setParsed] = useState<ParsedPath | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const [playing, setPlaying] = useState(false);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const headCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const drawnUpTo = useRef(-1);
  const drawnParsedRef = useRef<ParsedPath | null>(null);
  const drawnCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const progressRef = useRef(0);

  // Fermeture par touche Échap.
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  // Chargement et parsing du G-code à l'ouverture.
  useEffect(() => {
    if (!open || !gcodeUrl) {
      setParsed(null);
      setError(null);
      setLoading(false);
      setPlaying(false);
      progressRef.current = 0;
      setProgress(0);
      drawnUpTo.current = -1;
      drawnParsedRef.current = null;
      drawnCanvasRef.current = null;
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setParsed(null);
    setPlaying(false);
    progressRef.current = 0;
    setProgress(0);
    drawnUpTo.current = -1;
    drawnParsedRef.current = null;
    drawnCanvasRef.current = null;

    void (async () => {
      try {
        const res = await fetch(gcodeUrl, { signal: controller.signal });
        if (!res.ok) {
          throw new Error(`Impossible de charger le G-code (erreur ${res.status})`);
        }
        const text = await res.text();
        if (controller.signal.aborted) return;
        const result = parseGcode(text);
        setParsed(result);
        progressRef.current = result.segments.length;
        setProgress(result.segments.length);
      } catch (e) {
        if (controller.signal.aborted) return;
        setError(e instanceof Error ? e.message : "Chargement du G-code impossible");
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    })();

    return () => {
      controller.abort();
    };
  }, [open, gcodeUrl]);

  // Relecture animée par tranches sur ~8 secondes pour le tracé complet
  // (reprend depuis la position courante après pause, arrêt propre à la fermeture).
  useEffect(() => {
    if (!open || !playing || !parsed || parsed.segments.length === 0) return;
    const total = parsed.segments.length;
    const startProgress = Math.max(0, Math.min(progressRef.current, total));
    if (startProgress >= total) {
      setPlaying(false);
      return;
    }

    let rafId = 0;
    let startTime: number | null = null;

    const step = (now: number) => {
      if (startTime === null) startTime = now;
      const elapsed = now - startTime;
      const delta = Math.round((elapsed / REPLAY_DURATION_MS) * total);
      const next = Math.min(total, startProgress + delta);
      progressRef.current = next;
      setProgress(next);
      if (next < total) {
        rafId = requestAnimationFrame(step);
      } else {
        setPlaying(false);
      }
    };

    rafId = requestAnimationFrame(step);
    return () => {
      cancelAnimationFrame(rafId);
    };
  }, [open, playing, parsed]);

  // Détection de tout point sortant de la plaque [0, 100] mm.
  const outOfBounds = useMemo(() => {
    if (!parsed) return false;
    const eps = 1e-4;
    for (const seg of parsed.segments) {
      if (
        seg.x0 < -eps ||
        seg.x0 > BED_SIZE_MM + eps ||
        seg.y0 < -eps ||
        seg.y0 > BED_SIZE_MM + eps ||
        seg.x1 < -eps ||
        seg.x1 > BED_SIZE_MM + eps ||
        seg.y1 < -eps ||
        seg.y1 > BED_SIZE_MM + eps
      ) {
        return true;
      }
    }
    return false;
  }, [parsed]);

  // Rendu incrémental sur le canvas principal + position de tête sur le canvas superposé.
  useEffect(() => {
    if (!open || !parsed) {
      drawnUpTo.current = -1;
      drawnParsedRef.current = null;
      drawnCanvasRef.current = null;
      return;
    }

    const canvas = canvasRef.current;
    const headCanvas = headCanvasRef.current;
    if (!canvas || !headCanvas) return;

    const ctx = canvas.getContext("2d");
    const headCtx = headCanvas.getContext("2d");
    if (!ctx || !headCtx) return;

    const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
    const pixelSize = Math.round(CANVAS_SIZE * dpr);

    const count = Math.max(0, Math.min(progress, parsed.segments.length));
    const sizeChanged = canvas.width !== pixelSize || canvas.height !== pixelSize;
    const needsReset =
      sizeChanged ||
      drawnCanvasRef.current !== canvas ||
      drawnParsedRef.current !== parsed ||
      drawnUpTo.current < 0 ||
      count < drawnUpTo.current;

    if (needsReset) {
      if (sizeChanged) {
        canvas.width = pixelSize;
        canvas.height = pixelSize;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      drawBackground(ctx);
      drawnCanvasRef.current = canvas;
      drawnParsedRef.current = parsed;
      drawnUpTo.current = 0;
    } else {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    if (count > drawnUpTo.current) {
      drawSegmentsRange(ctx, parsed, drawnUpTo.current, count);
      drawnUpTo.current = count;
    }

    if (headCanvas.width !== pixelSize || headCanvas.height !== pixelSize) {
      headCanvas.width = pixelSize;
      headCanvas.height = pixelSize;
    }
    headCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawHead(headCtx, parsed, count);
  }, [open, loading, error, parsed, progress]);

  if (!open) return null;

  const totalSegments = parsed?.segments.length ?? 0;
  const pct = totalSegments > 0 ? Math.round((progress / totalSegments) * 100) : 0;
  const isAtEnd = totalSegments === 0 || progress >= totalSegments;
  const replayLabel = playing
    ? "⏸ Pause"
    : isAtEnd
      ? "▶ Rejouer"
      : "▶ Reprendre";

  const handleReplay = () => {
    if (!parsed || totalSegments === 0) return;
    if (playing) {
      setPlaying(false);
    } else {
      if (progress >= totalSegments) {
        progressRef.current = 0;
        setProgress(0);
      } else {
        progressRef.current = progress;
      }
      setPlaying(true);
    }
  };

  const handleShowAll = () => {
    setPlaying(false);
    progressRef.current = totalSegments;
    setProgress(totalSegments);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Aperçu du tracé G-code"
      onClick={onClose}
    >
      <div
        className="max-h-[95vh] w-full max-w-xl overflow-y-auto rounded-xl border border-slate-700 bg-slate-800 p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-bold text-slate-100">Aperçu du tracé</h2>
            <p className="text-xs text-slate-400">
              Simulation du G-code réel sur la plaque 100 × 100 mm.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-600 bg-slate-700/50 px-3 py-1.5 text-sm font-semibold text-slate-200 transition hover:bg-slate-700"
          >
            Fermer
          </button>
        </div>

        {loading && (
          <div className="flex h-[520px] items-center justify-center rounded-lg border border-slate-700 bg-slate-900/60 text-sm text-slate-300">
            Chargement…
          </div>
        )}

        {!loading && error && (
          <div className="mb-3 rounded-md border border-red-500/70 bg-red-950/50 p-3 text-sm text-red-200">
            {error}
          </div>
        )}

        {!loading && !error && parsed && (
          <>
            {outOfBounds && (
              <div className="mb-3 rounded-md border border-red-500/70 bg-red-950/50 px-3 py-2 text-xs font-semibold text-red-200">
                ⚠ Le tracé sort de la plaque
              </div>
            )}

            <div className="mb-3 flex justify-center">
              <div className="relative aspect-square w-full max-w-[520px] overflow-hidden rounded-lg border border-slate-700 bg-slate-900">
                <canvas
                  ref={canvasRef}
                  className="block h-full w-full"
                />
                <canvas
                  ref={headCanvasRef}
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 h-full w-full"
                />
              </div>
            </div>

            {/* Contrôles : curseur, Rejouer/Reprendre, Tout afficher. */}
            <div className="mb-3 rounded-md border border-slate-700 bg-slate-900/50 p-3">
              <div className="mb-2 flex items-center justify-between text-xs text-slate-300">
                <span>Progression du tracé</span>
                <span className="font-mono text-slate-100">
                  {pct} % ({progress.toLocaleString("fr-FR")} / {totalSegments.toLocaleString("fr-FR")})
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={totalSegments}
                step={1}
                value={progress}
                disabled={totalSegments === 0}
                onChange={(e) => {
                  const next = Number(e.target.value);
                  setPlaying(false);
                  progressRef.current = next;
                  setProgress(next);
                }}
                aria-label="Progression du tracé"
                className="mb-2.5 w-full accent-sky-500"
              />
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={totalSegments === 0}
                  onClick={handleReplay}
                  className="flex-1 rounded-md border border-sky-600 bg-sky-600/20 px-3 py-1.5 text-xs font-semibold text-sky-200 transition hover:bg-sky-600/30 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {replayLabel}
                </button>
                <button
                  type="button"
                  disabled={totalSegments === 0}
                  onClick={handleShowAll}
                  className="flex-1 rounded-md border border-slate-600 bg-slate-700/50 px-3 py-1.5 text-xs font-semibold text-slate-200 transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Tout afficher
                </button>
              </div>
            </div>

            {/* Statistiques du tracé. */}
            <dl className="mb-3 grid grid-cols-2 gap-x-4 gap-y-1.5 rounded-md border border-slate-700 bg-slate-900/40 p-3 text-xs">
              <dt className="text-slate-400">Segments</dt>
              <dd className="text-right font-mono text-slate-100">
                {totalSegments.toLocaleString("fr-FR")}
              </dd>

              <dt className="text-slate-400">Longueur brûlée</dt>
              <dd className="text-right font-mono text-slate-100">
                {formatLength(parsed.burnMm)}
              </dd>

              <dt className="text-slate-400">Longueur de déplacement</dt>
              <dd className="text-right font-mono text-slate-100">
                {formatLength(parsed.travelMm)}
              </dd>

              <dt className="text-slate-400">Emprise brûlée</dt>
              <dd className="text-right font-mono text-slate-100">
                {formatBbox(parsed.bbox)}
              </dd>
            </dl>

            {/* Légende courte. */}
            <p className="text-[11px] text-slate-400">
              gris pointillé = déplacement laser éteint ; couleur = laser allumé (plus rouge = plus puissant)
            </p>
          </>
        )}
      </div>
    </div>
  );
}

export default ToolpathViewer;
