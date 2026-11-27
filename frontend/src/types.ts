// Types TypeScript : MIROIR EXACT des modèles pydantic du backend (ARCHITECTURE.md §2)
// et des messages WebSocket (§8.2). Mêmes noms de champs (snake_case), mêmes valeurs d'enum.

// ---------------------------------------------------------------------------
// Enums (valeurs string identiques au backend)
// ---------------------------------------------------------------------------

export type TransportType = "tcp" | "serial";

export type LaserMode = "M4" | "M3" | "auto"; // dynamic, constant, ou auto (M4 trait / M3 gris)

export type DitherMode =
  | "none" // niveaux de gris -> PWM (line-to-line)
  | "floyd_steinberg"
  | "atkinson"
  | "jarvis"
  | "stucki"
  | "sierra"
  | "threshold"; // seuil simple

export type OpKind = "engrave" | "cut" | "engrave_cut";

export type HoleKind = "none" | "round" | "slot";

export type CutShape = "silhouette" | "rounded_rect" | "circle" | "pill";

export type MachineState =
  | "Disconnected"
  | "Idle"
  | "Run"
  | "Hold"
  | "Jog"
  | "Alarm"
  | "Home"
  | "Door"
  | "Check"
  | "Sleep";

// ---------------------------------------------------------------------------
// Modèles partagés (DTO API + WS)
// ---------------------------------------------------------------------------

export interface ConnectionConfig {
  transport: TransportType; // "tcp"
  host: string; // IP du Pixi (à régler par l'utilisateur)
  port: number; // 23 = GRBL brut
  serial_device: string | null; // ex: /dev/ttyUSB0 si transport=serial
  baud: number; // 115200
}

export interface ImageAdjust {
  brightness: number; // -100..100
  contrast: number; // -100..100
  gamma: number; // 0.1..3.0
  sharpen: number; // 0..100 (accentuation/netteté ; 0 = off)
  invert: boolean;
  dither: DitherMode;
  threshold: number; // 0..255 (mode threshold)
}

export interface Placement {
  x_mm: number; // coin bas-gauche de l'image dans la zone
  y_mm: number;
  width_mm: number;
  height_mm: number;
  rotation_deg: number; // 0/90/180/270 supportés au minimum
}

// Image de RÉFÉRENCE : calque visuel posé sur l'aperçu pour aider à ajuster la
// coupe/le placement. Purement local : JAMAIS envoyée au backend ni gravée/coupée.
export interface RefImage {
  dataUrl: string; // data URL de l'image (affichage canvas)
  x_mm: number; // coin bas-gauche dans la zone
  y_mm: number;
  width_mm: number;
  height_mm: number;
  opacity: number; // 0..1 (transparence du calque)
}

// Forme de RÉFÉRENCE (rectangle / rond) : repère géométrique visuel pour aligner.
// Purement local : non gravée. Pour un rond : width_mm = height_mm = diamètre.
export type RefShapeKind = "rect" | "circle";
export interface RefShape {
  id: string;
  kind: RefShapeKind;
  x_mm: number; // coin bas-gauche de l'emprise
  y_mm: number;
  width_mm: number;
  height_mm: number;
}

// Calque SUPPLÉMENTAIRE (image / SVG / PDF) posé sur la plaque, ADDITIF à l'image
// principale. Chaque calque est gravé OU découpé à sa position/taille propre.
export type LayerKind = "raster" | "svg" | "pdf" | "dxf";
// engrave_cut = graver l'image PUIS découper sa silhouette (mode combiné).
export type LayerOp = "engrave" | "cut" | "engrave_cut";
// Forme du contour de découpe d'un élément.
export type LayerCutShape = "silhouette" | "rect" | "circle";
// Mode de gravure : plat, relief 3D tactile, ou lithophane rétroéclairé.
export type LayerEngraveMode = "normal" | "relief" | "lithophane" | "trace";

// Miroir du modèle pydantic Layer (envoyé au backend dans JobSpec.layers).
export interface JobLayer {
  id: string;
  data_b64: string; // source base64 (data URL accepté) : PNG/JPG, SVG ou PDF
  kind: LayerKind;
  op: LayerOp;
  cut_shape: LayerCutShape; // forme du contour si découpé (silhouette / rect / rond)
  engrave_mode: LayerEngraveMode; // gravure plate / relief 3D / lithophane
  relief_levels: number; // nb de couches de profondeur (relief/lithophane)
  relief_invert: boolean; // inverse le sens de profondeur (creux clair<->sombre)
  placement: Placement;
  adjust: ImageAdjust; // ajustements propres (calque gravé)
  pdf_page: number; // page PDF (0-based)
  name: string; // nom de fichier (affichage)
  pdf_pages: number; // nb de pages source (PDF)
  auto_eyelet: boolean; // 1 œillet d'accroche par objet séparé (si découpé)
  auto_eyelet_diameter_mm: number; // Ø du trou d'accroche
  auto_eyelet_ring_mm: number; // matière au-dessus du trou
}

