// Tests vitest pour lib/autosave.ts : sauvegarde et restauration du brouillon local.

import { describe, it, expect, beforeEach, afterEach } from "vitest";
import {
  DRAFT_STORAGE_KEY,
  clearDraft,
  loadDraft,
  saveDraft,
} from "../lib/autosave";
import type { Draft } from "../lib/autosave";

function createMemoryStorage(onSetItem?: (key: string, value: string) => void): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? (store.get(key) ?? null) : null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      if (onSetItem) {
        onSetItem(key, value);
        return;
      }
      store.set(key, String(value));
    },
  };
}

function setGlobalStorage(storage: Storage | undefined): void {
  Object.defineProperty(globalThis, "localStorage", {
    value: storage,
    configurable: true,
    writable: true,
  });
}

describe("autosave", () => {
  const originalDescriptor = Object.getOwnPropertyDescriptor(globalThis, "localStorage");

  beforeEach(() => {
    setGlobalStorage(createMemoryStorage());
  });

  afterEach(() => {
    if (originalDescriptor) {
      Object.defineProperty(globalThis, "localStorage", originalDescriptor);
    } else {
      delete (globalThis as { localStorage?: unknown }).localStorage;
    }
  });

  it("effectue un aller-retour saveDraft / loadDraft et renseigne savedAt", () => {
    const before = Date.now();
    const draft: Draft = {
      version: 1,
      savedAt: 0,
      elements: [{ id: "el-1", name: "logo.png" }],
      settings: { mirror: true, depthLevel: 60 },
    };

    const status = saveDraft(draft);
    const after = Date.now();

    expect(status).toBe("ok");
    expect(globalThis.localStorage.getItem(DRAFT_STORAGE_KEY)).not.toBeNull();

    const loaded = loadDraft();
    expect(loaded).not.toBeNull();
    expect(loaded?.version).toBe(1);
    expect(loaded?.elements).toEqual(draft.elements);
    expect(loaded?.settings).toEqual(draft.settings);
    expect(loaded?.savedAt).toBeGreaterThanOrEqual(before);
    expect(loaded?.savedAt).toBeLessThanOrEqual(after);
  });

  it("renvoie null quand aucun brouillon n'existe", () => {
    expect(loadDraft()).toBeNull();
  });

  it("renvoie null si le JSON est corrompu", () => {
    globalThis.localStorage.setItem(DRAFT_STORAGE_KEY, "{json-invalide");
    expect(loadDraft()).toBeNull();
  });

  it("renvoie null si la forme du brouillon est invalide", () => {
    globalThis.localStorage.setItem(
      DRAFT_STORAGE_KEY,
      JSON.stringify({ version: 2, savedAt: 123, elements: [], settings: {} }),
    );
    expect(loadDraft()).toBeNull();

    globalThis.localStorage.setItem(
      DRAFT_STORAGE_KEY,
      JSON.stringify({ version: 1, savedAt: 123, elements: "pas-un-tableau", settings: {} }),
    );
    expect(loadDraft()).toBeNull();

    globalThis.localStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(["tableau"]));
    expect(loadDraft()).toBeNull();
  });

  it("renvoie 'trop-gros' quand setItem lève une erreur de quota", () => {
    setGlobalStorage(
      createMemoryStorage(() => {
        throw new DOMException("Quota dépassé", "QuotaExceededError");
      }),
    );

    const status = saveDraft({
      version: 1,
      savedAt: 0,
      elements: [{ id: "el-1" }],
      settings: {},
    });

    expect(status).toBe("trop-gros");
  });

  it("renvoie 'indisponible' si localStorage est absent ou protégé", () => {
    setGlobalStorage(undefined);
    expect(
      saveDraft({ version: 1, savedAt: 0, elements: [], settings: {} }),
    ).toBe("indisponible");
    expect(loadDraft()).toBeNull();

    Object.defineProperty(globalThis, "localStorage", {
      get() {
        throw new DOMException("Accès refusé", "SecurityError");
      },
      configurable: true,
    });
    expect(
      saveDraft({ version: 1, savedAt: 0, elements: [], settings: {} }),
    ).toBe("indisponible");
    expect(loadDraft()).toBeNull();
  });

  it("efface le brouillon avec clearDraft", () => {
    saveDraft({
      version: 1,
      savedAt: 0,
      elements: [{ id: "el-1" }],
      settings: { mirror: false },
    });
    expect(loadDraft()).not.toBeNull();

    clearDraft();
    expect(loadDraft()).toBeNull();
    expect(globalThis.localStorage.getItem(DRAFT_STORAGE_KEY)).toBeNull();
  });
});
