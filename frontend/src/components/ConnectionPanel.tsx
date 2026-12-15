// ConnectionPanel : choix du transport (TCP/série), saisie host/port,
// boutons Connecter / Déconnecter et indicateur d'état (ARCHITECTURE.md §10).
//
// Le parent (App) fournit la config initiale (`config`) et reçoit la config au
// moment de la connexion via `onConnect(config)`. L'édition des champs est gérée
// localement ; si le parent fournit `onConfigChange`, il est notifié à chaque
// modification (composant alors contrôlé).

import { useEffect, useState } from "react";
import { discoverDevices, type DiscoveredLaser } from "../api/client";
import type { ConnectionConfig, TransportType } from "../types";

export interface ConnectionPanelProps {
  /** Configuration de connexion initiale (ou contrôlée par le parent). */
  config: ConnectionConfig;
  /** Optionnel : notifié à chaque modification d'un champ (mode contrôlé). */
  onConfigChange?: (config: ConnectionConfig) => void;
  /** Vrai si la machine est connectée (event "connection"). */
  connected: boolean;
  /** Demande l'ouverture de la connexion avec la config courante. */
  onConnect: (config: ConnectionConfig) => void;
  /** Demande la fermeture de la connexion. */
  onDisconnect: () => void;
  /** Faux tant que la config enregistrée n'est pas chargée (Connecter désactivé). */
  ready?: boolean;
}

