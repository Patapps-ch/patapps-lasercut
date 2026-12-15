// Client REST : appels HTTP vers le backend FastAPI (ARCHITECTURE.md §8.1).
// Même origine en prod (API sous /api). Types stricts importés de types.ts.

import type {
  ConnectionConfig,
  ConnectionState,
  ContourResponse,
  DeleteResponse,
  HealthResponse,
  ImageAdjust,
  ImageProcessResponse,
  JobHistoryEntry,
  JobSpec,
  LayerCutShape,
  LayerEngraveMode,
  LayerKind,
  MaterialPreset,
  PreparedJob,
  Project,
  ProjectSave,
  ProjectSummary,
  SourceInfoResponse,
  TestBidirPrepared,
  TestBidirSpec,
  TestFocusPrepared,
  TestFocusSpec,
  TestGridPrepared,
  TestGridSpec,
  TestMinPowerPrepared,
  TestMinPowerSpec,
} from "../types";

// Préfixe commun de toutes les routes REST. Même origine que la page servie.
const API_BASE = "/api";

// Noms lisibles des champs les plus courants (erreurs de validation 422).
const FIELD_LABELS: Record<string, string> = {
  power: "puissance (%)",
  speed: "vitesse (mm/min)",
  passes: "nombre de passes",
  line_interval_mm: "intervalle de ligne (mm)",
  width_mm: "largeur (mm)",
  height_mm: "hauteur (mm)",
  x_mm: "position X (mm)",
  y_mm: "position Y (mm)",
  margin_mm: "marge (mm)",
  relief_levels: "couches de relief",
};

// Erreurs de validation FastAPI/pydantic ([{loc, msg}, …]) -> texte lisible.
function formatValidationErrors(items: unknown[]): string {
  const parts = items.slice(0, 3).map((it) => {
    const e = it as { loc?: unknown[]; msg?: string; ctx?: { le?: number; ge?: number; gt?: number } };
    const field = String(e.loc?.[e.loc.length - 1] ?? "valeur");
    const label = FIELD_LABELS[field] ?? field;
    let rule = "";
    if (e.ctx?.le !== undefined) rule = `maximum ${e.ctx.le}`;
    else if (e.ctx?.ge !== undefined) rule = `minimum ${e.ctx.ge}`;
    else if (e.ctx?.gt !== undefined) rule = `doit être > ${e.ctx.gt}`;
    return rule ? `${label} hors limites (${rule})` : `${label} invalide`;
  });
  return `Réglage invalide : ${parts.join(" ; ")}`;
}

// Petit wrapper fetch typé : sérialise le corps JSON, vérifie le statut HTTP
// et renvoie la réponse désérialisée. Lève une Error (message FR) en cas d'échec.
async function request<T>(
  path: string,
  options: { method?: string; body?: unknown } = {},
): Promise<T> {
  const { method = "GET", body } = options;
  const init: RequestInit = {
    method,
    headers: { Accept: "application/json" },
  };
  if (body !== undefined) {
    init.headers = { ...init.headers, "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, init);
  } catch {
    // Échec réseau (serveur injoignable).
    throw new Error(`Erreur réseau lors de l'appel à ${path}`);
  }

  if (!res.ok) {
    // Tente d'extraire un message d'erreur détaillé renvoyé par FastAPI.
    let detail = "";
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail)) detail = formatValidationErrors(data.detail);
    } catch {
      // Corps non-JSON : on ignore.
    }
    const suffix = detail ? ` : ${detail}` : "";
    throw new Error(`Erreur ${res.status} (${path})${suffix}`);
  }

  return (await res.json()) as T;
}

// --- Santé -----------------------------------------------------------------

/** GET /api/health → état du serveur + version. */
export function health(): Promise<HealthResponse> {
  return request<HealthResponse>("/health");
}

// --- Presets matériaux -----------------------------------------------------

