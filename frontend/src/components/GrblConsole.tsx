// GrblConsole : journal défilant des échanges TX/RX avec la machine et champ
// de saisie de commande GRBL brute (ARCHITECTURE.md §10). S'appuie sur les
// ConsoleLine fournies par useMachine et sur le callback `onCommand`.

import { useEffect, useRef, useState } from "react";
import type { ConsoleLine } from "../hooks/useMachine";

export interface GrblConsoleProps {
  /** Lignes de console (TX/RX) horodatées (useMachine.consoleLines). */
  lines: ConsoleLine[];
  /** Machine connectée ? (désactive la saisie sinon). */
  connected: boolean;
  /** Envoie une ligne de commande brute (ex: "$H", "$$", "G0 X0"). */
  onCommand: (line: string) => void;
}

// Formate l'horodatage epoch ms en HH:MM:SS.
function fmtTime(ts: number): string {
  const d = new Date(ts);
  return d.toLocaleTimeString("fr-FR", { hour12: false });
}

export function GrblConsole({ lines, connected, onCommand }: GrblConsoleProps) {
  const [input, setInput] = useState("");
  const logRef = useRef<HTMLDivElement | null>(null);
  // Suit le défilement : on n'auto-scroll que si l'utilisateur est en bas.
  const stickRef = useRef(true);

  // Auto-scroll vers le bas à l'arrivée de nouvelles lignes (si « collé » en bas).
  useEffect(() => {
    const el = logRef.current;
    if (el && stickRef.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [lines]);

  // Détecte si l'utilisateur est en bas (tolérance de quelques pixels).
  const handleScroll = () => {
    const el = logRef.current;
    if (!el) return;
    stickRef.current =
      el.scrollHeight - el.scrollTop - el.clientHeight < 24;
  };

  const submit = () => {
    const line = input.trim();
    if (!line) return;
    onCommand(line);
    setInput("");
    // Renvoie le focus en bas du log.
    stickRef.current = true;
  };

  return (
    <section className="flex flex-col rounded-lg border border-slate-700 bg-slate-800/60 p-3">
      <h2 className="mb-2 text-sm font-semibold text-slate-200">Console GRBL</h2>

      {/* Journal défilant. */}
      <div
        ref={logRef}
        onScroll={handleScroll}
        className="h-48 overflow-y-auto rounded-md bg-slate-950 p-2 font-mono text-xs leading-relaxed"
      >
        {lines.length === 0 ? (
          <p className="text-slate-600">Aucun échange pour l'instant.</p>
        ) : (
          lines.map((l, i) => (
            <div key={i} className="whitespace-pre-wrap break-all">
              <span className="text-slate-600">{fmtTime(l.ts)} </span>
              <span
                className={
                  l.dir === "tx" ? "text-sky-400" : "text-green-400"
                }
              >
                {l.dir === "tx" ? "» " : "« "}
              </span>
              <span className="text-slate-200">{l.line}</span>
            </div>
          ))
        )}
      </div>

      {/* Champ de saisie de commande brute. */}
      <form
        className="mt-2 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <input
          type="text"
          value={input}
          disabled={!connected}
          onChange={(e) => setInput(e.target.value)}
          placeholder={connected ? "Commande GRBL (ex: $H, $$, G0 X0)" : "Non connecté"}
          className="flex-1 rounded-md border border-slate-600 bg-slate-900 px-2 py-1.5 font-mono text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={!connected || input.trim() === ""}
          className="rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Envoyer
        </button>
      </form>
    </section>
  );
}

export default GrblConsole;
