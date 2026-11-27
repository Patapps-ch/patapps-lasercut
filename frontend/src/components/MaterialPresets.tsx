// MaterialPresets : liste catégorisée des presets matériaux + gestion des presets
// CUSTOM (créer / modifier / dupliquer / supprimer). Composant contrôlé : la liste
// et l'id sélectionné viennent du parent (App). Les créations/suppressions sont
// remontées via onCreate/onDelete (le parent appelle l'API puis rafraîchit).

import { useMemo, useRef, useState } from "react";
import type { ChangeEvent } from "react";
import type { MaterialOp, MaterialPreset } from "../types";
import { exportPresets, parsePresetsFile } from "../lib/presetsIo";
import { PresetEditor } from "./PresetEditor";

export interface MaterialPresetsProps {
  presets: MaterialPreset[];
  selectedId: string | null;
  onSelect: (id: string | null) => void;
  /** Crée ou met à jour un preset custom (upsert par id côté backend). */
  onCreate: (preset: MaterialPreset) => void | Promise<void>;
  /** Import : enregistre SANS sélectionner le preset et LÈVE en cas d'erreur (comptage exact). */
  onImport?: (preset: MaterialPreset) => Promise<void>;
  /** Appelé une fois à la fin d'un import (rafraîchit la liste). */
  onImportDone?: () => void | Promise<void>;
  /** Supprime un preset custom. */
  onDelete: (id: string) => void | Promise<void>;
  /** Réglages de gravure courants (pour « depuis réglages actuels »), ou null. */
  currentEngrave?: MaterialOp | null;
  /** Réglages de découpe courants (pour « depuis réglages actuels »), ou null. */
  currentCut?: MaterialOp | null;
}

type EditorState = { initial: MaterialPreset | null; isEdit: boolean } | null;
type ImportReport = { summary: string; errors: string[]; imported: number } | null;

