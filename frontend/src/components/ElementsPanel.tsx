// ElementsPanel : LA liste unifiée des éléments posés sur la plaque (étape 1).
// Un élément = une image (PNG/JPG), un SVG ou un PDF, GRAVÉ / DÉCOUPÉ / les deux,
// à sa position/taille propre. Chaque élément est une CARTE DÉPLIABLE : le clic
// sur l'en-tête (chevron visible) ouvre ses réglages EN PLACE, sous la carte.
// Composant contrôlé (état chez App), aucun appel réseau ici.

import { useRef, useState } from "react";
import type { DitherMode, Layer, LayerCutShape, LayerEngraveMode, LayerOp } from "../types";
import { gridPositions } from "../lib/grid";
import { MmInput } from "./MmInput";

const DITHERS: { v: DitherMode; label: string }[] = [
  { v: "floyd_steinberg", label: "Floyd (photo)" },
  { v: "atkinson", label: "Atkinson" },
  { v: "jarvis", label: "Jarvis" },
  { v: "stucki", label: "Stucki" },
  { v: "sierra", label: "Sierra" },
  { v: "none", label: "Niveaux de gris (PWM)" },
  { v: "threshold", label: "Seuil (trait net)" },
];

const KIND_LABEL: Record<Layer["kind"], string> = {
  raster: "IMG",
  svg: "SVG",
  pdf: "PDF",
  dxf: "DXF",
};

// Libellé + couleur du badge de mode.
function opBadge(op: LayerOp): { label: string; cls: string } {
  if (op === "cut") return { label: "✂ Découpe", cls: "bg-orange-600/30 text-orange-200" };
  if (op === "engrave_cut") return { label: "🔥+✂ Les deux", cls: "bg-amber-600/30 text-amber-200" };
  return { label: "🔥 Gravure", cls: "bg-emerald-600/25 text-emerald-200" };
}

export interface ElementsPanelProps {
  elements: Layer[];
  selectedId: string | null;
  onAdd: (file: File) => void;
  onSelect: (id: string | null) => void;
  onUpdate: (id: string, patch: Partial<Layer>) => void;
  onRemove: (id: string) => void;
  onDuplicate: (id: string) => void;
  onRepeat: (id: string, cols: number, rows: number, gapMm: number) => void;
}

interface GridFormState {
  open: boolean;
  cols: number;
  rows: number;
  gapMm: number;
}

const DEFAULT_GRID_FORM: GridFormState = { open: false, cols: 2, rows: 1, gapMm: 3 };

const round1 = (v: number): number => Math.round(v * 10) / 10;
const round2 = (v: number): number => Math.round(v * 100) / 100;
const OVERFLOW_TOL = 0.01;

function isOutOfPlate(p: Layer["placement"]): boolean {
  return (
    p.x_mm < -OVERFLOW_TOL ||
    p.y_mm < -OVERFLOW_TOL ||
    p.x_mm + p.width_mm > 100 + OVERFLOW_TOL ||
    p.y_mm + p.height_mm > 100 + OVERFLOW_TOL
  );
}

function clampPlacementToPlate(p: Layer["placement"]): Layer["placement"] {
  let w = p.width_mm > 0 ? p.width_mm : 1;
  let h = p.height_mm > 0 ? p.height_mm : 1;
  if (w > 100 || h > 100) {
    const scale = Math.min(100 / w, 100 / h);
    w *= scale;
    h *= scale;
  }
  w = Math.min(100, Math.max(1, round1(w)));
  h = Math.min(100, Math.max(1, round1(h)));
  const x = round1(Math.max(0, Math.min(100 - w, p.x_mm)));
  const y = round1(Math.max(0, Math.min(100 - h, p.y_mm)));
  return {
    ...p,
    width_mm: w,
    height_mm: h,
    x_mm: x,
    y_mm: y,
  };
}