// État FRONTEND d'un calque : JobLayer + aperçu rendu (jamais renvoyé au backend).
export interface Layer extends JobLayer {
  previewPng: string | null; // aperçu gravure (PNG base64)
  previewPx: { w: number; h: number } | null;
  polygons: [number, number][][] | null; // aperçu découpe (polygones mm)
  previewLoading?: boolean;
  previewError?: string | null;
}

export interface EngraveParams {
  power: number; // % 0..100 (max réel = power% * $30)
  speed: number; // mm/min (gravure)
  passes: number;
  line_interval_mm: number; // pas vertical entre lignes (=> DPI)
  laser_mode: LaserMode; // auto = M4 trait / M3 gris
  bidirectional: boolean;
  overscan_mm: number; // overscan manuel (si auto_overscan=false)
  auto_overscan: boolean; // overscan calculé depuis l'accél (d=v²/2a)
  accel_mm_s2: number; // accél machine ($120) pour auto_overscan
  bidir_offset_mm: number; // compensation du décalage bidirectionnel (mm)
  skip_white_mm: number; // gaps blancs >= seuil = G0 rapide ; < = G1 S0 (continu)
  min_power: number; // % plancher pour le PWM niveaux de gris
}

// Sous-ensemble « fidélité/rendu » d'EngraveParams, réglable indépendamment du
// curseur de profondeur (mode laser, overscan auto, compensation bidir).
export type EngraveOpts = Pick<
  EngraveParams,
  | "laser_mode"
  | "bidirectional"
  | "overscan_mm"
  | "auto_overscan"
  | "accel_mm_s2"
  | "bidir_offset_mm"
  | "skip_white_mm"
>;

export interface CutParams {
  power: number; // %
  speed: number; // mm/min
  passes: number;
  laser_mode: LaserMode; // M3 (constant) pour la découpe
  margin_mm: number; // décalage du contour vers l'extérieur
  threshold: number; // silhouette : pixels < threshold = dessin (0..255)
  simplify_mm: number; // tolérance de simplification (RDP)
  smoothing: number; // lissage en courbe (itérations Chaikin ; 0 = anguleux)
  shape: CutShape; // forme du contour de découpe
  corner_radius_mm: number; // rayon des coins (rounded_rect)
  auto_eyelet: boolean; // 1 œillet d'accroche par objet séparé détecté
  auto_eyelet_diameter_mm: number; // Ø du trou d'accroche auto
  auto_eyelet_ring_mm: number; // matière au-dessus du trou (bord haut de l'objet)
  tabs?: number; // ponts de maintien sur les contours extérieurs (0 = aucun)
  tab_width_mm?: number; // largeur d'un pont (mm)
  tabs_target?: "pieces" | "islands"; // pièces (restent en place) ou îlots (pochoir)
}

export interface HoleSpec {
  kind: HoleKind;
  x_mm: number; // centre X
  y_mm: number; // centre Y (Y vers le haut)
  diameter_mm: number; // trou rond
  slot_length_mm: number; // fente : longueur totale
  slot_width_mm: number; // fente : largeur
  angle_deg: number; // orientation de la fente
  integrate: boolean; // œillet renforcé : l'anneau fusionne avec le contour
  ring_mm: number; // largeur de matière autour du trou (mode intégré)
}

export interface TextSpec {
  text: string; // multi-ligne via \n ; vide = ignoré
  x_mm: number; // coin bas-gauche du bloc texte
  y_mm: number;
  height_mm: number; // hauteur de capitale visée
  bold: boolean;
}

export interface JobSpec {
  image_b64: string | null; // PNG/JPG en base64 (data URL accepté)
  layers: JobLayer[]; // calques supplémentaires (ADDITIFS à l'image principale)
  adjust: ImageAdjust;
  placement: Placement;
  op: OpKind;
  params: EngraveParams; // gravure
  cut: CutParams; // découpe du contour (op cut / engrave_cut)
  hole: HoleSpec; // trou d'accroche optionnel (découpé)
  text: TextSpec; // texte gravé optionnel
  s_max: number; // valeur de $30
  return_home: boolean; // G0 X0 Y0 en fin de job
  mirror?: boolean; // miroir gauche/droite (gravure de la face arrière)
}

