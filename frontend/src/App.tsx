// App.tsx : page principale de Patapps LaserCut (UX unifiée en 3 étapes).
//
//   1 · COMPOSER : une seule liste d'« éléments » (PNG/JPG/SVG/PDF), chacun
//       gravé ou découpé à sa position/taille propre (plus d'« image
//       principale » distincte des « calques »).
//   2 · RÉGLER  : matériau + profondeur (si gravure), découpe + œillets (si
//       découpe), texte / repères / bibliothèque repliés.
//   3 · LANCER  : connexion, préparation, exécution ; jog / console / outils
//       avancés repliés.
//
// Le JobSpec envoyé au backend passe TOUT par `layers` (image_b64 reste null,
// op="engrave" pour émettre le texte global ; les découpes viennent des
// éléments). Les anciens projets (image principale) sont migrés en éléments au
// chargement.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import * as api from "./api/client";
import { useMachine } from "./hooks/useMachine";
import { clearDraft, loadDraft, saveDraft } from "./lib/autosave";
import type { Draft } from "./lib/autosave";
import { depthToParams } from "./lib/depth";
import { BED_SIZE_MM } from "./lib/units";
import { EASY_MODES, applyEasyModeToLayer } from "./lib/easyModes";
import type { EasyModeId } from "./lib/easyModes";
import { gridPositions } from "./lib/grid";

import type {
  ConnectionConfig,
  CutParams,
  EngraveOpts,
  EngraveParams,
  ImageAdjust,
  JobLayer,
  JobSpec,
  Layer,
  LayerKind,
  MaterialOp,
  MaterialPreset,
  OpKind,
  Placement,
  HoleSpec,
  PreparedJob,
  Project,
  ProjectSave,
  RefImage,
  RefShape,
  RefShapeKind,
  TextSpec,
} from "./types";

import { ElementsPanel } from "./components/ElementsPanel";
import { EasyModes } from "./components/EasyModes";
import { RefImageControl } from "./components/RefImageControl";
import { CameraPanel } from "./components/CameraPanel";
import { prepareCameraFrameTest } from "./api/client";
import { RefShapesControl } from "./components/RefShapesControl";
import { MaterialPresets } from "./components/MaterialPresets";
import { DepthControl } from "./components/DepthControl";
import { CutControl } from "./components/CutControl";
import { TextControl } from "./components/TextControl";
import { PreviewCanvas } from "./components/PreviewCanvas";
import { ConnectionPanel } from "./components/ConnectionPanel";
import { StatusBar } from "./components/StatusBar";
import { JogPad } from "./components/JogPad";
import { JobControls } from "./components/JobControls";
import { MachineAlerts } from "./components/MachineAlerts";
import { FloatingStop } from "./components/FloatingStop";
import { GrblConsole } from "./components/GrblConsole";
import { ConfirmRunModal } from "./components/ConfirmRunModal";
import { HelpModal } from "./components/HelpModal";
import { ToolpathViewer } from "./components/ToolpathViewer";
import { ToolsPanel } from "./components/ToolsPanel";
import { HistoryPanel } from "./components/HistoryPanel";
import { ProjectsPanel } from "./components/ProjectsPanel";

// --- Valeurs par défaut (miroir des modèles pydantic §2) -------------------

const DEFAULT_ADJUST: ImageAdjust = {
  brightness: 0,
  contrast: 0,
  gamma: 1.0,
  sharpen: 0,
  invert: false,
  dither: "floyd_steinberg",
  threshold: 128,
};

// Réglages fidélité/rendu par défaut (mode auto, overscan auto, pas de décalage).
const DEFAULT_ENGRAVE_OPTS: EngraveOpts = {
  laser_mode: "auto",
  bidirectional: true,
  overscan_mm: 2.0,
  auto_overscan: true,
  accel_mm_s2: 300,
  bidir_offset_mm: 0,
  skip_white_mm: 4.0,
};

// Placement neutre : sert au JobSpec (champ requis, inutilisé en mode éléments)
// et au TextControl (référence = la zone entière).
const ZONE_PLACEMENT: Placement = {
  x_mm: 0,
  y_mm: 0,
  width_mm: 100,
  height_mm: 100,
  rotation_deg: 0,
};

const DEFAULT_CONNECTION: ConnectionConfig = {
  transport: "tcp",
  host: "192.168.4.1",
  port: 23,
  serial_device: null,
  baud: 115200,
};

// MaterialOp neutre servant d'ancrage quand aucun preset n'est sélectionné.
const NEUTRAL_OP: MaterialOp = {
  kind: "engrave",
  power: 100,
  speed: 3000,
  passes: 1,
  line_interval_mm: 0.1,
  laser_mode: "M4",
  air_assist: false,
  notes: "",
};

// Paramètres de découpe par défaut (miroir des défauts backend CutParams).
const DEFAULT_CUT: CutParams = {
  power: 100,
  speed: 350,
  passes: 3,
  laser_mode: "M3",
  margin_mm: 0,
  threshold: 250,
  simplify_mm: 0.3,
  smoothing: 2,
  shape: "silhouette",
  corner_radius_mm: 4,
  auto_eyelet: false,
  auto_eyelet_diameter_mm: 2.5,
  auto_eyelet_ring_mm: 2.0,
  tabs: 0,
  tab_width_mm: 1.0,
};

// Texte gravé par défaut (désactivé : texte vide).
const DEFAULT_TEXT: TextSpec = { text: "", x_mm: 10, y_mm: 6, height_mm: 8, bold: false };

// Trou d'accroche manuel par défaut (désactivé).
const DEFAULT_HOLE: HoleSpec = {
  kind: "none",
  x_mm: 50,
  y_mm: 90,
  diameter_mm: 4,
  slot_length_mm: 12,
  slot_width_mm: 3,
  angle_deg: 0,
  integrate: false,
  ring_mm: 2.5,
};

// Délai de debounce avant d'appeler le backend pour les aperçus (ms).
const PREVIEW_DEBOUNCE_MS = 350;

// Délai de debounce avant d'enregistrer le brouillon automatique (ms).
const AUTOSAVE_DEBOUNCE_MS = 1500;

// Extrait la partie base64 d'une data URL (sépare l'en-tête "data:...;base64,").
function stripDataUrl(dataUrl: string): string {
  const comma = dataUrl.indexOf(",");
  return comma >= 0 ? dataUrl.slice(comma + 1) : dataUrl;
}

// Lit un fichier en data URL (base64) côté navigateur.
function readFileAsDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Lecture du fichier impossible"));
    reader.readAsDataURL(file);
  });
}

// Détecte le type d'une source importée d'après son MIME / extension.
function detectLayerKind(file: File): LayerKind {
  const n = file.name.toLowerCase();
  if (file.type === "application/pdf" || n.endsWith(".pdf")) return "pdf";
  if (file.type === "image/svg+xml" || n.endsWith(".svg")) return "svg";
  if (n.endsWith(".dxf")) return "dxf"; // pas de MIME fiable pour le DXF
  return "raster";
}

// Identifiant unique (crypto.randomUUID si dispo, sinon repli horodaté).
function genId(prefix: string): string {
  return typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `${prefix}${Date.now()}${Math.round(Math.random() * 1e6)}`;
}

// Taille max (px) du canvas d'aperçu : adaptée à 45vh sur mobile (< lg = 1024px)
// pour rester lisible dans la zone sticky, 480 px sur grand écran.
function computePreviewSize(): number {
  if (typeof window === "undefined" || window.innerWidth >= 1024) return 480;
  return Math.max(220, Math.min(480, Math.floor(window.innerHeight * 0.45) - 68));
}

// Projette un élément frontend (Layer) vers le modèle backend (JobLayer), en
// retirant les champs d'aperçu (previewPng/polygons, jamais renvoyés au serveur).
function toJobLayer(l: Layer): JobLayer {
  return {
    id: l.id,
    data_b64: l.data_b64,
    kind: l.kind,
    op: l.op,
    cut_shape: l.cut_shape,
    engrave_mode: l.engrave_mode,
    relief_levels: l.relief_levels,
    relief_invert: l.relief_invert,
    placement: l.placement,
    adjust: l.adjust,
    pdf_page: l.pdf_page,
    name: l.name,
    pdf_pages: l.pdf_pages,
    auto_eyelet: l.auto_eyelet,
    auto_eyelet_diameter_mm: l.auto_eyelet_diameter_mm,
    auto_eyelet_ring_mm: l.auto_eyelet_ring_mm,
  };
}