export function ElementsPanel({
  elements,
  selectedId,
  onAdd,
  onSelect,
  onUpdate,
  onRemove,
  onDuplicate,
  onRepeat,
}: ElementsPanelProps) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [freeRatio, setFreeRatio] = useState<Record<string, boolean>>({});
  const [gridForms, setGridForms] = useState<Record<string, GridFormState>>({});
  const getGridForm = (id: string): GridFormState => gridForms[id] ?? DEFAULT_GRID_FORM;
  const setGridForm = (id: string, patch: Partial<GridFormState>): void => {
    setGridForms((prev) => ({
      ...prev,
      [id]: { ...(prev[id] ?? DEFAULT_GRID_FORM), ...patch },
    }));
  };
  // Ratio hauteur/largeur MÉMORISÉ par élément tant que les proportions sont
  // verrouillées : recalculé à chaque frappe, il se dégraderait avec les valeurs
  // intermédiaires bornées (taper « 4 » avant « 40 »).
  const lockedRatio = useRef<Record<string, number>>({});
  const ratioOf = (l: Layer): number => {
    const r = lockedRatio.current[l.id];
    const fresh = l.placement.height_mm / l.placement.width_mm;
    // Taille changée AILLEURS (redimension à la souris, « Ramener dans la plaque ») :
    // on adopte les nouvelles proportions. Les petites valeurs de frappe (< 5 mm)
    // ne comptent pas, elles sont transitoires.
    const external =
      r !== undefined &&
      l.placement.width_mm >= 5 &&
      l.placement.height_mm >= 5 &&
      Math.abs(fresh / r - 1) > 0.02;
    if (r !== undefined && !external && Number.isFinite(r) && r > 0) return r;
    lockedRatio.current[l.id] = fresh;
    return fresh;
  };

  const pick = (e: React.ChangeEvent<HTMLInputElement>): void => {
    const files = e.target.files;
    if (files) for (const f of Array.from(files)) onAdd(f);
    e.currentTarget.value = ""; // permet de re-sélectionner le même fichier
  };

  return (
    <section className="flex flex-col gap-3 rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <h2 className="text-sm font-semibold text-slate-200">Éléments sur la plaque</h2>

      <input
        ref={fileRef}
        type="file"
        multiple
        accept="image/png,image/jpeg,image/svg+xml,application/pdf,.dxf"
        className="hidden"
        onChange={pick}
      />
      {/* Zone d'import : clic ou glisser-déposer, multi-fichiers. */}
      <button
        type="button"
        onClick={() => fileRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          for (const f of Array.from(e.dataTransfer.files)) onAdd(f);
        }}
        className={`rounded-md border-2 border-dashed px-3 py-3 text-sm font-medium transition ${
          dragOver
            ? "border-cyan-400 bg-cyan-950/40 text-cyan-200"
            : "border-slate-600 bg-slate-900/40 text-slate-300 hover:border-slate-500 hover:bg-slate-900/70"
        }`}
      >
        ＋ Importer PNG · JPG · SVG · PDF · DXF
        <span className="mt-0.5 block text-[11px] font-normal text-slate-500">
          (clic ou glisser-déposer, plusieurs fichiers OK)
        </span>
      </button>

      {elements.length === 0 ? (
        <p className="rounded-md border border-slate-700 bg-slate-900/40 px-3 py-2 text-center text-[11px] text-slate-500">
          Aucun élément pour l'instant.
          <br />
          Importe un fichier ci-dessus pour commencer.
        </p>
      ) : (
        <>
          <p className="text-[11px] text-slate-500">
            👇 Clique un élément pour choisir <b className="text-slate-400">graver / découper</b> et
            régler sa taille.
          </p>
          <ul className="flex flex-col gap-1.5">
            {elements.map((l) => {
              const sel = l.id === selectedId;
              const badge = opBadge(l.op);
              const outOfPlate = isOutOfPlate(l.placement);
              const isRatioFree = Boolean(freeRatio[l.id]);
              const gridForm = getGridForm(l.id);
              const gridPreview =
                sel && gridForm.open
                  ? gridPositions(l.placement, gridForm.cols, gridForm.rows, gridForm.gapMm)
                  : null;
              return (
                <li
                  key={l.id}
                  className={`overflow-hidden rounded-md border transition ${
                    sel
                      ? "border-indigo-400 bg-indigo-950/20"
                      : outOfPlate
                        ? "border-red-500/60 bg-red-950/15"
                        : "border-slate-700 bg-slate-900/40"
                  }`}
                >
                  {/* En-tête cliquable (déplie / replie les réglages). */}
                  <button
                    type="button"
                    onClick={() => onSelect(sel ? null : l.id)}
                    className={`flex w-full items-center gap-2 px-2 py-1.5 text-left transition ${
                      sel ? "" : "hover:bg-slate-800/60"
                    }`}
                    aria-expanded={sel}
                    title={sel ? "Replier les réglages" : "Cliquer pour régler cet élément"}
                  >
                    <span className={`text-xs transition ${sel ? "text-indigo-300" : "text-slate-500"}`}>
                      {sel ? "▾" : "▸"}
                    </span>
                    {l.previewPng ? (
                      <img
                        src={`data:image/png;base64,${l.previewPng}`}
                        alt=""
                        className="h-8 w-8 shrink-0 rounded border border-slate-600 bg-white/80 object-contain"
                      />
                    ) : (
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded border border-slate-600 text-[10px] text-slate-400">
                        {KIND_LABEL[l.kind]}
                      </span>
                    )}
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-xs text-slate-200" title={l.name}>
                        {l.name || "élément"}
                      </span>
                      <span className="flex flex-wrap items-center gap-1 text-[10px] text-slate-500">
                        <span>
                          {l.placement.width_mm.toFixed(0)}×{l.placement.height_mm.toFixed(0)} mm
                        </span>
                        {outOfPlate && (
                          <span className="rounded bg-red-600/30 px-1 py-0.5 font-semibold text-red-200">
                            ⚠ dépasse la plaque
                          </span>
                        )}
                      </span>
                    </span>
                    {l.previewLoading && (
                      <span
                        className="shrink-0 text-xs"
                        title="Calcul de l'aperçu en cours"
                        aria-label="Calcul de l'aperçu en cours"
                      >
                        ⏳
                      </span>
                    )}
                    <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                      {badge.label}
                    </span>
                  </button>

                  {/* Réglages EN PLACE (dépliés quand l'élément est sélectionné). */}
                  {sel && (
                    <div className="space-y-2 border-t border-indigo-500/30 bg-slate-900/50 p-2">
                      {l.previewError && (
                        <p className="rounded border border-red-500/60 bg-red-950/30 px-2 py-1.5 text-[11px] font-medium text-red-200">
                          Aperçu impossible : {l.previewError}
                        </p>
                      )}
                      {outOfPlate && (
                        <div className="space-y-1.5 rounded border border-red-500/60 bg-red-950/30 p-2">
                          <p className="text-[11px] font-medium text-red-200">
                            ⚠ Cet élément dépasse la zone de travail (100×100 mm).
                          </p>
                          <button
                            type="button"
                            onClick={() =>
                              onUpdate(l.id, { placement: clampPlacementToPlate(l.placement) })
                            }
                            className="w-full rounded bg-red-600 px-2 py-1 text-xs font-semibold text-white transition hover:bg-red-500"
                          >
                            Ramener dans la plaque
                          </button>
                        </div>
                      )}
                      {/* Que faire de cet élément. */}
                      <p className="text-[11px] font-medium text-slate-300">Que faire de cet élément ?</p>
                      <div className="flex gap-1">
                        {(
                          [
                            { op: "engrave", label: "🔥 Graver", on: "bg-emerald-700 text-white" },
                            { op: "cut", label: "✂ Découper", on: "bg-orange-600 text-white" },
                            { op: "engrave_cut", label: "🔥+✂ Les deux", on: "bg-amber-600 text-white" },
                          ] as { op: LayerOp; label: string; on: string }[]
                        ).map(({ op, label, on }) => (
                          <button
                            key={op}
                            type="button"
                            onClick={() => onUpdate(l.id, { op })}
                            className={`flex-1 rounded px-1.5 py-1.5 text-[11px] font-medium transition ${
                              l.op === op ? on : "bg-slate-700 text-slate-300 hover:bg-slate-600"
                            }`}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                      <p className="text-[10px] text-slate-500">
                        ✂ Découper = découpe le contour · 🔥+✂ = grave l'image puis découpe.
                      </p>

                      {/* Forme du contour de découpe (si découpé). */}
                      {l.op !== "engrave" && (
                        <div className="space-y-1">
                          <p className="text-[11px] font-medium text-slate-300">Forme de la découpe</p>
                          <div className="flex gap-1">
                            {(
                              [
                                { v: "silhouette", label: "⌇ Silhouette" },
                                { v: "rect", label: "▭ Rectangle" },
                                { v: "circle", label: "◯ Rond" },
                              ] as { v: LayerCutShape; label: string }[]
                            ).map(({ v, label }) => (
                              <button
                                key={v}
                                type="button"
                                onClick={() => onUpdate(l.id, { cut_shape: v })}
                                className={`flex-1 rounded px-1.5 py-1 text-[11px] font-medium transition ${
                                  l.cut_shape === v
                                    ? "bg-orange-600 text-white"
                                    : "bg-slate-700 text-slate-300 hover:bg-slate-600"
                                }`}
                              >
                                {label}
                              </button>
                            ))}
                          </div>
                          <p className="text-[10px] text-slate-500">
                            {l.cut_shape === "silhouette"
                              ? "Suit le dessin réel."
                              : l.cut_shape === "rect"
                                ? "Rectangle autour de l'élément (+ marge)."
                                : "Rond/ovale ajusté à l'élément (+ marge)."}
                          </p>
                        </div>
                      )}

                      {/* Œillet d'accroche AUTO, propre à CET élément (si découpé). */}
                      {l.op !== "engrave" && (
                        <div className="space-y-1.5 rounded border border-orange-700/40 bg-orange-950/15 p-1.5">
                          <label className="flex items-center gap-2 text-[11px] font-medium text-orange-200">
                            <input
                              type="checkbox"
                              checked={l.auto_eyelet}
                              onChange={(e) => onUpdate(l.id, { auto_eyelet: e.target.checked })}
                              className="h-3.5 w-3.5 accent-orange-500"
                            />
                            Œillet d'accroche auto (1 par objet)
                          </label>
                          {l.auto_eyelet && (
                            <>
                              <div className="grid grid-cols-2 gap-2">
                                <MmInput
                                  label="Ø œillet"
                                  value={l.auto_eyelet_diameter_mm}
                                  onChange={(v) => onUpdate(l.id, { auto_eyelet_diameter_mm: v })}
                                  min={0.5}
                                  max={20}
                                />
                                <MmInput
                                  label="Matière haut"
                                  value={l.auto_eyelet_ring_mm}
                                  onChange={(v) => onUpdate(l.id, { auto_eyelet_ring_mm: v })}
                                  min={0}
                                  max={20}
                                />
                              </div>
                              <p className="text-[10px] text-slate-500">
                                Perce 1 trou en haut de <b>chaque objet séparé</b> (ex. 2 boucles = 2
                                trous).
                              </p>
                            </>
                          )}
                        </div>
                      )}

                      {/* PDF multi-page. */}
                      {l.kind === "pdf" && l.pdf_pages > 1 && (
                        <label className="flex items-center justify-between text-xs text-slate-300">
                          Page du PDF
                          <select
                            value={l.pdf_page}
                            onChange={(e) => onUpdate(l.id, { pdf_page: Number(e.target.value) })}
                            className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 text-slate-100"
                          >
                            {Array.from({ length: l.pdf_pages }, (_, i) => (
                              <option key={i} value={i}>
                                {i + 1} / {l.pdf_pages}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}

                      {/* Taille & position exactes (mm). */}
                      <div className="flex items-center justify-between">
                        <span className="text-[11px] font-medium text-slate-300">Dimensions</span>
                        <button
                          type="button"
                          onClick={() => {
                            // Nouveau verrouillage : on repart des proportions ACTUELLES.
                            delete lockedRatio.current[l.id];
                            setFreeRatio((prev) => ({ ...prev, [l.id]: !prev[l.id] }));
                          }}
                          aria-pressed={!isRatioFree}
                          className={`rounded border px-2 py-0.5 text-[11px] font-medium transition ${
                            isRatioFree
                              ? "border-slate-600 bg-slate-800 text-slate-300 hover:bg-slate-700"
                              : "border-indigo-500/60 bg-indigo-950/50 text-indigo-200 hover:bg-indigo-900/50"
                          }`}
                          title={
                            isRatioFree
                              ? "Proportions libres (cliquer pour verrouiller)"
                              : "Proportions verrouillées (cliquer pour libérer)"
                          }
                        >
                          {isRatioFree ? "🔓 Proportions libres" : "🔒 Proportions"}
                        </button>
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <MmInput
                          label="Largeur"
                          value={l.placement.width_mm}
                          onChange={(v) => {
                            if (!isRatioFree && l.placement.width_mm > 0 && l.placement.height_mm > 0) {
                              const ratio = ratioOf(l);
                              // Butée à 100 mm : on réduit les DEUX côtés (pas de déformation).
                              const w = v * ratio > 100 ? round2(100 / ratio) : v;
                              const h = Math.min(100, Math.max(1, round2(w * ratio)));
                              onUpdate(l.id, { placement: { ...l.placement, width_mm: w, height_mm: h } });
                            } else {
                              onUpdate(l.id, { placement: { ...l.placement, width_mm: v } });
                            }
                          }}
                          min={1}
                          max={100}
                        />
                        <MmInput
                          label="Hauteur"
                          value={l.placement.height_mm}
                          onChange={(v) => {
                            if (!isRatioFree && l.placement.width_mm > 0 && l.placement.height_mm > 0) {
                              const ratio = ratioOf(l);
                              const h = v / ratio > 100 ? round2(100 * ratio) : v;
                              const w = Math.min(100, Math.max(1, round2(h / ratio)));
                              onUpdate(l.id, { placement: { ...l.placement, width_mm: w, height_mm: h } });
                            } else {
                              onUpdate(l.id, { placement: { ...l.placement, height_mm: v } });
                            }
                          }}
                          min={1}
                          max={100}
                        />
                        <MmInput
                          label="Position X"
                          value={l.placement.x_mm}
                          onChange={(v) => onUpdate(l.id, { placement: { ...l.placement, x_mm: v } })}
                          min={0}
                          max={100}
                        />
                        <MmInput
                          label="Position Y"
                          value={l.placement.y_mm}
                          onChange={(v) => onUpdate(l.id, { placement: { ...l.placement, y_mm: v } })}
                          min={0}
                          max={100}
                        />
                      </div>
                      <button
                        type="button"
                        onClick={() =>
                          onUpdate(l.id, {
                            placement: {
                              ...l.placement,
                              x_mm: round1((100 - l.placement.width_mm) / 2),
                              y_mm: round1((100 - l.placement.height_mm) / 2),
                            },
                          })
                        }
                        className="w-full rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
                      >
                        Centrer sur la plaque
                      </button>
                      <button
                        type="button"
                        title="Tourner d'un quart de tour dans le sens horaire (autour du centre de l'élément)"
                        onClick={() => {
                          const pl = l.placement;
                          // Les proportions s'inversent : on oublie le ratio mémorisé.
                          delete lockedRatio.current[l.id];
                          // Quart de tour : largeur et hauteur s'échangent, le centre reste en place,
                          // puis on reste dans la plaque.
                          const w = pl.height_mm;
                          const h = pl.width_mm;
                          const cx = pl.x_mm + pl.width_mm / 2;
                          const cy = pl.y_mm + pl.height_mm / 2;
                          const clamp = (v: number, size: number) => Math.min(Math.max(0, v), Math.max(0, 100 - size));
                          onUpdate(l.id, {
                            placement: {
                              ...pl,
                              width_mm: w,
                              height_mm: h,
                              x_mm: round1(clamp(cx - w / 2, w)),
                              y_mm: round1(clamp(cy - h / 2, h)),
                              rotation_deg: (((pl.rotation_deg ?? 0) + 90) % 360 + 360) % 360,
                            },
                          });
                        }}
                        className="mt-1 w-full rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
                      >
                        ↻ Tourner de 90°{(l.placement.rotation_deg ?? 0) ? ` (actuellement ${l.placement.rotation_deg}°)` : ""}
                      </button>

                      {/* Rendu (dès que l'élément est gravé). */}
                      {l.op !== "cut" && (
                        <>
                          {/* Mode de gravure : plat / relief 3D / lithophane. */}
                          <label className="flex items-center justify-between gap-2 text-xs text-slate-300">
                            <span>Mode</span>
                            <select
                              value={l.engrave_mode}
                              onChange={(e) =>
                                onUpdate(l.id, { engrave_mode: e.target.value as LayerEngraveMode })
                              }
                              className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 text-slate-100"
                            >
                              <option value="normal">Gravure normale (plate)</option>
                              <option value="relief">Relief 3D (bois)</option>
                              <option value="lithophane">Lithophane (rétroéclairé)</option>
                              <option value="trace">Tracé des contours (trait)</option>
                            </select>
                          </label>

                          {l.engrave_mode === "trace" ? (
                            <p className="text-[10px] text-slate-500">
                              Le laser suit les traits du dessin au lieu de balayer toute la surface : idéal pour
                              un DXF ou un SVG au trait (rapide et net). Pour une image, il suit le contour des
                              zones sombres. Puissance et vitesse : celles de la gravure.
                            </p>
                          ) : l.engrave_mode === "normal" ? (
                            <>
                              <label className="flex items-center justify-between gap-2 text-xs text-slate-300">
                                <span>Tramage</span>
                                <select
                                  value={l.adjust.dither}
                                  onChange={(e) =>
                                    onUpdate(l.id, {
                                      adjust: { ...l.adjust, dither: e.target.value as DitherMode },
                                    })
                                  }
                                  className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 text-slate-100"
                                >
                                  {DITHERS.map((d) => (
                                    <option key={d.v} value={d.v}>
                                      {d.label}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <label className="flex items-center gap-2 text-xs text-slate-300">
                                <input
                                  type="checkbox"
                                  checked={l.adjust.invert}
                                  onChange={(e) =>
                                    onUpdate(l.id, { adjust: { ...l.adjust, invert: e.target.checked } })
                                  }
                                />
                                Inverser (négatif)
                              </label>
                            </>
                          ) : (
                            <div className="space-y-1.5 rounded border border-purple-700/40 bg-purple-950/15 p-1.5">
                              <label className="flex flex-col gap-0.5 text-xs text-slate-300">
                                <span className="flex items-center justify-between">
                                  <span>Couches de profondeur</span>
                                  <span className="font-mono text-slate-400">{l.relief_levels}</span>
                                </span>
                                <input
                                  type="range"
                                  min={2}
                                  max={16}
                                  step={1}
                                  value={l.relief_levels}
                                  onChange={(e) => onUpdate(l.id, { relief_levels: Number(e.target.value) })}
                                  className="accent-purple-500"
                                />
                              </label>
                              <label className="flex items-center gap-2 text-xs text-slate-300">
                                <input
                                  type="checkbox"
                                  checked={l.relief_invert}
                                  onChange={(e) => onUpdate(l.id, { relief_invert: e.target.checked })}
                                />
                                Inverser le sens (creux clair ↔ sombre)
                              </label>
                              <p className="text-[10px] text-slate-500">
                                {l.engrave_mode === "relief"
                                  ? "Relief tactile : les zones sombres sont creusées plus profond (N passes). Idéal bois."
                                  : "Lithophane : les zones claires sont creusées (matière fine → laisse passer la lumière). Acrylique translucide, à rétroéclairer."}{" "}
                                ⚠️ {l.relief_levels} couches = ~{l.relief_levels}× le temps de gravure.
                              </p>
                              {l.previewPng && (
                                <div className="mt-1.5">
                                  <div className="mb-1 text-[10px] uppercase tracking-wide text-slate-400">
                                    Aperçu du rendu (simulation 3D)
                                  </div>
                                  <img
                                    src={`data:image/png;base64,${l.previewPng}`}
                                    alt="Aperçu du relief"
                                    className="w-full rounded border border-slate-600 bg-slate-950 object-contain"
                                    style={{ maxHeight: 200 }}
                                  />
                                  <p className="mt-1 text-[10px] text-slate-500">
                                    {l.engrave_mode === "relief"
                                      ? "Simulation éclairée du relief gravé (clair = en surface, sombre = creusé)."
                                      : "Simulation rétroéclairée : clair = matière fine (laisse passer la lumière)."}
                                  </p>
                                </div>
                              )}
                            </div>
                          )}
                          <details className="text-xs text-slate-300">
                            <summary className="cursor-pointer text-slate-400 hover:text-slate-200">
                              Ajustements image (luminosité, contraste…)
                            </summary>
                            <div className="mt-1.5 space-y-1.5">
                              <AdjSlider
                                label="Luminosité"
                                min={-100}
                                max={100}
                                value={l.adjust.brightness}
                                onChange={(v) => onUpdate(l.id, { adjust: { ...l.adjust, brightness: v } })}
                              />
                              <AdjSlider
                                label="Contraste"
                                min={-100}
                                max={100}
                                value={l.adjust.contrast}
                                onChange={(v) => onUpdate(l.id, { adjust: { ...l.adjust, contrast: v } })}
                              />
                              <AdjSlider
                                label="Gamma ×100"
                                min={10}
                                max={300}
                                value={Math.round(l.adjust.gamma * 100)}
                                onChange={(v) => onUpdate(l.id, { adjust: { ...l.adjust, gamma: v / 100 } })}
                              />
                              <AdjSlider
                                label="Netteté"
                                min={0}
                                max={100}
                                value={l.adjust.sharpen}
                                onChange={(v) => onUpdate(l.id, { adjust: { ...l.adjust, sharpen: v } })}
                              />
                            </div>
                          </details>
                        </>
                      )}

                      {/* Actions + rappel glisser. */}
                      <div className="flex flex-wrap items-center justify-between gap-1.5 pt-0.5">
                        <span
                          className="text-[10px] text-slate-500"
                          title="Flèches : déplacer de 1 mm (Maj : 10 mm, Alt : 0,1 mm) · Suppr : retirer · Ctrl+D : dupliquer"
                        >
                          Glissable sur l'aperçu ↗ · flèches du clavier ⌨
                        </span>
                        <span className="flex flex-wrap gap-1">
                          <button
                            type="button"
                            onClick={() => onDuplicate(l.id)}
                            title="Dupliquer (copie décalée)"
                            className="rounded border border-slate-600 px-2 py-0.5 text-xs text-slate-300 hover:bg-slate-700"
                          >
                            ⧉ Dupliquer
                          </button>
                          <button
                            type="button"
                            onClick={() => setGridForm(l.id, { open: !gridForm.open })}
                            aria-expanded={gridForm.open}
                            title="Répéter cet élément en grille sur la plaque"
                            className={`rounded border px-2 py-0.5 text-xs transition ${
                              gridForm.open
                                ? "border-indigo-500/60 bg-indigo-950/50 text-indigo-200 hover:bg-indigo-900/50"
                                : "border-slate-600 text-slate-300 hover:bg-slate-700"
                            }`}
                          >
                            ▦ Répéter en grille
                          </button>
                          <button
                            type="button"
                            onClick={() => onRemove(l.id)}
                            title="Supprimer cet élément"
                            className="rounded border border-slate-600 px-2 py-0.5 text-xs text-slate-300 hover:bg-red-700"
                          >
                            ✕ Retirer
                          </button>
                        </span>
                      </div>

                      {gridPreview && (
                        <div className="space-y-2 rounded border border-indigo-500/40 bg-slate-950/50 p-2">
                          <div className="grid grid-cols-3 gap-1.5">
                            <label className="flex flex-col gap-0.5 text-[11px] text-slate-400">
                              Colonnes
                              <input
                                type="number"
                                min={1}
                                max={20}
                                step={1}
                                value={gridForm.cols}
                                onChange={(e) => {
                                  const v = Number(e.target.value);
                                  if (e.target.value !== "" && Number.isFinite(v)) {
                                    setGridForm(l.id, { cols: Math.max(1, Math.min(20, Math.round(v))) });
                                  }
                                }}
                                className="rounded border border-slate-600 bg-slate-900/70 px-1.5 py-1 text-xs text-slate-100"
                              />
                            </label>
                            <label className="flex flex-col gap-0.5 text-[11px] text-slate-400">
                              Rangées
                              <input
                                type="number"
                                min={1}
                                max={20}
                                step={1}
                                value={gridForm.rows}
                                onChange={(e) => {
                                  const v = Number(e.target.value);
                                  if (e.target.value !== "" && Number.isFinite(v)) {
                                    setGridForm(l.id, { rows: Math.max(1, Math.min(20, Math.round(v))) });
                                  }
                                }}
                                className="rounded border border-slate-600 bg-slate-900/70 px-1.5 py-1 text-xs text-slate-100"
                              />
                            </label>
                            <label className="flex flex-col gap-0.5 text-[11px] text-slate-400">
                              Espacement mm
                              <input
                                type="number"
                                min={0}
                                max={50}
                                step={0.5}
                                value={gridForm.gapMm}
                                onChange={(e) => {
                                  const v = Number(e.target.value);
                                  if (e.target.value !== "" && Number.isFinite(v)) {
                                    setGridForm(l.id, { gapMm: Math.max(0, Math.min(50, v)) });
                                  }
                                }}
                                className="rounded border border-slate-600 bg-slate-900/70 px-1.5 py-1 text-xs text-slate-100"
                              />
                            </label>
                          </div>
                          <p className="text-[11px] text-slate-300">
                            → {gridPreview.positions.length}{" "}
                            {gridPreview.positions.length > 1 ? "copies" : "copie"} (tient :{" "}
                            {gridPreview.fitsCols}{" "}
                            {gridPreview.fitsCols > 1 ? "colonnes" : "colonne"} ×{" "}
                            {gridPreview.fitsRows}{" "}
                            {gridPreview.fitsRows > 1 ? "rangées" : "rangée"} max)
                          </p>
                          <button
                            type="button"
                            disabled={gridPreview.positions.length === 0}
                            onClick={() => {
                              onRepeat(l.id, gridForm.cols, gridForm.rows, gridForm.gapMm);
                              setGridForm(l.id, { open: false });
                            }}
                            className="w-full rounded bg-indigo-600 px-2 py-1 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
                          >
                            Créer les copies
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}

export default ElementsPanel;

// --- Sous-composant : curseur d'ajustement compact ---------------------------
function AdjSlider({
  label,
  min,
  max,
  value,
  onChange,
}: {
  label: string;
  min: number;
  max: number;
  value: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="flex flex-col gap-0.5 text-xs text-slate-300">
      <span className="flex items-center justify-between">
        <span>{label}</span>
        <span className="font-mono text-slate-400">{value}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={1}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="accent-cyan-500"
      />
    </label>
  );
}