export interface PreparedJob {
  gcode_id: string;
  line_count: number;
  est_time_s: number;
  bbox_mm: [number, number, number, number]; // x0,y0,x1,y1
  warnings: string[];
}

export interface TestGridSpec {
  power_min: number; // % (colonne gauche)
  power_max: number; // % (colonne droite)
  power_steps: number; // nombre de colonnes
  speed_min: number; // mm/min (ligne haut)
  speed_max: number; // mm/min (ligne bas)
  speed_steps: number; // nombre de lignes
  cell_mm: number;
  gap_mm: number;
  origin_x: number;
  origin_y: number;
  line_interval_mm: number;
  overscan_mm: number;
  laser_mode: LaserMode;
  passes: number;
  s_max: number;
  labels: boolean;
  return_home: boolean;
}

export interface TestGridPrepared {
  gcode_id: string;
  line_count: number;
  est_time_s: number;
  bbox_mm: [number, number, number, number];
  warnings: string[];
  powers: number[]; // puissances par colonne (gauche -> droite)
  speeds: number[]; // vitesses par ligne (haut -> bas)
}

export interface TestBidirSpec {
  speed: number; // mm/min (vitesse cible ; l'offset en dépend)
  power: number; // %
  offset_min_mm: number;
  offset_max_mm: number;
  offset_steps: number;
  bar_width_mm: number;
  bar_height_mm: number;
  gap_mm: number;
  origin_x: number;
  origin_y: number;
  line_interval_mm: number;
  s_max: number;
  labels: boolean;
  return_home: boolean;
}

export interface TestBidirPrepared {
  gcode_id: string;
  line_count: number;
  est_time_s: number;
  bbox_mm: [number, number, number, number];
  warnings: string[];
  offsets: number[]; // décalages testés (mm), gauche -> droite
}

export interface TestMinPowerSpec {
  speed: number;
  power_min: number;
  power_max: number;
  power_steps: number;
  bar_width_mm: number;
  bar_height_mm: number;
  gap_mm: number;
  origin_x: number;
  origin_y: number;
  line_interval_mm: number;
  s_max: number;
  labels: boolean;
  return_home: boolean;
}

export interface TestMinPowerPrepared {
  gcode_id: string;
  line_count: number;
  est_time_s: number;
  bbox_mm: [number, number, number, number];
  warnings: string[];
  powers: number[]; // puissances testées (%), gauche -> droite
}

export interface TestFocusSpec {
  length_mm: number;
  power: number;
  speed: number;
  passes: number;
  tick_every_mm: number;
  origin_x: number;
  origin_y: number;
  s_max: number;
  labels: boolean;
  return_home: boolean;
}

export interface TestFocusPrepared {
  gcode_id: string;
  line_count: number;
  est_time_s: number;
  bbox_mm: [number, number, number, number];
  warnings: string[];
}

export interface MaterialOp {
  kind: OpKind;
  power: number; // %
  speed: number; // mm/min
  passes: number;
  line_interval_mm: number;
  laser_mode: LaserMode;
  air_assist: boolean;
  notes: string;
}

export interface MaterialPreset {
  id: string;
  name: string; // FR
  category: string; // Bois, Cuir, Acrylique, Métal, Pierre, Papier, Textile, Autre
  thickness_mm: number | null;
  ops: MaterialOp[];
  safety: string; // avertissements (fumées, non coupable, etc.)
  builtin: boolean;
}

export interface MachineStatus {
  state: MachineState;
  mpos: [number, number, number];
  wpos: [number, number, number];
  feed: number;
  spindle: number; // S courant
  homed: boolean; // vrai après un $H réussi cette session
}

export interface JobProgress {
  running: boolean;
  line: number;
  total: number;
  percent: number;
  elapsed_s: number;
  eta_s: number;
  state: MachineState;
}

// ---------------------------------------------------------------------------
// Corps de requêtes / réponses REST (ARCHITECTURE.md §8.1)
// ---------------------------------------------------------------------------

export interface HealthResponse {
  status: string; // "ok"
  version: string;
}

export interface ImageProcessRequest {
  image_b64: string;
  adjust: ImageAdjust;
  width_mm: number;
  height_mm: number;
  line_interval_mm: number;
}

export interface ImageProcessResponse {
  preview_png_b64: string; // image traitée EXACTE = ce qui sera gravé
  px_w: number;
  px_h: number;
}

