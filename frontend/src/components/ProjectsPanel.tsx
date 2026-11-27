// ProjectsPanel : bibliothèque de projets : sauvegarder le design courant et
// recharger un design déjà fait. Les entrées affichent une VIGNETTE pour
// reconnaître le dessin d'un coup d'œil. Panneau repliable, autonome (gère sa
// liste via l'API ; App fournit l'état courant à sauvegarder et applique le
// projet rechargé).

import { useCallback, useEffect, useState } from "react";

import { deleteProject, getProject, listProjects, saveProject } from "../api/client";
import type { Project, ProjectSave, ProjectSummary } from "../types";

export interface ProjectsPanelProps {
  /** Design courant prêt à sauvegarder (null s'il n'y a pas d'image). */
  currentSave: ProjectSave | null;
  /** Applique un projet rechargé (restaure image + réglages dans l'app). */
  onApply: (project: Project) => void;
}

function formatDate(iso: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("fr-FR", {
    day: "2-digit",
    month: "2-digit",
    year: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

const OP_LABEL: Record<string, string> = {
  engrave: "Gravure",
  cut: "Découpe",
  engrave_cut: "Gravure + découpe",
};

export function ProjectsPanel({ currentSave, onApply }: ProjectsPanelProps) {
  const [open, setOpen] = useState(true);
  const [list, setList] = useState<ProjectSummary[]>([]);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setList(await listProjects());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Chargement de la bibliothèque impossible");
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const handleSave = useCallback(async () => {
    if (!currentSave || !name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await saveProject({ ...currentSave, name: name.trim() });
      setName("");
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sauvegarde impossible");
    } finally {
      setBusy(false);
    }
  }, [currentSave, name, refresh]);

  const handleLoad = useCallback(
    async (id: string) => {
      setError(null);
      try {
        onApply(await getProject(id));
      } catch (e) {
        setError(e instanceof Error ? e.message : "Chargement du projet impossible");
      }
    },
    [onApply],
  );

  const handleDelete = useCallback(
    async (id: string) => {
      setError(null);
      try {
        await deleteProject(id);
        await refresh();
      } catch (e) {
        setError(e instanceof Error ? e.message : "Suppression impossible");
      }
    },
    [refresh],
  );

  return (
    <div className="rounded-lg border border-gray-800 bg-[#12151b]">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between px-3 py-2 text-sm font-medium text-gray-100"
      >
        <span>📁 Bibliothèque ({list.length})</span>
        <span className="text-gray-500">{open ? "▾" : "▸"}</span>
      </button>

      {open && (
        <div className="space-y-3 border-t border-gray-800 p-3">
          {/* Sauvegarde du design courant. */}
          <div className="flex gap-2">
            <input
              type="text"
              value={name}
              placeholder="Nom du projet…"
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleSave();
              }}
              className="min-w-0 flex-1 rounded border border-gray-700 bg-[#0c0e12] px-2 py-1 text-sm text-gray-100"
            />
            <button
              type="button"
              onClick={() => void handleSave()}
              disabled={busy || !currentSave || !name.trim()}
              title={!currentSave ? "Importez une image d'abord" : "Sauvegarder le design courant"}
              className="rounded bg-sky-700 px-3 py-1 text-sm text-white hover:bg-sky-600 disabled:opacity-50"
            >
              {busy ? "…" : "Sauver"}
            </button>
          </div>

          {error && <p className="text-xs text-red-300">{error}</p>}

          {/* Liste des projets avec vignettes. */}
          {list.length === 0 ? (
            <p className="text-xs text-gray-500">Aucun projet sauvegardé pour l'instant.</p>
          ) : (
            <ul className="grid grid-cols-2 gap-2">
              {list.map((p) => (
                <li
                  key={p.id}
                  className="flex flex-col overflow-hidden rounded border border-gray-700 bg-[#0c0e12]"
                >
                  <div className="flex h-20 items-center justify-center bg-white/90">
                    {p.thumbnail_b64 ? (
                      <img
                        src={p.thumbnail_b64}
                        alt={p.name}
                        className="max-h-20 max-w-full object-contain"
                      />
                    ) : (
                      <span className="text-xs text-gray-400">(pas d'aperçu)</span>
                    )}
                  </div>
                  <div className="flex flex-col gap-1 p-1.5">
                    <span className="truncate text-xs font-medium text-gray-100" title={p.name}>
                      {p.name}
                    </span>
                    <span className="text-[10px] text-gray-500">
                      {OP_LABEL[p.op] ?? p.op} · {formatDate(p.updated_at)}
                    </span>
                    <div className="flex gap-1">
                      <button
                        type="button"
                        onClick={() => void handleLoad(p.id)}
                        className="flex-1 rounded bg-emerald-700 px-2 py-1 text-xs text-white hover:bg-emerald-600"
                      >
                        Charger
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDelete(p.id)}
                        title="Supprimer ce projet"
                        className="rounded bg-gray-700 px-2 py-1 text-xs text-gray-200 hover:bg-red-700"
                      >
                        🗑
                      </button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

export default ProjectsPanel;