// Normalise un élément sérialisé (projet ou brouillon) en Layer frontend prêt à
// recalculer ses aperçus, en complétant les champs manquants par défaut.
function migrateJobLayer(jl: Partial<JobLayer>): Layer {
  return {
    id: typeof jl.id === "string" && jl.id ? jl.id : genId("l"),
    data_b64: typeof jl.data_b64 === "string" ? jl.data_b64 : "",
    kind: jl.kind ?? "raster",
    op: jl.op ?? "engrave",
    placement: {
      ...ZONE_PLACEMENT,
      ...(jl.placement && typeof jl.placement === "object" ? jl.placement : {}),
    },
    adjust: {
      ...DEFAULT_ADJUST,
      ...(jl.adjust && typeof jl.adjust === "object" ? jl.adjust : {}),
    },
    pdf_page: typeof jl.pdf_page === "number" ? jl.pdf_page : 0,
    name: typeof jl.name === "string" ? jl.name : "",
    pdf_pages: typeof jl.pdf_pages === "number" ? jl.pdf_pages : 1,
    // Défauts pour les projets/brouillons sauvegardés avant l'œillet / la forme par calque.
    cut_shape: jl.cut_shape ?? "silhouette",
    engrave_mode: jl.engrave_mode ?? "normal",
    relief_levels: jl.relief_levels ?? 6,
    relief_invert: jl.relief_invert ?? false,
    auto_eyelet: jl.auto_eyelet ?? false,
    auto_eyelet_diameter_mm: jl.auto_eyelet_diameter_mm ?? 2.5,
    auto_eyelet_ring_mm: jl.auto_eyelet_ring_mm ?? 2.0,
    previewPng: null,
    previewPx: null,
    polygons: null,
  };
}