/** GET /api/presets → liste des presets (builtin + custom). */
export function getPresets(): Promise<MaterialPreset[]> {
  return request<MaterialPreset[]>("/presets");
}

/** POST /api/presets → crée un preset custom et renvoie l'objet créé. */
export function createPreset(preset: MaterialPreset): Promise<MaterialPreset> {
  return request<MaterialPreset>("/presets", {
    method: "POST",
    body: preset,
  });
}

/** DELETE /api/presets/{id} → supprime un preset custom. */
export function deletePreset(id: string): Promise<DeleteResponse> {
  return request<DeleteResponse>(`/presets/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

// --- Traitement d'image ----------------------------------------------------

/**
 * POST /api/image/process → image traitée EXACTE (ce qui sera gravé).
 * Renvoie l'aperçu PNG en base64 + ses dimensions en pixels.
 */
export function processImage(req: {
  image_b64: string;
  adjust: ImageAdjust;
  width_mm: number;
  height_mm: number;
  line_interval_mm: number;
}): Promise<ImageProcessResponse> {
  return request<ImageProcessResponse>("/image/process", {
    method: "POST",
    body: req,
  });
}

/**
 * POST /api/image/contour → contours (polygones en mm) de la silhouette du dessin,
 * pour l'aperçu du tracé de découpe.
 */
export async function getContour(req: {
  image_b64: string;
  x_mm: number;
  y_mm: number;
  width_mm: number;
  height_mm: number;
  threshold: number;
  margin_mm: number;
  simplify_mm: number;
  smoothing: number;
  eyelet_x_mm?: number | null;
  eyelet_y_mm?: number | null;
  eyelet_r_mm?: number | null;
  auto_eyelet?: boolean;
  auto_eyelet_diameter_mm?: number;
  auto_eyelet_ring_mm?: number;
}): Promise<[number, number][][]> {
  const res = await request<ContourResponse>("/image/contour", {
    method: "POST",
    body: req,
  });
  return res.polygons;
}

// --- Calques supplémentaires (images / SVG / PDF) --------------------------

/** POST /api/source/info → nb de pages (PDF) + ratio largeur/hauteur d'une source. */
export function sourceInfo(req: {
  data_b64: string;
  kind: LayerKind;
  pdf_page?: number;
}): Promise<SourceInfoResponse> {
  return request<SourceInfoResponse>("/source/info", { method: "POST", body: req });
}

/** POST /api/layer/process → aperçu de GRAVURE d'un calque (raster/SVG/PDF). */
export function layerProcess(req: {
  data_b64: string;
  kind: LayerKind;
  adjust: ImageAdjust;
  width_mm: number;
  height_mm: number;
  line_interval_mm: number;
  pdf_page: number;
  rotation_deg?: number; // quarts de tour horaires (taille = taille FINALE)
  threshold?: number; // mode tracé : seuil de silhouette (comme le job)
  smoothing?: number;
  engrave_mode?: LayerEngraveMode;
  relief_levels?: number;
  relief_invert?: boolean;
}): Promise<ImageProcessResponse> {
  return request<ImageProcessResponse>("/layer/process", { method: "POST", body: req });
}

/** POST /api/layer/contour → aperçu de DÉCOUPE d'un calque (polygones mm). */
export async function layerContour(req: {
  data_b64: string;
  kind: LayerKind;
  cut_shape?: LayerCutShape;
  x_mm: number;
  y_mm: number;
  width_mm: number;
  height_mm: number;
  threshold: number;
  margin_mm: number;
  simplify_mm: number;
  smoothing: number;
  pdf_page: number;
  rotation_deg?: number;
  stencil_bridges?: number; // pochoir : ponts qui retiennent les îlots
  bridge_mm?: number;
  auto_eyelet?: boolean;
  auto_eyelet_diameter_mm?: number;
  auto_eyelet_ring_mm?: number;
}): Promise<[number, number][][]> {
  const res = await request<ContourResponse>("/layer/contour", { method: "POST", body: req });
  return res.polygons;
}

// --- Préparation du job ----------------------------------------------------

/**
 * POST /api/job/prepare → prépare le gcode (stocké en mémoire sous gcode_id)
 * et renvoie les métadonnées (nombre de lignes, durée estimée, bbox, warnings).
 */
export function prepareJob(spec: JobSpec): Promise<PreparedJob> {
  return request<PreparedJob>("/job/prepare", {
    method: "POST",
    body: spec,
  });
}

/**
 * POST /api/job/testgrid → prépare une grille de test matière (calibration P/V).
 * Renvoie gcode_id + métadonnées + légende (powers par colonne, speeds par ligne).
 */
export function prepareTestGrid(spec: TestGridSpec): Promise<TestGridPrepared> {
  return request<TestGridPrepared>("/job/testgrid", {
    method: "POST",
    body: spec,
  });
}

/**
 * POST /api/job/bidirtest → prépare un test de décalage bidirectionnel (peigne).
 * Renvoie gcode_id + métadonnées + légende (offsets testés, gauche -> droite).
 */
export function prepareBidirTest(spec: TestBidirSpec): Promise<TestBidirPrepared> {
  return request<TestBidirPrepared>("/job/bidirtest", {
    method: "POST",
    body: spec,
  });
}

/**
 * POST /api/job/minpowertest → prépare un test de seuil min-power (peigne).
 * Renvoie gcode_id + métadonnées + légende (powers, gauche -> droite).
 */
export function prepareMinPowerTest(spec: TestMinPowerSpec): Promise<TestMinPowerPrepared> {
  return request<TestMinPowerPrepared>("/job/minpowertest", {
    method: "POST",
    body: spec,
  });
}

/**
 * POST /api/job/focustest → prépare une rampe de focus (trait fin + règle).
 * Renvoie gcode_id + métadonnées.
 */
export function prepareFocusTest(spec: TestFocusSpec): Promise<TestFocusPrepared> {
  return request<TestFocusPrepared>("/job/focustest", {
    method: "POST",
    body: spec,
  });
}

/** URL de téléchargement du gcode (.nc) préparé. */
export function gcodeUrl(gcodeId: string): string {
  return `${API_BASE}/job/${encodeURIComponent(gcodeId)}/gcode`;
}

// --- Bibliothèque de projets -----------------------------------------------

/** GET /api/projects → liste des projets (résumés + vignettes). */
export function listProjects(): Promise<ProjectSummary[]> {
  return request<ProjectSummary[]>("/projects");
}

/** POST /api/projects → sauvegarde le design courant ; renvoie le projet créé. */
export function saveProject(project: ProjectSave): Promise<Project> {
  return request<Project>("/projects", { method: "POST", body: project });
}

/** GET /api/projects/{id} → projet complet (image + réglages). */
export function getProject(id: string): Promise<Project> {
  return request<Project>(`/projects/${encodeURIComponent(id)}`);
}

/** DELETE /api/projects/{id} → supprime un projet. */
export function deleteProject(id: string): Promise<DeleteResponse> {
  return request<DeleteResponse>(`/projects/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

// --- Connexion -------------------------------------------------------------

/** GET /api/connection → config mémorisée + état machine courant. */
export function getConnection(): Promise<ConnectionState> {
  return request<ConnectionState>("/connection");
}

/** POST /api/connection → mémorise la config (ne connecte pas la machine). */
export function setConnection(config: ConnectionConfig): Promise<ConnectionConfig> {
  return request<ConnectionConfig>("/connection", {
    method: "POST",
    body: config,
  });
}

// --- Historique des jobs ---------------------------------------------------

/** GET /api/history?limit=… -> liste des derniers jobs (plus récent d'abord). */
export function getHistory(limit = 50): Promise<JobHistoryEntry[]> {
  return request<JobHistoryEntry[]>(`/history?limit=${encodeURIComponent(String(limit))}`);
}

// --- Détection réseau + caméra de placement --------------------------------

export interface DiscoveredLaser {
  host: string;
  port: number;
  connected?: boolean;
}
export interface DiscoveredCamera {
  host: string;
  url: string;
}
export interface DiscoverResult {
  lasers: DiscoveredLaser[];
  cameras: DiscoveredCamera[];
}

/** GET /api/discover → graveuses grbl et caméras IP Webcam du réseau local. */
export function discoverDevices(kind: "all" | "laser" | "camera" = "all"): Promise<DiscoverResult> {
  return request<DiscoverResult>(`/discover?kind=${kind}`);
}

export interface CameraConfig {
  url: string;
  torch: boolean;
  torch_delay_s: number;
  image_points: [number, number][] | null;
  image_size: [number, number] | null;
  grid_h?: number[][] | null;
  offset_mm?: [number, number];
}

export function getCameraConfig(): Promise<CameraConfig> {
  return request<CameraConfig>("/camera/config");
}

export function saveCameraConfig(cfg: CameraConfig): Promise<CameraConfig> {
  return request<CameraConfig>("/camera/config", { method: "PUT", body: cfg });
}

/** Positions (mm) des 4 croix de calibration, dans l'ordre des clics. */
export function getCameraCrosses(): Promise<{ points: [number, number][]; bed_mm: number }> {
  return request("/camera/crosses");
}

/** Prépare le gcode des 4 croix de calibration (à exécuter comme une grille de test). */
export function prepareCameraCrosses(power: number, speed: number): Promise<TestFocusPrepared> {
  return request<TestFocusPrepared>("/job/camcross", { method: "POST", body: { power, speed } });
}

/** Récupère une photo (brute ou redressée) en data URL. Lève une Error FR si la caméra ne répond pas. */
export async function fetchCameraPhoto(kind: "raw" | "bed", park = false): Promise<string> {
  const { dataUrl } = await fetchCameraPhotoEx(kind, park);
  return dataUrl;
}

/** Comme fetchCameraPhoto, avec le résultat du garage de tête (done / skipped / off). */
export async function fetchCameraPhotoEx(
  kind: "raw" | "bed",
  park = false,
): Promise<{ dataUrl: string; park: string }> {
  const res = await fetch(`${API_BASE}/camera/${kind}?park=${park}&t=${Date.now()}`);
  if (!res.ok) {
    let msg = `Caméra : erreur ${res.status}`;
    try {
      const j = (await res.json()) as { detail?: string };
      if (j.detail) msg = j.detail;
    } catch {
      /* corps non JSON */
    }
    throw new Error(msg);
  }
  const blob = await res.blob();
  const dataUrl = await new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error("Photo illisible"));
    r.readAsDataURL(blob);
  });
  return { dataUrl, park: res.headers.get("X-Park") ?? "off" };
}

/** POST /api/camera/autocalib → photo + détection automatique des 4 croix. */
export function autoCalibrateCamera(park = false): Promise<CameraConfig> {
  return request<CameraConfig>(`/camera/autocalib?park=${park}`, { method: "POST" });
}

/** Calibration par la grille du tapis : 3 clics (0/0, X=50, Y=50) sur la dernière photo brute. */
export function gridCalibrateCamera(
  clicks: [number, number][],
): Promise<{ config: CameraConfig; intersections: number; error_px: number }> {
  return request("/camera/gridcalib", { method: "POST", body: { clicks } });
}

/** Décalage machine = tapis + (dx, dy) mm (après le test de cadrage). */
export function setCameraOffset(dx: number, dy: number): Promise<CameraConfig> {
  return request<CameraConfig>("/camera/offset", { method: "PUT", body: { dx, dy } });
}

/** G-code de référence du test de cadrage (rectangle X 20->80, Y 20->40). */
export function prepareCameraFrameTest(): Promise<{ gcode_id: string }> {
  return request("/job/camframe", { method: "POST" });
}