export interface SourceInfoResponse {
  pages: number; // nb de pages (PDF), 1 sinon
  aspect: number; // ratio largeur/hauteur naturel de la source
}

export interface ContourResponse {
  polygons: [number, number][][]; // contours (mm) de la silhouette du dessin
}

// --- Bibliothèque de projets ----------------------------------------------

export interface ProjectSave {
  name: string;
  image_b64: string; // data URL de l'image source
  adjust: ImageAdjust;
  placement: Placement;
  op: OpKind;
  depth_level: number;
  preset_id: string | null;
  cut: CutParams;
  hole: HoleSpec;
  text: TextSpec;
  ref_image: RefImage | null; // calque de référence (visuel, hors job)
  layers: JobLayer[]; // calques supplémentaires (images/SVG/PDF)
  s_max: number;
  mirror?: boolean;
}

export interface Project extends ProjectSave {
  id: string;
  created_at: string;
  updated_at: string;
  thumbnail_b64: string;
}

export interface ProjectSummary {
  id: string;
  name: string;
  op: OpKind;
  created_at: string;
  updated_at: string;
  thumbnail_b64: string; // miniature (data URL) pour la bibliothèque
}

export interface ConnectionState {
  config: ConnectionConfig;
  status: MachineStatus;
}

export interface DeleteResponse {
  deleted: boolean;
}

export interface JobHistoryEntry {
  date: string;
  status: string;
  summary: string;
  mirror: boolean;
  est_time_s: number | null;
  elapsed_s: number;
  lines_done: number;
  lines_total: number;
}

// ---------------------------------------------------------------------------
// WebSocket : messages CLIENT -> SERVEUR (§8.2)
// ---------------------------------------------------------------------------

export interface WsConnect {
  type: "connect";
  config?: ConnectionConfig;
}
export interface WsDisconnect {
  type: "disconnect";
}
export interface WsCommand {
  type: "command";
  line: string; // ligne console brute, ex: "$H"
}
export type RealtimeCmd =
  | "status"
  | "hold"
  | "resume"
  | "reset"
  | "unlock"
  | "jogcancel";
export interface WsRealtime {
  type: "realtime";
  cmd: RealtimeCmd;
}
export interface WsJog {
  type: "jog";
  dx: number;
  dy: number;
  feed: number;
}
export interface WsHome {
  type: "home";
}
export interface WsSetOrigin {
  type: "set_origin";
}
export interface WsRun {
  type: "run";
  gcode_id: string;
  home_before: boolean;
  frame_before: boolean;
  frame_power: number;
}
export interface WsPause {
  type: "pause";
}
export interface WsResume {
  type: "resume";
}
export interface WsStop {
  type: "stop";
}
export interface WsEstop {
  type: "estop";
}
export interface WsFrame {
  type: "frame";
  gcode_id: string;
  power: number;
}

// Union de tous les messages client -> serveur.
export type ClientMessage =
  | WsConnect
  | WsDisconnect
  | WsCommand
  | WsRealtime
  | WsJog
  | WsHome
  | WsSetOrigin
  | WsRun
  | WsPause
  | WsResume
  | WsStop
  | WsEstop
  | WsFrame;

// ---------------------------------------------------------------------------
// WebSocket : events SERVEUR -> CLIENT (§5, relayés tels quels par §8.2)
// ---------------------------------------------------------------------------

export type ConsoleDir = "tx" | "rx";

export interface StateEvent {
  type: "state";
  data: MachineStatus;
}
export interface ConsoleEvent {
  type: "console";
  dir: ConsoleDir;
  line: string;
}
export interface JobEvent {
  type: "job";
  data: JobProgress;
}
export interface AlarmEvent {
  type: "alarm";
  code: number;
  message: string;
}
export interface ConnectionEvent {
  type: "connection";
  connected: boolean;
  transport: TransportType;
}
export interface NoticeEvent {
  type: "notice";
  message: string;
}
export interface ErrorEvent {
  type: "error";
  message: string;
}

// Union de tous les events serveur -> client.
/** Réglages lus sur la machine à la connexion ($120 = accélération X, mm/s²). */
export interface MachineSettingsEvent {
  type: "machine_settings";
  accel_mm_s2: number;
}

export type ServerEvent =
  | MachineSettingsEvent
  | StateEvent
  | ConsoleEvent
  | JobEvent
  | AlarmEvent
  | ConnectionEvent
  | NoticeEvent
  | ErrorEvent;
