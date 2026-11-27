// lib/autosave.ts : sauvegarde automatique d'un brouillon dans localStorage.

export const DRAFT_STORAGE_KEY = "pixiforge.brouillon.v1";

export type Draft = {
  version: 1;
  savedAt: number;
  elements: unknown[];
  settings: Record<string, unknown>;
};

export type SaveDraftResult = "ok" | "trop-gros" | "indisponible";

function getStorage(): Storage | null {
  try {
    const storage = typeof globalThis !== "undefined" ? globalThis.localStorage : undefined;
    if (
      !storage ||
      typeof storage.getItem !== "function" ||
      typeof storage.setItem !== "function" ||
      typeof storage.removeItem !== "function"
    ) {
      return null;
    }
    return storage;
  } catch {
    return null;
  }
}

function isSecurityError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const e = err as { name?: unknown; code?: unknown };
  return e.name === "SecurityError" || e.code === 18;
}

export function saveDraft(draft: Draft): SaveDraftResult {
  const storage = getStorage();
  if (!storage) return "indisponible";

  let serialized: string;
  try {
    const payload: Draft = {
      ...draft,
      version: 1,
      savedAt: Date.now(),
    };
    serialized = JSON.stringify(payload);
  } catch {
    return "indisponible";
  }

  try {
    storage.setItem(DRAFT_STORAGE_KEY, serialized);
    return "ok";
  } catch (err) {
    if (isSecurityError(err)) {
      return "indisponible";
    }
    // L'ancien brouillon, désormais périmé, ne doit pas être proposé plus tard
    // comme « le travail en cours ».
    try {
      storage.removeItem(DRAFT_STORAGE_KEY);
    } catch {
      // stockage indisponible : rien à faire
    }
    return "trop-gros";
  }
}

export function loadDraft(): Draft | null {
  try {
    const storage = getStorage();
    if (!storage) return null;
    const raw = storage.getItem(DRAFT_STORAGE_KEY);
    if (typeof raw !== "string" || raw.length === 0) return null;

    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return null;
    }

    const obj = parsed as Record<string, unknown>;
    if (obj.version !== 1 || !Array.isArray(obj.elements)) {
      return null;
    }

    const savedAt =
      typeof obj.savedAt === "number" && Number.isFinite(obj.savedAt) ? obj.savedAt : 0;
    const settings =
      obj.settings && typeof obj.settings === "object" && !Array.isArray(obj.settings)
        ? (obj.settings as Record<string, unknown>)
        : {};

    return {
      version: 1,
      savedAt,
      elements: obj.elements,
      settings,
    };
  } catch {
    return null;
  }
}

export function clearDraft(): void {
  try {
    const storage = getStorage();
    if (!storage) return;
    storage.removeItem(DRAFT_STORAGE_KEY);
  } catch {
    // Effacement non bloquant si localStorage est indisponible.
  }
}