// Formate l'horodatage d'un brouillon en HH:MM (heure locale).
function formatDraftTime(epochMs: number): string {
  if (!Number.isFinite(epochMs) || epochMs <= 0) return "--:--";
  const d = new Date(epochMs);
  if (Number.isNaN(d.getTime())) return "--:--";
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

// Étiquette de numéro d'étape (1 · Composer, 2 · Régler, 3 · Lancer).
function StepLabel({ n, label }: { n: number; label: string }) {
  return (
    <div className="flex items-center gap-2 pt-1">
      <span className="flex h-5 w-5 items-center justify-center rounded-full bg-cyan-700 text-[11px] font-bold text-white">
        {n}
      </span>
      <span className="text-xs font-semibold uppercase tracking-wide text-slate-400">{label}</span>
    </div>
  );
}

export default function App(): JSX.Element {
  // --- Hook machine (WebSocket temps réel) ---------------------------------
  const machine = useMachine();

  // --- État haut niveau ----------------------------------------------------
  // LA liste unifiée des éléments posés sur la plaque (images / SVG / PDF).
  const [elements, setElements] = useState<Layer[]>([]);
  const [selectedElementId, setSelectedElementId] = useState<string | null>(null);
  // Dernier élément supprimé et sa position d'origine (annulation temporaire).
  const [lastRemoved, setLastRemoved] = useState<{ layer: Layer; index: number } | null>(null);

  const [presets, setPresets] = useState<MaterialPreset[]>([]);
  const [selectedPresetId, setSelectedPresetId] = useState<string | null>(null);
  // Miroir gauche/droite de toute la composition (face arrière d'une plaque transparente).
  const [mirror, setMirror] = useState(false);
  // Mode facile actif (LED et rétroéclairage), ou null si aucun.
  const [easyMode, setEasyMode] = useState<EasyModeId | null>(null);
  // Vrai une fois la config de connexion ENREGISTRÉE chargée : « Connecter » attend ce
  // chargement (sinon un clic rapide utiliserait l'adresse par défaut, pas la tienne).
  const [connectionLoaded, setConnectionLoaded] = useState(false);

  // Niveau de profondeur (curseur 0..100). 50 = preset exact (cf. lib/depth).
  const [depthLevel, setDepthLevel] = useState<number>(50);

  // Paramètres de découpe partagés par tous les éléments découpés.
  const [cutParams, setCutParams] = useState<CutParams>(DEFAULT_CUT);

  // Trou d'accroche manuel (œillet unique) optionnel.
  const [hole, setHole] = useState<HoleSpec>(DEFAULT_HOLE);

  // Texte gravé optionnel.
  const [text, setText] = useState<TextSpec>(DEFAULT_TEXT);

  // Réglages fidélité/rendu (mode laser, overscan auto, compensation bidir).
  const [engraveOpts, setEngraveOpts] = useState<EngraveOpts>(DEFAULT_ENGRAVE_OPTS);

  // Dernier job lancé (pour « Refaire le dernier »).
  const [lastRunGcodeId, setLastRunGcodeId] = useState<string | null>(null);

  // Clé de rechargement de l'historique : incrémentée à chaque fin de job.
  const [historyKey, setHistoryKey] = useState(0);
  const wasRunningRef = useRef(machine.progress.running);
  useEffect(() => {
    if (wasRunningRef.current && !machine.progress.running) {
      setHistoryKey((k) => k + 1);
    }
    wasRunningRef.current = machine.progress.running;
  }, [machine.progress.running]);

  // Image de référence (calque d'alignement) : purement visuelle, JAMAIS dans le job.
  const [refImage, setRefImage] = useState<RefImage | null>(null);
  // Dernière photo caméra posée en fond d'aperçu (pour savoir si le calque vient de la caméra).
  const [camPhotoUrl, setCamPhotoUrl] = useState<string | null>(null);

  // Formes de référence (rectangle / rond) : repères géométriques, JAMAIS gravés.
  const [refShapes, setRefShapes] = useState<RefShape[]>([]);

  // Échelle de la règle de l'aperçu (pas des graduations, en mm).
  const [rulerStepMm, setRulerStepMm] = useState<number>(20);
  // Côté max (px) du canvas d'aperçu (adapté à 45vh sur mobile).
  const [previewSizePx, setPreviewSizePx] = useState<number>(computePreviewSize);
  useEffect(() => {
    const onResize = () => setPreviewSizePx(computePreviewSize());
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // Configuration de connexion mémorisée localement.
  const [connection, setConnection] = useState<ConnectionConfig>(DEFAULT_CONNECTION);

  // Job préparé (gcode_id + métadonnées) ; invalidé dès qu'une entrée change.
  const [preparedJob, setPreparedJob] = useState<PreparedJob | null>(null);
  const [preparing, setPreparing] = useState(false);

  // Modale de simulation du tracé G-code réel ; fermée si le job est invalidé.
  const [toolpathOpen, setToolpathOpen] = useState(false);
  useEffect(() => {
    if (preparedJob === null) setToolpathOpen(false);
  }, [preparedJob]);
  const handleCloseToolpath = useCallback(() => setToolpathOpen(false), []);

  // Modale d'aide intégrée.
  const [helpOpen, setHelpOpen] = useState(false);

  // Options de lancement (homing forcé par défaut, cadrage optionnel).
  const [homeBefore, setHomeBefore] = useState(true);
  const [frameBefore, setFrameBefore] = useState(false);
  const [framePower, setFramePower] = useState(5);

  // Modale de confirmation avant tout tir laser.
  const [pendingRun, setPendingRun] = useState<{
    title: string;
    gcodeId: string;
    prepared: PreparedJob | null;
    homeBefore: boolean;
    frameBefore?: boolean;
    framePower?: number;
    isMainJob?: boolean;
  } | null>(null);

  // Message d'erreur global (appels REST échoués, etc.).
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Brouillon automatique détecté au premier rendu (en attente de choix utilisateur).
  const [pendingDraft, setPendingDraft] = useState<Draft | null>(() => {
    const draft = loadDraft();
    const draftText = draft?.settings?.text as { text?: unknown } | undefined;
    const hasText = typeof draftText?.text === "string" && draftText.text.trim() !== "";
    return draft && (draft.elements.length > 0 || hasText) ? draft : null;
  });
  // Évite de répéter l'avertissement de quota localStorage à chaque frappe.
  const quotaWarnedRef = useRef(false);

  // --- Preset / paramètres dérivés -----------------------------------------
  const selectedPreset = useMemo<MaterialPreset | null>(
    () => presets.find((p) => p.id === selectedPresetId) ?? null,
    [presets, selectedPresetId],
  );

  // Opération de référence pour le mapping profondeur->params (gravure).
  const referenceOp = useMemo<MaterialOp>(() => {
    const engraveOp = selectedPreset?.ops.find((o) => o.kind === "engrave");
    return engraveOp ?? NEUTRAL_OP;
  }, [selectedPreset]);

  // Paramètres de gravure résultants : profondeur (preset) + réglages fidélité.
  const params = useMemo<EngraveParams>(
    () => ({ ...depthToParams(depthLevel, referenceOp), ...engraveOpts }),
    [depthLevel, referenceOp, engraveOpts],
  );

  // Réglages courants projetés en MaterialOp (pour « créer un preset depuis les
  // réglages actuels »).
  const currentEngraveOp = useMemo<MaterialOp>(
    () => ({
      kind: "engrave",
      power: params.power,
      speed: params.speed,
      passes: params.passes,
      line_interval_mm: params.line_interval_mm,
      laser_mode: params.laser_mode,
      air_assist: false,
      notes: "",
    }),
    [params],
  );
  const currentCutOp = useMemo<MaterialOp>(
    () => ({
      kind: "cut",
      power: cutParams.power,
      speed: cutParams.speed,
      passes: cutParams.passes,
      line_interval_mm: 0.1,
      laser_mode: cutParams.laser_mode,
      air_assist: false,
      notes: "",
    }),
    [cutParams],
  );

  // Y a-t-il de la gravure / de la découpe dans le job ? (pilote l'affichage.)
  // engrave_cut compte dans les DEUX.
  const hasEngrave = elements.some((l) => l.op !== "cut") || text.text.trim() !== "";
  const hasCut = elements.some((l) => l.op !== "engrave") || hole.kind !== "none";

  // Op « d'affichage » (modale de confirmation / sauvegarde) : le JobSpec réel
  // envoie toujours op="engrave" et porte les découpes dans les éléments.
  const opForDisplay: OpKind = hasCut ? (hasEngrave ? "engrave_cut" : "cut") : "engrave";

  // Signature « job » des éléments (EXCLUT les aperçus) : reste stable tant que
  // le contenu gravable/découpable ne change pas -> évite d'invalider le job
  // préparé à chaque arrivée d'aperçu.
  const layersSig = useMemo(
    () =>
      JSON.stringify(
        elements.map((l) => ({
          i: l.id,
          k: l.kind,
          o: l.op,
          p: l.pdf_page,
          n: l.data_b64.length,
          pl: l.placement,
          a: l.adjust,
          e: l.auto_eyelet,
          ed: l.auto_eyelet_diameter_mm,
          er: l.auto_eyelet_ring_mm,
          cs: l.cut_shape,
          em: l.engrave_mode,
          rl: l.relief_levels,
          ri: l.relief_invert,
        })),
      ),
    [elements],
  );
  // Éléments au format backend, recalculés seulement quand la signature change.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const jobLayers = useMemo<JobLayer[]>(() => elements.map(toJobLayer), [layersSig]);

  // Éléments sérialisables pour le brouillon (exclut les aperçus, inclut nom/pages).
  const draftElementsSig = useMemo(
    () => JSON.stringify(elements.map((l) => [l.id, l.name, l.pdf_pages])),
    [elements],
  );
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const draftElements = useMemo<JobLayer[]>(() => elements.map(toJobLayer), [layersSig, draftElementsSig]);

  // Sauvegarde automatique débouncée (1,5 s) dans localStorage.
  // Suspendue tant que l'utilisateur n'a pas choisi Reprendre / Ignorer.
  useEffect(() => {
    if (pendingDraft !== null) return;
    const timer = setTimeout(() => {
      if (draftElements.length === 0 && text.text.trim() === "") {
        clearDraft();
        return;
      }
      const status = saveDraft({
        version: 1,
        savedAt: Date.now(),
        elements: draftElements,
        settings: {
          cutParams,
          hole,
          text,
          mirror,
          selectedPresetId,
          depthLevel,
          engraveOpts,
        },
      });
      if (status === "trop-gros" && !quotaWarnedRef.current) {
        quotaWarnedRef.current = true;
        setErrorMsg(
          "Composition trop lourde pour la sauvegarde automatique : pense à l'enregistrer dans la bibliothèque.",
        );
      }
    }, AUTOSAVE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [pendingDraft, draftElements, cutParams, hole, text, mirror, selectedPresetId, depthLevel, engraveOpts]);

  // --- JobSpec dérivée (envoyée au backend pour prepare) -------------------
  // op="engrave" : émet le texte global ; les découpes viennent des éléments
  // (op="cut" par élément) et du trou manuel, gérés par le corps « layers ».
  const jobSpec = useMemo<JobSpec>(
    () => ({
      image_b64: null,
      layers: jobLayers,
      adjust: DEFAULT_ADJUST,
      placement: ZONE_PLACEMENT,
      op: "engrave",
      params,
      cut: cutParams,
      hole,
      text,
      s_max: 1000,
      return_home: true,
      mirror,
    }),
    [jobLayers, params, cutParams, hole, text, mirror],
  );

  // --- État courant sauvegardable (bibliothèque) ---------------------------
  const currentSave = useMemo<ProjectSave | null>(() => {
    if (elements.length === 0) return null;
    return {
      name: "",
      image_b64: "",
      adjust: DEFAULT_ADJUST,
      placement: ZONE_PLACEMENT,
      op: opForDisplay,
      depth_level: depthLevel,
      preset_id: selectedPresetId,
      cut: cutParams,
      hole,
      text,
      ref_image: refImage,
      layers: jobLayers,
      s_max: 1000,
      mirror,
    };
  }, [elements.length, jobLayers, opForDisplay, depthLevel, selectedPresetId, cutParams, hole, text, refImage, mirror]);

  // --- Chargement initial des presets + config connexion -------------------
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const list = await api.getPresets();
        if (!cancelled) setPresets(list);
      } catch (e) {
        if (!cancelled) {
          setErrorMsg(e instanceof Error ? e.message : "Chargement des presets impossible");
        }
      }
      try {
        const conn = await api.getConnection();
        if (!cancelled) setConnection(conn.config);
      } catch {
        // Config absente : on garde les valeurs par défaut (non bloquant).
      } finally {
        if (!cancelled) setConnectionLoaded(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Quand on change de preset : si une op de découpe existe, pré-remplit les
  // paramètres de découpe (puissance/vitesse/passes/mode) depuis le preset.
  useEffect(() => {
    const cutOp = selectedPreset?.ops.find((o) => o.kind === "cut");
    if (cutOp) {
      setCutParams((c) => ({
        ...c,
        power: cutOp.power,
        speed: cutOp.speed,
        passes: cutOp.passes,
        laser_mode: cutOp.laser_mode,
      }));
    }
  }, [selectedPreset]);

  // --- Aperçus des éléments (débouncé) : gravure -> PNG, découpe -> polygones ---
  const layerPreviewSeq = useRef<Map<string, number>>(new Map());
  const lastPreviewSig = useRef<Map<string, string>>(new Map());
  const pendingPreviewSig = useRef<Map<string, string>>(new Map());
  useEffect(() => {
    const currentIds = new Set(elements.map((l) => l.id));
    for (const id of [...lastPreviewSig.current.keys()]) {
      if (!currentIds.has(id)) lastPreviewSig.current.delete(id);
    }
    for (const id of [...pendingPreviewSig.current.keys()]) {
      if (!currentIds.has(id)) pendingPreviewSig.current.delete(id);
    }
    for (const id of [...layerPreviewSeq.current.keys()]) {
      if (!currentIds.has(id)) layerPreviewSeq.current.delete(id);
    }
    if (elements.length === 0) return;

    const previewSigFor = (l: Layer): string => {
      const wantsEngrave = l.op !== "cut";
      const wantsCut = l.op !== "engrave";
      return JSON.stringify({
        i: l.id,
        k: l.kind,
        o: l.op,
        p: l.pdf_page,
        n: l.data_b64.length,
        pl: l.placement,
        a: l.adjust,
        e: l.auto_eyelet,
        ed: l.auto_eyelet_diameter_mm,
        er: l.auto_eyelet_ring_mm,
        cs: l.cut_shape,
        em: l.engrave_mode,
        rl: l.relief_levels,
        ri: l.relief_invert,
        li: wantsEngrave ? params.line_interval_mm : null,
        ct: wantsCut || l.engrave_mode === "trace" ? cutParams.threshold : null,
        cm: wantsCut ? cutParams.margin_mm : null,
        csim: wantsCut ? cutParams.simplify_mm : null,
        csm: wantsCut || l.engrave_mode === "trace" ? cutParams.smoothing : null,
        sb: wantsCut && cutParams.tabs_target === "islands" ? [cutParams.tabs, cutParams.tab_width_mm] : null,
      });
    };

    // Si un élément a perdu son aperçu (ex. rechargement d'un projet avec mêmes ids),
    // on oublie sa signature mémorisée pour forcer son recalcul.
    for (const l of elements) {
      const wantsEngrave = l.op !== "cut";
      const wantsCut = l.op !== "engrave";
      const hasPreview =
        (!wantsEngrave || l.previewPng !== null) && (!wantsCut || l.polygons !== null);
      if (!hasPreview && lastPreviewSig.current.get(l.id) === previewSigFor(l)) {
        lastPreviewSig.current.delete(l.id);
      }
    }

    const timer = setTimeout(() => {
      elements.forEach((l) => {
        const sig = previewSigFor(l);
        if (
          lastPreviewSig.current.get(l.id) === sig ||
          pendingPreviewSig.current.get(l.id) === sig
        ) {
          return;
        }

        const seq = (layerPreviewSeq.current.get(l.id) ?? 0) + 1;
        layerPreviewSeq.current.set(l.id, seq);
        lastPreviewSig.current.delete(l.id);
        pendingPreviewSig.current.set(l.id, sig);

        // engrave_cut = les deux aperçus (image gravée ET contours de découpe).
        const wantsEngrave = l.op !== "cut";
        const wantsCut = l.op !== "engrave";
        let pending = (wantsEngrave ? 1 : 0) + (wantsCut ? 1 : 0);
        let failed = false;

        const markDone = (ok: boolean): boolean => {
          if (!ok) failed = true;
          pending -= 1;
          const stillLoading = pending > 0;
          if (!stillLoading) {
            pendingPreviewSig.current.delete(l.id);
            if (!failed) lastPreviewSig.current.set(l.id, sig);
          }
          return stillLoading;
        };

        // Purge immédiate du volet non concerné et passage en chargement.
        setElements((prev) =>
          prev.map((x) => {
            if (x.id !== l.id) return x;
            return {
              ...x,
              polygons: wantsCut ? x.polygons : null,
              previewPng: wantsEngrave ? x.previewPng : null,
              previewPx: wantsEngrave ? x.previewPx : null,
              previewLoading: pending > 0,
              previewError: null,
            };
          }),
        );
        if (wantsEngrave) {
          void (async () => {
            try {
              const res = await api.layerProcess({
                data_b64: l.data_b64,
                kind: l.kind,
                adjust: l.adjust,
                width_mm: l.placement.width_mm,
                height_mm: l.placement.height_mm,
                line_interval_mm: params.line_interval_mm,
                pdf_page: l.pdf_page,
                rotation_deg: l.placement.rotation_deg ?? 0,
                threshold: cutParams.threshold,
                smoothing: cutParams.smoothing,
                engrave_mode: l.engrave_mode,
                relief_levels: l.relief_levels,
                relief_invert: l.relief_invert,
              });
              if (seq !== layerPreviewSeq.current.get(l.id)) return;
              const stillLoading = markDone(true);
              setElements((prev) =>
                prev.map((x) =>
                  x.id === l.id
                    ? {
                        ...x,
                        previewPng: res.preview_png_b64,
                        previewPx: { w: res.px_w, h: res.px_h },
                        previewLoading: stillLoading,
                      }
                    : x,
                ),
              );
            } catch (e) {
              if (seq !== layerPreviewSeq.current.get(l.id)) return;
              const stillLoading = markDone(false);
              const msg = e instanceof Error && e.message ? e.message : "Aperçu indisponible";
              setElements((prev) =>
                prev.map((x) =>
                  x.id === l.id ? { ...x, previewLoading: stillLoading, previewError: msg } : x,
                ),
              );
            }
          })();
        }
        if (wantsCut) {
          void (async () => {
            try {
              const polys = await api.layerContour({
                data_b64: l.data_b64,
                kind: l.kind,
                cut_shape: l.cut_shape,
                x_mm: l.placement.x_mm,
                y_mm: l.placement.y_mm,
                width_mm: l.placement.width_mm,
                height_mm: l.placement.height_mm,
                threshold: cutParams.threshold,
                margin_mm: cutParams.margin_mm,
                simplify_mm: cutParams.simplify_mm,
                smoothing: cutParams.smoothing,
                pdf_page: l.pdf_page,
                rotation_deg: l.placement.rotation_deg ?? 0,
                stencil_bridges: cutParams.tabs_target === "islands" ? cutParams.tabs ?? 0 : 0,
                bridge_mm: cutParams.tab_width_mm ?? 1,
                auto_eyelet: l.auto_eyelet,
                auto_eyelet_diameter_mm: l.auto_eyelet_diameter_mm,
                auto_eyelet_ring_mm: l.auto_eyelet_ring_mm,
              });
              if (seq !== layerPreviewSeq.current.get(l.id)) return;
              const stillLoading = markDone(true);
              setElements((prev) =>
                prev.map((x) =>
                  x.id === l.id ? { ...x, polygons: polys, previewLoading: stillLoading } : x,
                ),
              );
            } catch (e) {
              if (seq !== layerPreviewSeq.current.get(l.id)) return;
              const stillLoading = markDone(false);
              const msg = e instanceof Error && e.message ? e.message : "Aperçu indisponible";
              setElements((prev) =>
                prev.map((x) =>
                  x.id === l.id ? { ...x, previewLoading: stillLoading, previewError: msg } : x,
                ),
              );
            }
          })();
        }
      });
    }, PREVIEW_DEBOUNCE_MS);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    layersSig,
    params.line_interval_mm,
    cutParams.threshold,
    cutParams.margin_mm,
    cutParams.simplify_mm,
    cutParams.smoothing,
    cutParams.tabs,
    cutParams.tab_width_mm,
    cutParams.tabs_target,
  ]);

  // Toute modification d'une entrée du job invalide la préparation précédente.
  // `specVersion` sert aussi à jeter une préparation arrivée APRÈS une modif
  // (sinon l'ancien G-code redevenait « prêt » et pouvait être lancé).
  const specVersion = useRef(0);
  useEffect(() => {
    specVersion.current += 1;
    setPreparedJob(null);
    // Une confirmation « Lancer le job » ouverte ne correspond plus au projet.
    setPendingRun((p) => (p?.isMainJob ? null : p));
  }, [jobSpec]);

  // --- Handlers éléments ----------------------------------------------------

  // Ajout d'un fichier : lit la source, détecte le type, interroge le backend
  // pour le nb de pages (PDF) + ratio naturel, puis pose un élément centré (~40 mm).
  const handleAddElement = useCallback(async (file: File) => {
    try {
      const dataUrl = await readFileAsDataUrl(file);
      const b64 = stripDataUrl(dataUrl);
      const kind = detectLayerKind(file);
      let pages = 1;
      let aspect = 1;
      try {
        const info = await api.sourceInfo({ data_b64: b64, kind });
        pages = info.pages > 0 ? info.pages : 1;
        aspect = info.aspect > 0 ? info.aspect : 1;
      } catch {
        // Métadonnées indisponibles : ratio neutre, 1 page.
      }
      let w = 40;
      let h = w / aspect;
      if (h > 80) { h = 80; w = h * aspect; }
      if (w > 80) { w = 80; h = w / aspect; }
      const r1 = (v: number) => Math.round(v * 10) / 10;
      const id = genId("l");
      const rawElement: Layer = {
        id,
        data_b64: b64,
        kind,
        op: "engrave",
        cut_shape: "silhouette",
        engrave_mode: "normal",
        relief_levels: 6,
        relief_invert: false,
        placement: {
          x_mm: r1((100 - w) / 2),
          y_mm: r1((100 - h) / 2),
          width_mm: r1(w),
          height_mm: r1(h),
          rotation_deg: 0,
        },
        adjust: DEFAULT_ADJUST,
        pdf_page: 0,
        name: file.name,
        pdf_pages: pages,
        auto_eyelet: false,
        auto_eyelet_diameter_mm: 2.5,
        auto_eyelet_ring_mm: 2.0,
        previewPng: null,
        previewPx: null,
        polygons: null,
      };
      const activeMode = easyMode ? EASY_MODES.find((m) => m.id === easyMode) : undefined;
      const element: Layer = activeMode ? applyEasyModeToLayer(rawElement, activeMode) : rawElement;
      setElements((prev) => [...prev, element]);
      setSelectedElementId(id);
      setErrorMsg(null);
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Fichier illisible");
    }
  }, [easyMode]);

  const handleApplyEasyMode = useCallback((id: EasyModeId) => {
    const mode = EASY_MODES.find((m) => m.id === id);
    if (!mode) return;
    setSelectedPresetId(mode.presetId);
    setMirror(mode.mirror);
    setElements((prev) => prev.map((l) => applyEasyModeToLayer(l, mode)));
    setEasyMode(id);
  }, []);

  const updateElement = useCallback((id: string, patch: Partial<Layer>) => {
    setElements((prev) => prev.map((l) => (l.id === id ? { ...l, ...patch } : l)));
  }, []);

  // Fait disparaître le bandeau d'annulation après 8 secondes.
  useEffect(() => {
    if (!lastRemoved) return;
    const timer = setTimeout(() => setLastRemoved(null), 8000);
    return () => clearTimeout(timer);
  }, [lastRemoved]);

  const removeElement = useCallback(
    (id: string) => {
      const idx = elements.findIndex((l) => l.id === id);
      if (idx === -1) return;
      const removed = elements[idx];
      setElements((prev) => prev.filter((l) => l.id !== id));
      setSelectedElementId((cur) => (cur === id ? null : cur));
      setLastRemoved({ layer: removed, index: idx });
    },
    [elements],
  );

  const undoRemoveElement = useCallback(() => {
    if (!lastRemoved) return;
    const { layer, index } = lastRemoved;
    setElements((prev) => {
      if (prev.some((l) => l.id === layer.id)) return prev;
      const next = [...prev];
      const pos = Math.max(0, Math.min(index, next.length));
      next.splice(pos, 0, layer);
      return next;
    });
    setSelectedElementId(layer.id);
    setLastRemoved(null);
  }, [lastRemoved]);

  // Duplique un élément (copie décalée de 5 mm, pratique pour les paires).
  const duplicateElement = useCallback((id: string) => {
    setElements((prev) => {
      const src = prev.find((l) => l.id === id);
      if (!src) return prev;
      const nid = genId("l");
      const dx = Math.min(5, Math.max(0, 100 - src.placement.width_mm - src.placement.x_mm));
      const copy: Layer = {
        ...src,
        id: nid,
        name: src.name ? `${src.name} (copie)` : "copie",
        placement: { ...src.placement, x_mm: Math.round((src.placement.x_mm + dx) * 10) / 10 },
        previewLoading: false,
        previewError: null,
      };
      setSelectedElementId(nid);
      return [...prev, copy];
    });
  }, []);

  // Raccourcis clavier sur l'élément sélectionné (hors saisie dans un champ) :
  // flèches = déplacer 1 mm (Maj : 10 mm, Alt : 0,1 mm), Suppr = retirer
  // (annulable), Ctrl+D = dupliquer. Bornés à la plaque 100 × 100 mm.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!selectedElementId || pendingRun !== null) return;
      // Une fenêtre (confirmation, tracé, éditeur de preset…) est ouverte : pas de raccourci.
      if (document.querySelector('[aria-modal="true"], .fixed.inset-0')) return;
      const el = e.target as HTMLElement | null;
      if (el && (el.isContentEditable || ["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName))) return;
      const sel = elements.find((l) => l.id === selectedElementId);
      if (!sel) return;
      const step = e.shiftKey ? 10 : e.altKey ? 0.1 : 1;
      const moves: Record<string, [number, number]> = {
        ArrowLeft: [-step, 0],
        ArrowRight: [step, 0],
        ArrowUp: [0, step], // Y vers le haut (repère de la plaque)
        ArrowDown: [0, -step],
      };
      const mv = moves[e.key];
      if (mv && !e.ctrlKey && !e.metaKey) {
        e.preventDefault();
        const clamp = (v: number, size: number) => Math.min(Math.max(0, v), Math.max(0, 100 - size));
        // Mise à jour fonctionnelle : en répétition rapide, aucun pas n'est perdu.
        setElements((prev) =>
          prev.map((l) => {
            if (l.id !== sel.id) return l;
            const pl = l.placement;
            return {
              ...l,
              placement: {
                ...pl,
                x_mm: Math.round(clamp(pl.x_mm + mv[0], pl.width_mm) * 10) / 10,
                y_mm: Math.round(clamp(pl.y_mm + mv[1], pl.height_mm) * 10) / 10,
              },
            };
          }),
        );
      } else if (e.key === "Delete" && !e.repeat) {
        e.preventDefault();
        removeElement(sel.id);
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") {
        e.preventDefault();
        if (!e.repeat) duplicateElement(sel.id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selectedElementId, elements, pendingRun, removeElement, duplicateElement]);

  // Répète un élément en grille sur la plaque (paires, séries de pendentifs).
  const handleRepeatElement = useCallback(
    (id: string, cols: number, rows: number, gapMm: number) => {
      setElements((prev) => {
        const idx = prev.findIndex((l) => l.id === id);
        if (idx === -1) return prev;
        const src = prev[idx];
        const { positions } = gridPositions(src.placement, cols, rows, gapMm);
        if (positions.length === 0) return prev;
        const baseName = src.name || "élément";
        const copies: Layer[] = positions.map((pos, i) => ({
          ...src,
          id: genId("l"),
          name: `${baseName} (${i + 2})`,
          placement: {
            ...src.placement,
            x_mm: pos.x_mm,
            y_mm: pos.y_mm,
          },
          adjust: { ...src.adjust },
          previewLoading: false,
          previewError: null,
        }));
        const next = [...prev];
        next.splice(idx + 1, 0, ...copies);
        return next;
      });
      setSelectedElementId(id);
    },
    [],
  );

  // Déplacement d'un élément depuis le canvas (glisser).
  const handleElementMove = useCallback((id: string, x_mm: number, y_mm: number) => {
    setElements((prev) =>
      prev.map((l) => (l.id === id ? { ...l, placement: { ...l.placement, x_mm, y_mm } } : l)),
    );
  }, []);

  // Redimensionnement d'un élément depuis le canvas : bord SUPÉRIEUR gardé fixe.
  const handleElementResize = useCallback((id: string, width_mm: number, height_mm: number) => {
    setElements((prev) =>
      prev.map((l) => {
        if (l.id !== id) return l;
        const top = l.placement.y_mm + l.placement.height_mm;
        const ny = Math.max(0, Math.round((top - height_mm) * 100) / 100);
        return { ...l, placement: { ...l.placement, width_mm, height_mm, y_mm: ny } };
      }),
    );
  }, []);

  // --- Handlers référence (calque d'alignement, hors job) -------------------

  const handleRefSelect = useCallback(async (file: File) => {
    try {
      const dataUrl = await readFileAsDataUrl(file);
      const dims = await new Promise<{ w: number; h: number }>((resolve, reject) => {
        const img = new Image();
        img.onload = () => resolve({ w: img.naturalWidth || 1, h: img.naturalHeight || 1 });
        img.onerror = () => reject(new Error("Image de référence illisible"));
        img.src = dataUrl;
      });
      const aspect = dims.w / dims.h || 1;
      let w = 80;
      let h = w / aspect;
      if (h > 100) { h = 100; w = h * aspect; }
      if (w > 100) { w = 100; h = w / aspect; }
      const round1 = (v: number) => Math.round(v * 10) / 10;
      setRefImage({
        dataUrl,
        x_mm: round1((100 - w) / 2),
        y_mm: round1((100 - h) / 2),
        width_mm: round1(w),
        height_mm: round1(h),
        opacity: 0.5,
      });
      setErrorMsg(null);
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Référence illisible");
    }
  }, []);

  const handleRefMove = useCallback((x_mm: number, y_mm: number) => {
    setRefImage((prev) => (prev ? { ...prev, x_mm, y_mm } : prev));
  }, []);

  const handleRefResize = useCallback((width_mm: number, height_mm: number) => {
    setRefImage((prev) => (prev ? { ...prev, width_mm, height_mm } : prev));
  }, []);

  const addRefShape = useCallback((kind: RefShapeKind) => {
    const w = 30;
    const h = kind === "rect" ? 20 : 30;
    const r1 = (v: number) => Math.round(v * 10) / 10;
    setRefShapes((prev) => [
      ...prev,
      { id: genId("s"), kind, width_mm: w, height_mm: h, x_mm: r1((100 - w) / 2), y_mm: r1((100 - h) / 2) },
    ]);
  }, []);

  const updateRefShape = useCallback((id: string, patch: Partial<RefShape>) => {
    setRefShapes((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s)));
  }, []);

  const removeRefShape = useCallback((id: string) => {
    setRefShapes((prev) => prev.filter((s) => s.id !== id));
  }, []);

  // Repère gravé d'une FORME de référence : trace LÉGÈREMENT son contour.
  // rect -> rounded_rect coins 0 ; rond -> pill (cercle de diamètre exact).
  const handleMarkRefShape = useCallback(
    async (shape: RefShape, power: number) => {
      setErrorMsg(null);
      const spec: JobSpec = {
        image_b64: null,
        layers: [],
        adjust: DEFAULT_ADJUST,
        placement: {
          x_mm: shape.x_mm,
          y_mm: shape.y_mm,
          width_mm: shape.width_mm,
          height_mm: shape.height_mm,
          rotation_deg: 0,
        },
        op: "cut",
        params,
        cut: {
          ...DEFAULT_CUT,
          shape: shape.kind === "circle" ? "pill" : "rounded_rect",
          corner_radius_mm: 0,
          power: Math.max(1, Math.min(100, Math.round(power))),
          speed: 1200,
          passes: 1,
          laser_mode: "M3",
          margin_mm: 0,
        },
        hole: { ...DEFAULT_HOLE, kind: "none" },
        text: DEFAULT_TEXT,
        s_max: 1000,
        return_home: true,
      };
      try {
        const prepared = await api.prepareJob(spec);
        setPendingRun({
          title: "Graver le repère",
          gcodeId: prepared.gcode_id,
          prepared,
          homeBefore: true,
          frameBefore: false,
          framePower,
        });
      } catch (e) {
        setErrorMsg(e instanceof Error ? e.message : "Tracé de la forme impossible");
      }
    },
    [params, framePower],
  );

  // Repère gravé : trace LÉGÈREMENT le contour (silhouette) de la référence.
  const handleMarkRefContour = useCallback(
    async (power: number) => {
      if (!refImage) return;
      setErrorMsg(null);
      const spec: JobSpec = {
        image_b64: refImage.dataUrl,
        layers: [],
        adjust: DEFAULT_ADJUST,
        placement: {
          x_mm: refImage.x_mm,
          y_mm: refImage.y_mm,
          width_mm: refImage.width_mm,
          height_mm: refImage.height_mm,
          rotation_deg: 0,
        },
        op: "cut",
        params,
        cut: {
          ...DEFAULT_CUT,
          shape: "silhouette",
          power: Math.max(1, Math.min(100, Math.round(power))),
          speed: 1200,
          passes: 1,
          laser_mode: "M3",
          margin_mm: 0,
        },
        hole: { ...DEFAULT_HOLE, kind: "none" },
        text: DEFAULT_TEXT,
        s_max: 1000,
        return_home: true,
      };
      try {
        const prepared = await api.prepareJob(spec);
        setPendingRun({
          title: "Graver le repère",
          gcodeId: prepared.gcode_id,
          prepared,
          homeBefore: true,
          frameBefore: false,
          framePower,
        });
      } catch (e) {
        setErrorMsg(e instanceof Error ? e.message : "Tracé du contour impossible");
      }
    },
    [refImage, params, framePower],
  );

  // --- Bibliothèque : recharge un projet (avec MIGRATION des anciens) -------
  const handleApplyProject = useCallback((project: Project) => {
    try {
      const mergedCut: CutParams = { ...DEFAULT_CUT, ...(project.cut ?? {}) };
      const mergedHole: HoleSpec = { ...DEFAULT_HOLE, ...(project.hole ?? {}) };
      const mergedText: TextSpec = { ...DEFAULT_TEXT, ...(project.text ?? {}) };
      const mergedAdjust: ImageAdjust = { ...DEFAULT_ADJUST, ...(project.adjust ?? {}) };
      const mergedPlacement: Placement = { ...ZONE_PLACEMENT, ...(project.placement ?? {}) };

      const migrated: Layer[] = (project.layers ?? []).map((jl) => migrateJobLayer(jl));
      // Ancien format : « image principale » -> un élément gravé et/ou découpé.
      if (project.image_b64) {
        const cutShape = project.cut?.shape ?? "silhouette";
        const base = {
          data_b64: stripDataUrl(project.image_b64),
          kind: "raster" as LayerKind,
          placement: mergedPlacement,
          adjust: mergedAdjust,
          pdf_page: 0,
          name: project.name || "image",
          pdf_pages: 1,
          // Reprend la forme de découpe de l'ancien CutParams (rounded_rect/pill -> rect).
          cut_shape: (
            { silhouette: "silhouette", rounded_rect: "rect", pill: "rect", circle: "circle" } as const
          )[cutShape] ?? "silhouette",
          engrave_mode: "normal" as const,
          relief_levels: 6,
          relief_invert: false,
          // Reprend l'œillet auto de l'ancien CutParams global.
          auto_eyelet: mergedCut.auto_eyelet ?? false,
          auto_eyelet_diameter_mm: mergedCut.auto_eyelet_diameter_mm ?? 2.5,
          auto_eyelet_ring_mm: mergedCut.auto_eyelet_ring_mm ?? 2.0,
          previewPng: null,
          previewPx: null,
          polygons: null,
        };
        // L'op de l'ancien projet correspond 1:1 aux ops d'élément (dont engrave_cut).
        migrated.push({ ...base, id: genId("m"), op: project.op ?? "engrave" });
      }
      setElements(migrated);
      setSelectedElementId(null);
      setLastRemoved(null);
      setDepthLevel(project.depth_level ?? 50);
      setSelectedPresetId(project.preset_id ?? null);
      setCutParams(mergedCut);
      setHole(mergedHole);
      setText(mergedText);
      setRefImage(project.ref_image ?? null);
      setMirror(project.mirror ?? false);
      setErrorMsg(null);
    } catch (e) {
      const detail = e instanceof Error ? e.message : String(e);
      setErrorMsg(`Projet illisible ou trop ancien : ${detail}`);
    }
  }, []);

  // --- Brouillon automatique : restauration ou abandon sur clic -------------
  // Accélération RÉELLE de la machine ($120, lue à la connexion) : sert à la durée
  // estimée et à l'overscan automatique (sinon la valeur par défaut, 300, resterait).
  useEffect(() => {
    const a = machine.machineAccel;
    if (a !== null) setEngraveOpts((o) => (o.accel_mm_s2 === a ? o : { ...o, accel_mm_s2: a }));
  }, [machine.machineAccel]);

  const handleRestoreDraft = useCallback(() => {
    if (!pendingDraft) return;
    try {
      const isRecord = (v: unknown): v is Record<string, unknown> =>
        Boolean(v) && typeof v === "object" && !Array.isArray(v);

      const restored: Layer[] = pendingDraft.elements
        .filter((item): item is Partial<JobLayer> => isRecord(item))
        .map((jl) => migrateJobLayer(jl));

      const s = pendingDraft.settings;
      setElements(restored);
      setSelectedElementId(null);
      setLastRemoved(null);
      if (isRecord(s.cutParams)) {
        setCutParams({ ...DEFAULT_CUT, ...(s.cutParams as Partial<CutParams>) });
      }
      if (isRecord(s.hole)) {
        setHole({ ...DEFAULT_HOLE, ...(s.hole as Partial<HoleSpec>) });
      }
      if (isRecord(s.text)) {
        setText({ ...DEFAULT_TEXT, ...(s.text as Partial<TextSpec>) });
      }
      if (typeof s.mirror === "boolean") {
        setMirror(s.mirror);
      }
      if (typeof s.selectedPresetId === "string" || s.selectedPresetId === null) {
        setSelectedPresetId(s.selectedPresetId);
      }
      if (typeof s.depthLevel === "number" && Number.isFinite(s.depthLevel)) {
        setDepthLevel(s.depthLevel);
      }
      if (isRecord(s.engraveOpts)) {
        setEngraveOpts({ ...DEFAULT_ENGRAVE_OPTS, ...(s.engraveOpts as Partial<EngraveOpts>) });
      }
      setErrorMsg(null);
      setPendingDraft(null);
    } catch (e) {
      const detail = e instanceof Error ? e.message : String(e);
      setErrorMsg(`Brouillon illisible : ${detail}`);
      clearDraft();
      setPendingDraft(null);
    }
  }, [pendingDraft]);

  const handleDiscardDraft = useCallback(() => {
    clearDraft();
    setPendingDraft(null);
  }, []);

  // --- Job : préparation / lancement ----------------------------------------

  // Prépare le job courant ; renvoie le job préparé, ou null (erreur affichée,
  // ou projet modifié pendant la préparation : ce G-code serait périmé).
  const prepareNow = useCallback(async (): Promise<PreparedJob | null> => {
    setPreparing(true);
    setErrorMsg(null);
    const version = specVersion.current;
    try {
      const prepared = await api.prepareJob(jobSpec);
      if (version !== specVersion.current) {
        setErrorMsg("Le projet a été modifié pendant la préparation : clique à nouveau sur « Préparer ».");
        return null;
      }
      setPreparedJob(prepared);
      return prepared;
    } catch (e) {
      setPreparedJob(null);
      setErrorMsg(e instanceof Error ? e.message : "Préparation du job impossible");
      return null;
    } finally {
      setPreparing(false);
    }
  }, [jobSpec]);

  const handlePrepare = useCallback(async () => {
    await prepareNow();
  }, [prepareNow]);

  // « Lancer » : prépare d'abord si besoin (un clic de moins, et impossible
  // d'oublier l'étape), puis ouvre TOUJOURS la confirmation.
  const handleRequestRun = useCallback(async () => {
    if (!machine.connected || preparing) return;
    const job = preparedJob ?? (await prepareNow());
    if (!job) return;
    setPendingRun({
      title: "Lancer le job",
      gcodeId: job.gcode_id,
      prepared: job,
      homeBefore,
      frameBefore,
      framePower,
      isMainJob: true,
    });
  }, [machine.connected, preparing, preparedJob, prepareNow, homeBefore, frameBefore, framePower]);

  const handleConfirmRun = useCallback(() => {
    if (!pendingRun || !machine.connected) return;
    const run = pendingRun;
    setPendingRun(null);
    setLastRunGcodeId(run.gcodeId);
    machine.run(run.gcodeId, {
      homeBefore: run.homeBefore,
      frameBefore: run.frameBefore ?? false,
      framePower: run.framePower ?? framePower,
    });
  }, [pendingRun, machine, framePower]);

  // Refaire le dernier job lancé (re-homing imposé : la pièce a pu bouger).
  const handleReplay = useCallback(() => {
    if (!lastRunGcodeId || !machine.connected || machine.progress.running) return;
    setPendingRun({
      title: "Refaire le dernier job",
      gcodeId: lastRunGcodeId,
      prepared: preparedJob?.gcode_id === lastRunGcodeId ? preparedJob : null,
      homeBefore: true,
      frameBefore,
      framePower,
    });
  }, [lastRunGcodeId, machine.connected, machine.progress.running, preparedJob, frameBefore, framePower]);

  // Cadrage à basse puissance (alignement de la pièce) sur le job préparé.
  const handleFrame = useCallback(() => {
    if (!preparedJob) return;
    machine.frame(preparedJob.gcode_id, framePower);
  }, [machine, preparedJob, framePower]);

  // Découpe directe d'un carré 100×100 mm ABSOLU (homing inclus).
  const handleCutZone = useCallback(async () => {
    setErrorMsg(null);
    const zoneSpec: JobSpec = {
      image_b64: null,
      layers: [],
      adjust: DEFAULT_ADJUST,
      placement: { x_mm: 0, y_mm: 0, width_mm: 100, height_mm: 100, rotation_deg: 0 },
      op: "cut",
      params,
      cut: { ...cutParams, shape: "rounded_rect", corner_radius_mm: 0, margin_mm: 0 },
      hole: { ...DEFAULT_HOLE, kind: "none" },
      text: DEFAULT_TEXT,
      s_max: 1000,
      return_home: true,
    };
    try {
      const prepared = await api.prepareJob(zoneSpec);
      setPendingRun({
        title: "Découper la zone 100×100 mm",
        gcodeId: prepared.gcode_id,
        prepared,
        homeBefore: true,
        frameBefore: false,
        framePower,
      });
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Découpe de zone impossible");
    }
  }, [params, cutParams, framePower]);

  // Connexion : mémorise la config côté backend puis ouvre la connexion machine.
  const handleConnect = useCallback(
    async (cfg: ConnectionConfig) => {
      setConnection(cfg);
      try {
        await api.setConnection(cfg);
      } catch {
        // Mémorisation non bloquante : on tente quand même la connexion.
      }
      machine.connect(cfg);
    },
    [machine],
  );

  const handleDisconnect = useCallback(() => {
    machine.disconnect();
  }, [machine]);

  // --- Presets custom : rafraîchir / créer(upsert) / supprimer --------------
  const refreshPresets = useCallback(async () => {
    try {
      setPresets(await api.getPresets());
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : "Chargement des presets impossible");
    }
  }, []);

  const handleCreatePreset = useCallback(
    async (preset: MaterialPreset) => {
      try {
        await api.createPreset(preset);
        await refreshPresets();
        setSelectedPresetId(preset.id); // applique le preset créé/modifié
        setErrorMsg(null);
      } catch (e) {
        setErrorMsg(e instanceof Error ? e.message : "Enregistrement du preset impossible");
      }
    },
    [refreshPresets],
  );

  const handleDeletePreset = useCallback(
    async (id: string) => {
      try {
        await api.deletePreset(id);
        setSelectedPresetId((cur) => (cur === id ? null : cur));
        await refreshPresets();
      } catch (e) {
        setErrorMsg(e instanceof Error ? e.message : "Suppression du preset impossible");
      }
    },
    [refreshPresets],
  );

  // URL de téléchargement du gcode préparé.
  const downloadUrl = preparedJob ? api.gcodeUrl(preparedJob.gcode_id) : null;
  // « Lancer » prépare tout seul si besoin : actif dès qu'il y a quelque chose à faire.
  const runEnabled = machine.connected && !preparing && (preparedJob !== null || hasEngrave || hasCut);

  // --- Rendu ---------------------------------------------------------------
  return (
    <div className="min-h-screen bg-[#0c0e12] text-gray-100">
      {/* Messages de la machine (erreurs, alarmes, avis) : toujours visibles. */}
      <MachineAlerts alerts={machine.alerts} onDismiss={machine.dismissAlert} />
      {/* Arrêt toujours à portée pendant que la machine travaille. */}
      <FloatingStop
        visible={
          machine.connected &&
          (machine.progress.running || ["Run", "Hold", "Home", "Jog"].includes(machine.status.state))
        }
        onStop={machine.stop}
        onEstop={machine.estop}
      />
      {/* En-tête */}
      <header className="flex items-center justify-between border-b border-gray-800 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-baseline gap-3">
            <h1 className="text-lg font-semibold tracking-tight">Patapps LaserCut</h1>
            <span className="text-xs text-gray-500">Graveur laser GRBL · zone 100×100 mm</span>
          </div>
          <button
            type="button"
            onClick={() => setHelpOpen(true)}
            className="rounded border border-slate-700 bg-slate-800/60 px-2 py-0.5 text-xs text-slate-300 transition hover:border-slate-500 hover:bg-slate-700/70 hover:text-slate-100"
          >
            ? Aide
          </button>
        </div>
        {errorMsg && (
          // Message COMPLET (plus de troncature : un refus doit se lire en entier).
          <div
            role="alert"
            className="flex max-w-xl items-start gap-2 rounded border border-red-800 bg-red-900/40 px-3 py-1.5 text-xs leading-snug text-red-200"
          >
            <span className="flex-1">{errorMsg}</span>
            <button
              type="button"
              onClick={() => setErrorMsg(null)}
              className="rounded px-1 text-red-300 hover:bg-red-800/50"
              aria-label="Fermer le message"
            >
              ✕
            </button>
          </div>
        )}
      </header>

      {/* Bandeau discret de récupération d'un brouillon automatique */}
      {pendingDraft && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 border-b border-blue-800/70 bg-blue-950/60 px-4 py-2 text-xs text-blue-100"
        >
          <span>
            Travail en cours retrouvé (
            {pendingDraft.elements.length > 1
              ? `${pendingDraft.elements.length} éléments`
              : "1 élément"}
            , enregistré à {formatDraftTime(pendingDraft.savedAt)}).
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleRestoreDraft}
              className="rounded bg-blue-600 px-2.5 py-1 font-semibold text-white transition hover:bg-blue-500"
            >
              Reprendre
            </button>
            <button
              type="button"
              onClick={handleDiscardDraft}
              className="rounded border border-blue-700 px-2.5 py-1 text-blue-200 transition hover:bg-blue-900/60"
            >
              Ignorer
            </button>
          </div>
        </div>
      )}

      {/* Disposition 3 colonnes (responsive : empilées sur petit écran). */}
      <main className="grid grid-cols-1 gap-4 p-4 lg:grid-cols-[20rem_minmax(0,1fr)_22rem]">
        {/* Colonne gauche : 1 · Composer, puis 2 · Régler. */}
        <section className="flex flex-col gap-3">
          <StepLabel n={1} label="Composer" />
          <ElementsPanel
            elements={elements}
            selectedId={selectedElementId}
            onAdd={handleAddElement}
            onSelect={setSelectedElementId}
            onUpdate={updateElement}
            onRemove={removeElement}
            onDuplicate={duplicateElement}
            onRepeat={handleRepeatElement}
          />

          <StepLabel n={2} label="Régler" />
          <EasyModes
            active={easyMode}
            onApply={handleApplyEasyMode}
            onExit={() => setEasyMode(null)}
            hasElements={elements.length > 0}
          />
          <MaterialPresets
            presets={presets}
            selectedId={selectedPresetId}
            onSelect={setSelectedPresetId}
            onCreate={handleCreatePreset}
            onImport={async (p) => {
              await api.createPreset(p); // lève en cas d'erreur : comptée comme « ignoré »
            }}
            onImportDone={refreshPresets}
            onDelete={handleDeletePreset}
            currentEngrave={currentEngraveOp}
            currentCut={currentCutOp}
          />
          <label className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-700 bg-slate-800/50 p-3 text-sm text-slate-200">
            <input
              type="checkbox"
              className="mt-0.5"
              checked={mirror}
              onChange={(e) => setMirror(e.target.checked)}
            />
            <span>
              <span className="font-semibold">🪞 Miroir (graver la face arrière)</span>
              <span className="block text-xs text-slate-400">
                Inverse gauche/droite toute la composition. Pour l'acrylique éclairé par la tranche :
                grave la face arrière (masquée au scotch noirci) tournée vers le laser, puis retourne
                la plaque, le motif se lit à l'endroit.
              </span>
            </span>
          </label>
          {hasEngrave && (
            <DepthControl
              level={depthLevel}
              onLevelChange={setDepthLevel}
              params={params}
              preset={selectedPreset}
              opts={engraveOpts}
              onOptsChange={setEngraveOpts}
            />
          )}
          {hasCut && (
            <CutControl
              cut={cutParams}
              onCutChange={setCutParams}
              hole={hole}
              onHoleChange={setHole}
              preset={selectedPreset}
            />
          )}
          {!hasCut && (
            <p className="rounded border border-slate-700 bg-slate-800/40 px-2 py-1.5 text-[11px] text-slate-500">
              💡 Pour découper : sélectionne un élément et passe-le sur « ✂ Découper le contour ».
            </p>
          )}

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              ✍️ Texte gravé {text.text.trim() && <span className="text-cyan-400">·</span>}
            </summary>
            <div className="p-2 pt-0">
              <TextControl text={text} onTextChange={setText} placement={ZONE_PLACEMENT} />
            </div>
          </details>

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              📷 Caméra de placement {camPhotoUrl && refImage?.dataUrl === camPhotoUrl && <span className="text-cyan-400">·</span>}
            </summary>
            <div className="p-2 pt-0">
              <CameraPanel
                connected={machine.connected}
                running={machine.progress.running}
                onRun={(gcodeId) =>
                  setPendingRun({
                    title: "Croix de calibration caméra",
                    gcodeId,
                    prepared: null,
                    homeBefore: true,
                    frameBefore: false,
                    framePower: 5,
                  })
                }
                onPhoto={(dataUrl) => {
                  setCamPhotoUrl(dataUrl);
                  setRefImage({ dataUrl, x_mm: 0, y_mm: 0, width_mm: BED_SIZE_MM, height_mm: BED_SIZE_MM, opacity: 0.8 });
                }}
                hasPhoto={!!camPhotoUrl && refImage?.dataUrl === camPhotoUrl}
                homed={machine.status.homed}
                onFrameTest={async () => {
                  const r = await prepareCameraFrameTest();
                  machine.frame(r.gcode_id, framePower);
                }}
                onClearPhoto={() => {
                  setRefImage(null);
                  setCamPhotoUrl(null);
                }}
              />
            </div>
          </details>

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              📐 Repères d'alignement {(refImage || refShapes.length > 0) && <span className="text-cyan-400">·</span>}
            </summary>
            <div className="flex flex-col gap-2 p-2 pt-0">
              <RefImageControl
                refImage={refImage}
                onSelect={handleRefSelect}
                onChange={setRefImage}
                onRemove={() => setRefImage(null)}
                connected={machine.connected}
                running={machine.progress.running}
                onMarkContour={handleMarkRefContour}
              />
              <RefShapesControl
                shapes={refShapes}
                onAdd={addRefShape}
                onUpdate={updateRefShape}
                onRemove={removeRefShape}
                connected={machine.connected}
                running={machine.progress.running}
                onMarkShape={handleMarkRefShape}
              />
            </div>
          </details>

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              📁 Bibliothèque de projets
            </summary>
            <div className="p-2 pt-0">
              <ProjectsPanel currentSave={currentSave} onApply={handleApplyProject} />
            </div>
          </details>
        </section>

        {/* Centre : aperçu/zone de travail (sticky). */}
        <section className="order-first flex max-h-[45vh] flex-col gap-4 self-start overflow-hidden sticky top-0 z-20 bg-[#0c0e12] pb-2 lg:order-none lg:top-4 lg:max-h-none lg:overflow-visible lg:pb-0">
          {mirror && (
            <div className="rounded border border-amber-500/60 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-200">
              🪞 Miroir activé : l'aperçu montre le dessin à l'endroit, la machine le gravera INVERSÉ
              gauche/droite (même emplacement sur le plateau).
            </div>
          )}
          <PreviewCanvas
            placement={null}
            status={machine.status}
            bbox={preparedJob?.bbox_mm ?? null}
            sizePx={previewSizePx}
            refImage={refImage}
            onRefMove={handleRefMove}
            onRefResize={handleRefResize}
            refShapes={refShapes}
            rulerStepMm={rulerStepMm}
            onRulerStepChange={setRulerStepMm}
            text={text.text.trim() ? text : null}
            hole={hole.kind !== "none" ? hole : null}
            onHoleMove={(x, y) =>
              setHole((h) => ({
                ...h,
                x_mm: Math.round(x * 10) / 10,
                y_mm: Math.round(y * 10) / 10,
              }))
            }
            layers={elements}
            selectedLayerId={selectedElementId}
            onLayerSelect={setSelectedElementId}
            onLayerMove={handleElementMove}
            onLayerResize={handleElementResize}
          />
        </section>

        {/* Colonne droite : 3 · Lancer. */}
        <section className="flex flex-col gap-3">
          <StepLabel n={3} label="Lancer" />
          <ConnectionPanel
            config={connection}
            ready={connectionLoaded}
            connected={machine.connected}
            onConnect={handleConnect}
            onDisconnect={handleDisconnect}
          />
          <StatusBar status={machine.status} />
          <JobControls
            connected={machine.connected}
            progress={machine.progress}
            paused={machine.status.state === "Hold"}
            moving={["Run", "Hold", "Home", "Jog"].includes(machine.status.state)}
            prepared={preparedJob}
            preparing={preparing}
            hasContent={hasEngrave || hasCut}
            runEnabled={runEnabled}
            homeBefore={homeBefore}
            onHomeBeforeChange={setHomeBefore}
            frameBefore={frameBefore}
            onFrameBeforeChange={setFrameBefore}
            framePower={framePower}
            onFramePowerChange={setFramePower}
            downloadUrl={downloadUrl}
            onPrepare={handlePrepare}
            onRequestRun={handleRequestRun}
            onFrame={handleFrame}
            onPause={machine.pause}
            onResume={machine.resume}
            onStop={machine.stop}
            onEstop={machine.estop}
            onReplay={handleReplay}
            replayEnabled={
              lastRunGcodeId !== null && machine.connected && !machine.progress.running
            }
            onShowToolpath={() => setToolpathOpen(true)}
          />

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              🕹 Déplacement manuel (jog)
            </summary>
            <div className="p-2 pt-0">
              <JogPad
                // Désactivé pendant un job, un homing ou un cadrage (le serveur refuserait).
                connected={
                  machine.connected &&
                  !machine.progress.running &&
                  machine.status.state !== "Run" &&
                  machine.status.state !== "Home"
                }
                onJog={machine.jog}
                onHome={machine.home}
                onSetOrigin={machine.setOrigin}
                onJogCancel={() => machine.send({ type: "realtime", cmd: "jogcancel" })}
              />
            </div>
          </details>

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              🧰 Outils (test matière, plaque 100×100)
            </summary>
            <div className="p-3 pt-1">
              <ToolsPanel
                connected={machine.connected}
                running={machine.progress.running}
                cut={cutParams}
                onCutZone={handleCutZone}
                onRun={(gcodeId) =>
                  setPendingRun({
                    title: "Grille de test",
                    gcodeId,
                    prepared: null,
                    homeBefore: true,
                    frameBefore: false,
                    framePower: 5,
                  })
                }
              />
            </div>
          </details>

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              🕘 Historique des jobs
            </summary>
            <div className="p-3 pt-1">
              <HistoryPanel refreshKey={historyKey} />
            </div>
          </details>

          <details className="rounded-lg border border-slate-700 bg-slate-800/30">
            <summary className="cursor-pointer px-3 py-2 text-sm font-medium text-slate-300 hover:text-slate-100">
              🖥 Console GRBL
            </summary>
            <div className="p-2 pt-0">
              <GrblConsole
                connected={machine.connected}
                lines={machine.consoleLines}
                onCommand={machine.command}
              />
            </div>
          </details>
        </section>
      </main>

      {/* Modale de confirmation avant lancement (récap + débordement zone). */}
      <ConfirmRunModal
        open={pendingRun !== null}
        title={pendingRun?.title}
        preset={selectedPreset}
        op={opForDisplay}
        params={params}
        cut={cutParams}
        prepared={pendingRun?.prepared ?? null}
        homeBefore={pendingRun?.homeBefore ?? homeBefore}
        mirror={pendingRun?.isMainJob ? mirror : undefined}
        elements={
          pendingRun?.isMainJob
            ? elements.map((l) => ({
                name: l.name,
                op: l.op,
                w: l.placement.width_mm,
                h: l.placement.height_mm,
              }))
            : undefined
        }
        onConfirm={handleConfirmRun}
        onCancel={() => setPendingRun(null)}
      />

      {/* Modale de visualisation du tracé G-code réel. */}
      <ToolpathViewer
        open={toolpathOpen}
        gcodeUrl={preparedJob ? api.gcodeUrl(preparedJob.gcode_id) : null}
        onClose={handleCloseToolpath}
      />

      {/* Modale d'aide intégrée. */}
      <HelpModal open={helpOpen} onClose={() => setHelpOpen(false)} />

      {/* Bandeau discret d'annulation après suppression d'un élément. */}
      {lastRemoved && (
        <div
          role="status"
          className="fixed bottom-24 left-1/2 z-50 flex -translate-x-1/2 lg:bottom-4 items-center gap-3 rounded-lg border border-slate-600 bg-slate-900/95 px-4 py-2 text-xs text-slate-100 shadow-lg"
        >
          <span>Élément « {lastRemoved.layer.name || "élément"} » supprimé.</span>
          <button
            type="button"
            onClick={undoRemoveElement}
            className="rounded bg-cyan-600 px-2.5 py-1 font-semibold text-white transition hover:bg-cyan-500"
          >
            Annuler
          </button>
        </div>
      )}
    </div>
  );
}
