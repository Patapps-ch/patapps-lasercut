// Hook React : client WebSocket /ws (ARCHITECTURE.md §8.2 + §10).
// Gère la connexion temps réel à la machine : état GRBL, progression du job,
// console TX/RX, avec reconnexion automatique (backoff exponentiel).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type {
  ClientMessage,
  ConnectionConfig,
  JobProgress,
  MachineStatus,
  ServerEvent,
} from "../types";

// Nombre maximal de lignes conservées dans la console (anti-fuite mémoire).
const MAX_CONSOLE_LINES = 500;

// Backoff de reconnexion : délai initial, facteur, plafond (ms).
const BACKOFF_INITIAL_MS = 500;
const BACKOFF_FACTOR = 2;
const BACKOFF_MAX_MS = 10_000;

// Ligne de console affichée (direction + texte horodaté).
/** Alerte machine à AFFICHER (erreur, alarme, avis) : la console GRBL étant
 *  repliée, ces messages seraient sinon invisibles. */
export interface MachineAlert {
  id: number;
  level: "error" | "alarm" | "notice";
  message: string;
  ts: number; // epoch ms
}

const MAX_ALERTS = 4;

export interface ConsoleLine {
  dir: "tx" | "rx";
  line: string;
  ts: number; // epoch ms
}

// État initial : machine déconnectée, aucun job en cours.
const INITIAL_STATUS: MachineStatus = {
  state: "Disconnected",
  mpos: [0, 0, 0],
  wpos: [0, 0, 0],
  feed: 0,
  spindle: 0,
  homed: false,
};

const INITIAL_PROGRESS: JobProgress = {
  running: false,
  line: 0,
  total: 0,
  percent: 0,
  elapsed_s: 0,
  eta_s: 0,
  state: "Idle",
};

// Interface exposée par le hook.
export interface UseMachine {
  connected: boolean; // WebSocket ouvert ET machine connectée (event connection)
  status: MachineStatus;
  progress: JobProgress;
  consoleLines: ConsoleLine[];
  alerts: MachineAlert[];
  dismissAlert: (id: number) => void;
  /** Accélération réelle de la machine ($120, mm/s²), lue à la connexion ; null si inconnue. */
  machineAccel: number | null;
  send: (msg: ClientMessage) => void;
  // Actions haut niveau (envoient le ClientMessage correspondant) :
  connect: (config?: ConnectionConfig) => void;
  disconnect: () => void;
  home: () => void;
  jog: (dx: number, dy: number, feed: number) => void;
  setOrigin: () => void;
  run: (
    gcodeId: string,
    opts?: {
      homeBefore?: boolean;
      frameBefore?: boolean;
      framePower?: number;
    },
  ) => void;
  pause: () => void;
  resume: () => void;
  stop: () => void;
  estop: () => void;
  frame: (gcodeId: string, power: number) => void;
  command: (line: string) => void;
}