export function ConnectionPanel({
  config,
  onConfigChange,
  connected,
  onConnect,
  onDisconnect,
  ready = true,
}: ConnectionPanelProps) {
  // État local d'édition, réinitialisé si la config du parent change.
  const [draft, setDraft] = useState<ConnectionConfig>(config);
  useEffect(() => {
    setDraft(config);
  }, [config]);

  // Met à jour un champ sans muter l'objet d'origine ; notifie le parent.
  const patch = (partial: Partial<ConnectionConfig>) => {
    const next = { ...draft, ...partial };
    setDraft(next);
    onConfigChange?.(next);
  };

  const isTcp = draft.transport === "tcp";

  // Détection automatique de la graveuse sur le réseau local.
  const [searching, setSearching] = useState(false);
  const [found, setFound] = useState<DiscoveredLaser[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const search = async () => {
    setSearching(true);
    setSearchError(null);
    setFound(null);
    try {
      const res = await discoverDevices("laser");
      setFound(res.lasers);
      if (res.lasers.length === 1 && !connected) {
        patch({ transport: "tcp", host: res.lasers[0].host, port: res.lasers[0].port });
      }
    } catch (e) {
      setSearchError(e instanceof Error ? e.message : "Recherche impossible");
    } finally {
      setSearching(false);
    }
  };

  return (
    <section className="rounded-lg border border-slate-700 bg-slate-800/60 p-3">
      <header className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-200">Connexion</h2>
        {/* Indicateur d'état : pastille colorée + libellé FR. */}
        <span className="flex items-center gap-2 text-xs">
          <span
            className={`inline-block h-2.5 w-2.5 rounded-full ${
              connected ? "bg-green-500" : "bg-slate-500"
            }`}
            aria-hidden="true"
          />
          <span className={connected ? "text-green-400" : "text-slate-400"}>
            {connected ? "Connecté" : "Déconnecté"}
          </span>
        </span>
      </header>

      {/* Transport : TCP (WiFi) ou série (USB). */}
      <div className="mb-3">
        <label className="mb-1 block text-xs text-slate-400">Transport</label>
        <div className="flex gap-2">
          {(["tcp", "serial"] as TransportType[]).map((t) => (
            <button
              key={t}
              type="button"
              disabled={connected}
              onClick={() => patch({ transport: t })}
              className={`flex-1 rounded-md border px-2 py-1.5 text-xs font-medium transition ${
                draft.transport === t
                  ? "border-sky-500 bg-sky-600/30 text-sky-200"
                  : "border-slate-600 bg-slate-700/40 text-slate-300 hover:bg-slate-700"
              } disabled:cursor-not-allowed disabled:opacity-50`}
            >
              {t === "tcp" ? "TCP (WiFi)" : "Série (USB)"}
            </button>
          ))}
        </div>
      </div>

      {/* Détection automatique. */}
      <div className="mb-3">
        <button
          type="button"
          onClick={search}
          disabled={searching || connected}
          className="w-full rounded-md border border-sky-600 px-3 py-1.5 text-sm text-sky-300 hover:bg-sky-900/40 disabled:opacity-50"
        >
          {searching ? "Recherche sur le réseau…" : "🔍 Chercher la graveuse"}
        </button>
        {searchError && <p className="mt-1 text-xs text-red-400">{searchError}</p>}
        {found && found.length === 0 && (
          <p className="mt-1 text-xs text-amber-300">
            Aucune graveuse trouvée. Vérifie qu'elle est allumée et sur le même Wi-Fi que le PC.
          </p>
        )}
        {found && found.length > 0 && (
          <ul className="mt-1 flex flex-col gap-1">
            {found.map((l) => (
              <li key={`${l.host}:${l.port}`}>
                <button
                  type="button"
                  onClick={() => patch({ transport: "tcp", host: l.host, port: l.port })}
                  disabled={connected}
                  className={`w-full rounded px-2 py-1 text-left text-xs ${
                    draft.host === l.host ? "bg-green-900/40 text-green-300" : "bg-slate-900 text-slate-300 hover:bg-slate-700"
                  }`}
                >
                  Graveuse trouvée : {l.host}:{l.port} {draft.host === l.host ? "✓ sélectionnée" : "(choisir)"}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* Champs selon le transport. */}
      {isTcp ? (
        <div className="mb-3 grid grid-cols-3 gap-2">
          <div className="col-span-2">
            <label className="mb-1 block text-xs text-slate-400">Hôte (IP)</label>
            <input
              type="text"
              inputMode="numeric"
              value={draft.host}
              disabled={connected}
              onChange={(e) => patch({ host: e.target.value })}
              placeholder="192.168.4.1"
              className="w-full rounded-md border border-slate-600 bg-slate-900 px-2 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none disabled:opacity-50"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Port</label>
            <input
              type="number"
              min={1}
              max={65535}
              value={draft.port}
              disabled={connected}
              onChange={(e) =>
                patch({ port: Number.parseInt(e.target.value, 10) || 23 })
              }
              className="w-full rounded-md border border-slate-600 bg-slate-900 px-2 py-1.5 text-sm text-slate-100 focus:border-sky-500 focus:outline-none disabled:opacity-50"
            />
          </div>
        </div>
      ) : (
        <div className="mb-3 grid grid-cols-3 gap-2">
          <div className="col-span-2">
            <label className="mb-1 block text-xs text-slate-400">
              Périphérique
            </label>
            <input
              type="text"
              value={draft.serial_device ?? ""}
              disabled={connected}
              onChange={(e) =>
                patch({ serial_device: e.target.value || null })
              }
              placeholder="/dev/ttyUSB0"
              className="w-full rounded-md border border-slate-600 bg-slate-900 px-2 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none disabled:opacity-50"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Baud</label>
            <input
              type="number"
              min={1200}
              value={draft.baud}
              disabled={connected}
              onChange={(e) =>
                patch({ baud: Number.parseInt(e.target.value, 10) || 115200 })
              }
              className="w-full rounded-md border border-slate-600 bg-slate-900 px-2 py-1.5 text-sm text-slate-100 focus:border-sky-500 focus:outline-none disabled:opacity-50"
            />
          </div>
        </div>
      )}

      {/* Actions Connecter / Déconnecter (mutuellement exclusives). */}
      {connected ? (
        <button
          type="button"
          onClick={onDisconnect}
          className="w-full rounded-md border border-amber-600 bg-amber-600/20 px-3 py-2 text-sm font-semibold text-amber-200 transition hover:bg-amber-600/30"
        >
          Déconnecter
        </button>
      ) : (
        <button
          type="button"
          onClick={() => onConnect(draft)}
          disabled={!ready}
          className="w-full rounded-md bg-sky-600 px-3 py-2 text-sm font-semibold text-white transition hover:bg-sky-500 disabled:cursor-wait disabled:opacity-50"
        >
          {ready ? "Connecter" : "Chargement de la configuration…"}
        </button>
      )}
    </section>
  );
}

export default ConnectionPanel;