function formatExportDate(date: Date): string {
  const yyyy = String(date.getFullYear());
  const mm = String(date.getMonth() + 1).padStart(2, "0");
  const dd = String(date.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

function readFileAsText(file: File): Promise<string> {
  if (typeof file.text === "function") {
    return file.text();
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(new Error("Lecture du fichier impossible"));
    reader.readAsText(file);
  });
}

export function MaterialPresets({
  presets,
  selectedId,
  onSelect,
  onCreate,
  onImport,
  onImportDone,
  onDelete,
  currentEngrave = null,
  currentCut = null,
}: MaterialPresetsProps) {
  const [editor, setEditor] = useState<EditorState>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [importReport, setImportReport] = useState<ImportReport>(null);
  const [importing, setImporting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const hasCustomPresets = useMemo(
    () => presets.some((p) => p.builtin === false),
    [presets],
  );

  const grouped = useMemo(() => {
    const map = new Map<string, MaterialPreset[]>();
    for (const p of presets) {
      const cat = p.category || "Autre";
      const arr = map.get(cat);
      if (arr) arr.push(p);
      else map.set(cat, [p]);
    }
    return Array.from(map.entries());
  }, [presets]);

  const categories = useMemo(
    () => Array.from(new Set(presets.map((p) => p.category || "Autre"))),
    [presets],
  );

  const selected = useMemo(
    () => presets.find((p) => p.id === selectedId) ?? null,
    [presets, selectedId],
  );

  // Preset synthétique pré-rempli depuis les réglages actuels de l'app.
  const fromCurrent = (): void => {
    const ops: MaterialOp[] = [];
    if (currentEngrave) ops.push(currentEngrave);
    if (currentCut) ops.push(currentCut);
    setEditor({
      initial: {
        id: "",
        name: "",
        category: "Perso",
        thickness_mm: null,
        ops: ops.length ? ops : [{ kind: "engrave", power: 100, speed: 3000, passes: 1, line_interval_mm: 0.1, laser_mode: "auto", air_assist: false, notes: "" }],
        safety: "",
        builtin: false,
      },
      isEdit: false,
    });
  };

  const handleSave = async (preset: MaterialPreset): Promise<void> => {
    setEditor(null);
    await onCreate(preset);
  };

  const handleExport = (): void => {
    if (!hasCustomPresets) return;
    const json = exportPresets(presets);
    const blob = new Blob([json], { type: "application/json;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `pixiforge-presets-${formatExportDate(new Date())}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const handleImportChange = async (e: ChangeEvent<HTMLInputElement>): Promise<void> => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;

    let text: string;
    try {
      text = await readFileAsText(file);
    } catch {
      setImportReport({
        summary: "0 preset(s) importé(s), 0 ignoré(s)",
        errors: ["Fichier illisible : lecture du fichier impossible."],
        imported: 0,
      });
      return;
    }

    const { presets: validPresets, errors: parseErrors } = parsePresetsFile(text);
    if (validPresets.length === 0) {
      const isFileError =
        parseErrors.length === 1 && parseErrors[0].startsWith("Fichier illisible");
      const ignoredCount = isFileError ? 0 : parseErrors.length;
      setImportReport({
        summary: `0 preset(s) importé(s), ${ignoredCount} ignoré(s)`,
        errors: parseErrors.slice(0, 3),
        imported: 0,
      });
      return;
    }

    const confirmed = window.confirm(
      `Importer ${validPresets.length} preset(s) ? Ceux qui ont le même identifiant seront remplacés.`,
    );
    if (!confirmed) return;

    setImporting(true);
    let importedCount = 0;
    const allErrors = [...parseErrors];
    try {
      for (const preset of validPresets) {
        try {
          await (onImport ?? onCreate)(preset);
          importedCount += 1;
        } catch (err) {
          const detail =
            err instanceof Error && err.message ? err.message : "enregistrement impossible";
          allErrors.push(`Preset « ${preset.name} » : ${detail}.`);
        }
      }
    } finally {
      setImporting(false);
      await onImportDone?.();
    }

    setImportReport({
      summary: `${importedCount} preset(s) importé(s), ${allErrors.length} ignoré(s)`,
      errors: allErrors.slice(0, 3),
      imported: importedCount,
    });
  };

  return (
    <section className="flex flex-col gap-3 rounded-lg border border-slate-700 bg-slate-800/50 p-3">
      <h2 className="text-sm font-semibold text-slate-200">Matériau</h2>

      {/* Actions de création, export et import. */}
      <div className="flex flex-col gap-1.5">
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setEditor({ initial: null, isEdit: false })}
            className="flex-1 rounded border border-cyan-600 bg-cyan-600/15 px-2 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-600/25"
          >
            ＋ Nouveau preset
          </button>
          {(currentEngrave || currentCut) && (
            <button
              type="button"
              onClick={fromCurrent}
              title="Créer un preset à partir des réglages de gravure/découpe actuels"
              className="flex-1 rounded border border-slate-600 bg-slate-700/40 px-2 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              ＋ Depuis réglages actuels
            </button>
          )}
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={!hasCustomPresets}
            onClick={handleExport}
            title={
              hasCustomPresets
                ? "Exporter mes presets personnels au format JSON"
                : "Aucun preset personnel à exporter"
            }
            className="flex-1 rounded border border-slate-600 bg-slate-800/70 px-2 py-1 text-[11px] font-medium text-slate-300 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            ⤓ Exporter mes presets
          </button>
          <button
            type="button"
            disabled={importing}
            onClick={() => fileInputRef.current?.click()}
            title="Importer des presets depuis un fichier JSON"
            className="rounded border border-slate-600 bg-slate-800/70 px-2 py-1 text-[11px] font-medium text-slate-300 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            ⤒ Importer
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".json"
            onChange={(e) => {
              void handleImportChange(e);
            }}
            className="hidden"
          />
        </div>
        {importReport && (
          <div
            role="status"
            className={[
              "rounded border px-2 py-1.5 text-[11px] leading-snug",
              importReport.errors.length > 0 && importReport.imported === 0
                ? "border-amber-700/60 bg-amber-950/30 text-amber-200"
                : "border-slate-700 bg-slate-900/60 text-slate-300",
            ].join(" ")}
          >
            <div className="flex items-start justify-between gap-2">
              <span className="font-medium">{importReport.summary}</span>
              <button
                type="button"
                onClick={() => setImportReport(null)}
                aria-label="Fermer le message"
                className="rounded px-1 text-slate-400 hover:bg-slate-700 hover:text-slate-200"
              >
                ✕
              </button>
            </div>
            {importReport.errors.length > 0 && (
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-amber-300">
                {importReport.errors.slice(0, 3).map((err, i) => (
                  <li key={i}>{err}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>

      <div className="max-h-64 overflow-y-auto pr-1">
        {grouped.map(([category, items]) => (
          <div key={category} className="mb-2">
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
              {category}
            </h3>
            <ul className="flex flex-col gap-1">
              {items.map((p) => {
                const active = p.id === selectedId;
                return (
                  <li key={p.id} className="flex items-center gap-1">
                    <button
                      type="button"
                      className={[
                        "flex-1 rounded px-2 py-1.5 text-left text-sm transition-colors",
                        active
                          ? "bg-cyan-600 text-white"
                          : "bg-slate-900/60 text-slate-200 hover:bg-slate-700",
                      ].join(" ")}
                      onClick={() => onSelect(active ? null : p.id)}
                    >
                      <span className="flex items-center justify-between gap-2">
                        <span>
                          {p.name}
                          {!p.builtin && <span className="ml-1 text-[10px] text-cyan-300">• perso</span>}
                        </span>
                        {p.thickness_mm != null && (
                          <span className="text-xs text-slate-400">{p.thickness_mm} mm</span>
                        )}
                      </span>
                    </button>
                    {/* Actions par preset. */}
                    {p.builtin ? (
                      <button
                        type="button"
                        title="Dupliquer en preset perso (modifiable)"
                        onClick={() =>
                          setEditor({
                            initial: { ...p, name: `${p.name} (copie)` },
                            isEdit: false,
                          })
                        }
                        className="rounded border border-slate-600 px-1.5 py-1 text-xs text-slate-300 hover:bg-slate-700"
                      >
                        ⧉
                      </button>
                    ) : (
                      <>
                        <button
                          type="button"
                          title="Modifier ce preset"
                          onClick={() => setEditor({ initial: p, isEdit: true })}
                          className="rounded border border-slate-600 px-1.5 py-1 text-xs text-slate-300 hover:bg-slate-700"
                        >
                          ✏️
                        </button>
                        <button
                          type="button"
                          title="Supprimer ce preset"
                          onClick={() => setConfirmDelete(p.id)}
                          className="rounded border border-slate-600 px-1.5 py-1 text-xs text-slate-300 hover:bg-red-700"
                        >
                          🗑
                        </button>
                      </>
                    )}
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
        {grouped.length === 0 && <p className="text-xs text-slate-400">Aucun preset disponible.</p>}
      </div>

      {/* Confirmation de suppression. */}
      {confirmDelete && (
        <div className="flex items-center gap-2 rounded border border-red-700/50 bg-red-950/30 px-2 py-1.5 text-xs text-red-200">
          <span className="flex-1">Supprimer ce preset perso ?</span>
          <button
            type="button"
            onClick={async () => {
              const id = confirmDelete;
              setConfirmDelete(null);
              await onDelete(id);
            }}
            className="rounded bg-red-700 px-2 py-0.5 font-semibold text-white hover:bg-red-600"
          >
            Supprimer
          </button>
          <button
            type="button"
            onClick={() => setConfirmDelete(null)}
            className="rounded bg-gray-700 px-2 py-0.5 text-white hover:bg-gray-600"
          >
            Annuler
          </button>
        </div>
      )}

      {/* Détail du preset sélectionné. */}
      {selected && (
        <div className="flex flex-col gap-2 rounded border border-slate-700 bg-slate-900/60 p-2">
          <ul className="flex flex-col gap-1 text-xs text-slate-300">
            {selected.ops.map((op, i) => (
              <li key={i} className="flex flex-wrap gap-x-3 gap-y-0.5">
                <span className="font-medium text-slate-200">
                  {op.kind === "cut" ? "Découpe" : "Gravure"}
                </span>
                <span>{op.power} %</span>
                <span>{op.speed} mm/min</span>
                <span>
                  {op.passes} passe{op.passes > 1 ? "s" : ""}
                </span>
                {op.air_assist && <span className="text-cyan-400">air assist</span>}
                {op.notes && <span className="w-full text-slate-400">{op.notes}</span>}
              </li>
            ))}
          </ul>
          {selected.safety && (
            <p className="rounded bg-amber-500/10 px-2 py-1 text-xs text-amber-300">⚠ {selected.safety}</p>
          )}
        </div>
      )}

      {editor && (
        <PresetEditor
          initial={editor.initial}
          isEdit={editor.isEdit}
          categories={categories}
          onSave={handleSave}
          onCancel={() => setEditor(null)}
        />
      )}
    </section>
  );
}

export default MaterialPresets;