// Construit l'URL du WebSocket à partir de window.location (même origine).
// http -> ws, https -> wss. Chemin /ws.
function wsUrl(): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/ws`;
}

export function useMachine(): UseMachine {
  const [connected, setConnected] = useState(false);
  const [status, setStatus] = useState<MachineStatus>(INITIAL_STATUS);
  const [progress, setProgress] = useState<JobProgress>(INITIAL_PROGRESS);
  const [consoleLines, setConsoleLines] = useState<ConsoleLine[]>([]);
  const [alerts, setAlerts] = useState<MachineAlert[]>([]);
  const [machineAccel, setMachineAccel] = useState<number | null>(null);
  const alertIdRef = useRef(0);

  // Refs persistantes à travers les rendus (pas d'effet de bord sur le state).
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const backoffRef = useRef(BACKOFF_INITIAL_MS);
  // Indique si le démontage est volontaire (évite la reconnexion fantôme).
  const closedRef = useRef(false);

  // Ajoute une ligne à la console (tronque au-delà de MAX_CONSOLE_LINES).
  const pushConsole = useCallback((dir: "tx" | "rx", line: string) => {
    setConsoleLines((prev) => {
      const next = [...prev, { dir, line, ts: Date.now() }];
      return next.length > MAX_CONSOLE_LINES
        ? next.slice(next.length - MAX_CONSOLE_LINES)
        : next;
    });
  }, []);

  // Empile une alerte visible (les plus récentes en dernier, MAX_ALERTS gardées).
  const pushAlert = useCallback((level: MachineAlert["level"], message: string) => {
    alertIdRef.current += 1;
    const alert = { id: alertIdRef.current, level, message, ts: Date.now() };
    setAlerts((prev) => [...prev, alert].slice(-MAX_ALERTS));
  }, []);

  const dismissAlert = useCallback((id: number) => {
    setAlerts((prev) => prev.filter((a) => a.id !== id));
  }, []);

  // Traite un event serveur -> client et met à jour l'état (§5).
  const handleEvent = useCallback(
    (evt: ServerEvent) => {
      switch (evt.type) {
        case "state":
          setStatus(evt.data);
          break;
        case "job":
          setProgress(evt.data);
          break;
        case "console":
          pushConsole(evt.dir, evt.line);
          break;
        case "connection":
          setConnected(evt.connected);
          if (!evt.connected) {
            // Machine déconnectée : on remet l'état machine à zéro.
            setStatus(INITIAL_STATUS);
          }
          break;
        case "machine_settings":
          if (Number.isFinite(evt.accel_mm_s2) && evt.accel_mm_s2 > 0) {
            setMachineAccel(Math.min(evt.accel_mm_s2, 100000)); // borne acceptée par le serveur
          }
          break;
        case "alarm":
          pushConsole("rx", `ALARME ${evt.code} : ${evt.message}`);
          pushAlert("alarm", evt.message);
          break;
        case "notice":
          pushConsole("rx", `[INFO] ${evt.message}`);
          pushAlert("notice", evt.message);
          break;
        case "error":
          pushConsole("rx", `[ERREUR] ${evt.message}`);
          pushAlert("error", evt.message);
          break;
        default: {
          // Sécurité de typage : tout type non géré est exhaustif.
          const _exhaustive: never = evt;
          void _exhaustive;
        }
      }
    },
    [pushConsole, pushAlert],
  );

  // Ouvre le WebSocket et installe les handlers + reconnexion auto.
  const openSocket = useCallback(() => {
    // Évite les sockets multiples.
    if (
      wsRef.current &&
      (wsRef.current.readyState === WebSocket.OPEN ||
        wsRef.current.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }

    let ws: WebSocket;
    try {
      ws = new WebSocket(wsUrl());
    } catch {
      // Échec de création : planifie une reconnexion.
      scheduleReconnect();
      return;
    }
    wsRef.current = ws;

    ws.onopen = () => {
      // Connexion socket établie : reset du backoff.
      backoffRef.current = BACKOFF_INITIAL_MS;
    };

    ws.onmessage = (e: MessageEvent) => {
      if (typeof e.data !== "string") return;
      let evt: ServerEvent;
      try {
        evt = JSON.parse(e.data) as ServerEvent;
      } catch {
        return; // Message non-JSON ignoré.
      }
      handleEvent(evt);
    };

    ws.onerror = () => {
      // L'erreur est suivie d'un onclose : la reconnexion s'y fait.
    };

    ws.onclose = () => {
      // Le socket est tombé : la machine n'est plus joignable côté client.
      setConnected(false);
      wsRef.current = null;
      if (!closedRef.current) {
        scheduleReconnect();
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [handleEvent]);

  // Planifie une reconnexion avec backoff exponentiel plafonné.
  const scheduleReconnect = useCallback(() => {
    if (closedRef.current) return;
    if (reconnectTimerRef.current) return; // déjà planifiée
    const delay = backoffRef.current;
    backoffRef.current = Math.min(delay * BACKOFF_FACTOR, BACKOFF_MAX_MS);
    reconnectTimerRef.current = setTimeout(() => {
      reconnectTimerRef.current = null;
      openSocket();
    }, delay);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openSocket]);

  // Ouverture au montage, fermeture propre au démontage.
  useEffect(() => {
    closedRef.current = false;
    openSocket();
    return () => {
      closedRef.current = true;
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      const ws = wsRef.current;
      wsRef.current = null;
      if (ws) {
        // Détache les handlers pour éviter une reconnexion sur ce close.
        ws.onclose = null;
        ws.onerror = null;
        ws.onmessage = null;
        ws.onopen = null;
        ws.close();
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Envoie un message client -> serveur si le socket est ouvert.
  const send = useCallback((msg: ClientMessage) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(msg));
    }
  }, []);

  // --- Actions haut niveau (typées strictement via ClientMessage) ----------

  const connect = useCallback(
    (config?: ConnectionConfig) => {
      send(config ? { type: "connect", config } : { type: "connect" });
    },
    [send],
  );

  const disconnect = useCallback(() => {
    send({ type: "disconnect" });
  }, [send]);

  const home = useCallback(() => {
    send({ type: "home" });
  }, [send]);

  const jog = useCallback(
    (dx: number, dy: number, feed: number) => {
      send({ type: "jog", dx, dy, feed });
    },
    [send],
  );

  const setOrigin = useCallback(() => {
    send({ type: "set_origin" });
  }, [send]);

  const run = useCallback(
    (
      gcodeId: string,
      opts?: { homeBefore?: boolean; frameBefore?: boolean; framePower?: number },
    ) => {
      send({
        type: "run",
        gcode_id: gcodeId,
        // Homing avant job activé par défaut (exigence sécurité §10).
        home_before: opts?.homeBefore ?? true,
        frame_before: opts?.frameBefore ?? false,
        frame_power: opts?.framePower ?? 5,
      });
    },
    [send],
  );

  const pause = useCallback(() => {
    send({ type: "pause" });
  }, [send]);

  const resume = useCallback(() => {
    send({ type: "resume" });
  }, [send]);

  const stop = useCallback(() => {
    send({ type: "stop" });
  }, [send]);

  const estop = useCallback(() => {
    send({ type: "estop" });
  }, [send]);

  const frame = useCallback(
    (gcodeId: string, power: number) => {
      send({ type: "frame", gcode_id: gcodeId, power });
    },
    [send],
  );

  const command = useCallback(
    (line: string) => {
      send({ type: "command", line });
    },
    [send],
  );

  return useMemo<UseMachine>(
    () => ({
      connected,
      status,
      progress,
      consoleLines,
      alerts,
      dismissAlert,
      machineAccel,
      send,
      connect,
      disconnect,
      home,
      jog,
      setOrigin,
      run,
      pause,
      resume,
      stop,
      estop,
      frame,
      command,
    }),
    [
      connected,
      status,
      progress,
      consoleLines,
      alerts,
      dismissAlert,
      machineAccel,
      send,
      connect,
      disconnect,
      home,
      jog,
      setOrigin,
      run,
      pause,
      resume,
      stop,
      estop,
      frame,
      command,
    ],
  );
}
