"""Modèles partagés (pydantic v2) : DTO API + WebSocket.

Source de vérité : §2 du contrat ARCHITECTURE.md. Les types TS du frontend
(``frontend/src/types.ts``) doivent en être le miroir exact. D'autres modules
backend dépendent de ces définitions : ne pas diverger.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Model(BaseModel):
    """Base de tous les modèles : interdit les flottants NaN / ±Inf partout."""

    model_config = ConfigDict(allow_inf_nan=False)


# --------------------------------------------------------------------------- #
# Enums (str)                                                                  #
# --------------------------------------------------------------------------- #
class TransportType(str, Enum):
    """Type de liaison vers la machine."""

    tcp = "tcp"
    serial = "serial"


class LaserMode(str, Enum):
    """Mode laser GRBL : M4 = puissance dynamique, M3 = puissance constante.

    ``auto`` (gravure raster uniquement) : M4 pour les tracés 1-bit / traits purs
    (gère l'accélération, pas de sur-brûlure aux extrémités), M3 pour les niveaux
    de gris / micro-segments (sinon la puissance s'effondre sur le flux WiFi).
    """

    dynamic = "M4"
    constant = "M3"
    auto = "auto"


class DitherMode(str, Enum):
    """Mode de tramage pour la conversion en niveaux de gris / 1-bit."""

    none = "none"  # niveaux de gris -> PWM (line-to-line)
    floyd = "floyd_steinberg"
    atkinson = "atkinson"
    jarvis = "jarvis"
    stucki = "stucki"
    sierra = "sierra"
    threshold = "threshold"  # seuil simple


class OpKind(str, Enum):
    """Nature de l'opération : gravure, découpe du contour, ou les deux."""

    engrave = "engrave"  # graver l'image (trame raster)
    cut = "cut"  # découper UNIQUEMENT le contour du dessin
    engrave_cut = "engrave_cut"  # graver l'image puis découper son contour


class HoleKind(str, Enum):
    """Type de trou d'accroche (œillet) à découper."""

    none = "none"
    round = "round"  # trou rond (Ø)
    slot = "slot"  # fente / capsule (pour ruban, sangle)


class CutShape(str, Enum):
    """Forme du contour de découpe."""

    silhouette = "silhouette"  # suit le contour du dessin (défaut)
    rounded_rect = "rounded_rect"  # rectangle à coins arrondis (étiquette)
    circle = "circle"  # cercle englobant
    pill = "pill"  # capsule (coins entièrement arrondis)


class LayerKind(str, Enum):
    """Nature de la source d'un calque importé."""

    raster = "raster"  # image matricielle (PNG/JPG)
    svg = "svg"  # dessin vectoriel SVG
    pdf = "pdf"  # document PDF (une page)
    dxf = "dxf"  # dessin CAO DXF (vectoriel, idéal découpe)


class LayerOp(str, Enum):
    """Ce qu'on fait d'un calque : graver (trame), découper (vectoriel), ou les deux."""

    engrave = "engrave"  # rasteriser + graver
    cut = "cut"  # tracer/découper les contours (silhouette)
    engrave_cut = "engrave_cut"  # graver l'image PUIS découper sa silhouette


class LayerCutShape(str, Enum):
    """Forme du contour de découpe d'un calque."""

    silhouette = "silhouette"  # suit le dessin (contour réel)
    rect = "rect"  # rectangle autour de l'emprise (+ marge)
    circle = "circle"  # cercle / ellipse inscrit dans l'emprise (+ marge)


class LayerEngraveMode(str, Enum):
    """Mode de gravure d'un calque : plat (trame) ou relief multi-couches."""

    normal = "normal"  # gravure trame classique (plate)
    relief = "relief"  # relief 3D tactile (sombre = creusé, multi-passes)
    lithophane = "lithophane"  # lithophane rétroéclairé (clair = creusé)
    trace = "trace"  # tracé des contours au trait (vectoriel, pas de balayage)


class MachineState(str, Enum):
    """États GRBL 1.1."""

    disconnected = "Disconnected"
    idle = "Idle"
    run = "Run"
    hold = "Hold"
    jog = "Jog"
    alarm = "Alarm"
    home = "Home"
    door = "Door"
    check = "Check"
    sleep = "Sleep"


# --------------------------------------------------------------------------- #
# Modèles                                                                      #
# --------------------------------------------------------------------------- #
class ConnectionConfig(_Model):
    """Configuration de connexion à la machine."""

    transport: TransportType = TransportType.tcp
    host: str = "192.168.4.1"  # IP du laser (à régler par l'utilisateur)
    port: int = 23  # 23 = GRBL brut (LaserGRBL/telnet)
    serial_device: str | None = None  # ex: /dev/ttyUSB0 si transport=serial
    baud: int = 115200


class ImageAdjust(_Model):
    """Ajustements d'image avant tramage."""

    brightness: float = Field(default=0.0, ge=-100.0, le=100.0)  # -100..100
    contrast: float = Field(default=0.0, ge=-100.0, le=100.0)  # -100..100
    gamma: float = Field(default=1.0, ge=0.1, le=3.0)  # 0.1..3.0
    sharpen: float = Field(default=0.0, ge=0.0, le=100.0)  # 0..100 (netteté ; 0 = off)
    invert: bool = False
    dither: DitherMode = DitherMode.floyd
    threshold: int = Field(default=128, ge=0, le=255)  # 0..255 (mode threshold)


class Placement(_Model):
    """Position et dimensions de l'image dans la zone de travail."""

    x_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)  # coin bas-gauche dans la zone
    y_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    width_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    height_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    rotation_deg: float = 0.0  # quarts de tour horaires (0/90/180/270), taille = taille FINALE

    @field_validator("rotation_deg")
    @classmethod
    def _quart_de_tour(cls, v: float) -> float:
        # Seuls les quarts de tour sont gérés : un angle libre serait arrondi en silence.
        if abs(v / 90.0 - round(v / 90.0)) > 1e-6:
            raise ValueError("La rotation doit être un multiple de 90°.")
        return v


class EngraveParams(_Model):
    """Paramètres de gravure / découpe."""

    power: int = Field(default=100, ge=0, le=100)  # % 0..100 (max réel = power% * $30)
    speed: int = Field(default=3000, ge=1, le=30000)  # mm/min (gravure)
    passes: int = Field(default=1, ge=1, le=50)
    line_interval_mm: float = Field(default=0.10, ge=0.02, le=2.0)  # pas vertical (=> DPI)
    laser_mode: LaserMode = LaserMode.auto  # auto = M4 trait / M3 gris (raster)
    bidirectional: bool = True
    overscan_mm: float = Field(default=2.0, ge=0.0, le=100.0)  # overscan manuel
    auto_overscan: bool = True  # overscan calculé depuis l'accél (d=v²/2a)
    accel_mm_s2: float = Field(default=300.0, gt=0.0, le=100000.0)  # accél ($120)
    bidir_offset_mm: float = Field(default=0.0, ge=-100.0, le=100.0)  # décalage bidir (mm)
    skip_white_mm: float = Field(default=4.0, ge=0.0, le=1000.0)  # seuil saut blanc G0
    min_power: int = Field(default=0, ge=0, le=100)  # % plancher pour le PWM niveaux de gris


class CutParams(_Model):
    """Paramètres de découpe du contour du dessin.

    La découpe trace le contour de la silhouette de l'image (pixels plus sombres
    que ``threshold``), éventuellement décalé vers l'extérieur de ``margin_mm``.
    """

    power: int = Field(default=100, ge=0, le=100)  # % (pleine puissance en découpe)
    speed: int = Field(default=350, ge=1, le=30000)  # mm/min (lent pour traverser)
    passes: int = Field(default=3, ge=1, le=50)  # multi-passes (le Pixi n'a pas d'axe Z)
    laser_mode: LaserMode = LaserMode.constant  # M3 constant pour la découpe
    margin_mm: float = Field(default=0.0, ge=-100.0, le=100.0)  # décalage contour (mm)
    threshold: int = Field(default=250, ge=0, le=255)  # silhouette : pixels < threshold
    simplify_mm: float = Field(default=0.3, ge=0.0, le=100.0)  # tolérance RDP (mm)
    smoothing: int = Field(default=2, ge=0, le=10)  # lissage Chaikin ; 0 = anguleux
    shape: CutShape = CutShape.silhouette  # forme du contour de découpe
    corner_radius_mm: float = Field(default=4.0, ge=0.0, le=100.0)  # rayon coins arrondis
    auto_eyelet: bool = False  # perce 1 œillet d'accroche par objet séparé détecté
    auto_eyelet_diameter_mm: float = Field(default=2.5, gt=0.0, le=100.0)  # Ø œillet auto
    auto_eyelet_ring_mm: float = Field(default=2.0, ge=0.0, le=100.0)  # matière bord haut
    # Ponts de maintien : petites attaches NON découpées sur les contours EXTÉRIEURS,
    # pour que la pièce ne tombe pas / ne bouge pas pendant la découpe (0 = aucun).
    tabs: int = Field(default=0, ge=0, le=12)
    tab_width_mm: float = Field(default=1.0, ge=0.2, le=5.0)
    # « pieces » : ponts sur les pièces (elles restent dans la plaque) ;
    # « islands » : POCHOIR, ponts sur les îlots (intérieur des lettres) qui restent
    # attachés à la plaque, les lettres découpées tombant.
    tabs_target: Literal["pieces", "islands"] = "pieces"


class HoleSpec(_Model):
    """Trou d'accroche (œillet) découpé dans la pièce (cut / engrave_cut).

    Centre en mm dans le repère de la zone (Y vers le haut). Pour ``round`` on
    utilise ``diameter_mm`` ; pour ``slot`` (fente/capsule) ``slot_length_mm`` ×
    ``slot_width_mm`` orientés de ``angle_deg``.
    """

    kind: HoleKind = HoleKind.none
    x_mm: float = Field(default=50.0, ge=-1000.0, le=1000.0)  # centre X
    y_mm: float = Field(default=90.0, ge=-1000.0, le=1000.0)  # centre Y (haut par défaut)
    diameter_mm: float = Field(default=4.0, gt=0.0, le=100.0)
    slot_length_mm: float = Field(default=12.0, gt=0.0, le=100.0)
    slot_width_mm: float = Field(default=3.0, gt=0.0, le=100.0)
    angle_deg: float = 0.0  # orientation de la fente (0 = horizontale)
    integrate: bool = False  # œillet RENFORCÉ : l'anneau fusionne avec le contour
    ring_mm: float = Field(default=2.5, ge=0.0, le=100.0)  # largeur matière (mode intégré)


class TextSpec(_Model):
    """Texte gravé (rendu Pillow -> trame raster) ajouté à la gravure.

    ``(x_mm, y_mm)`` = coin bas-gauche du bloc texte. ``height_mm`` vise la
    hauteur de capitale. Le texte peut être multi-ligne (``\\n``). Vide = ignoré.
    """

    text: str = ""
    x_mm: float = Field(default=10.0, ge=-1000.0, le=1000.0)
    y_mm: float = Field(default=6.0, ge=-1000.0, le=1000.0)
    height_mm: float = Field(default=8.0, gt=0, le=100)  # borné à la zone (sécurité)
    bold: bool = False


class Layer(_Model):
    """Un calque importé (image / SVG / PDF) posé sur la plaque.

    Chaque calque a sa propre source (``data_b64``), sa position/taille
    (``placement``) et sa nature (``op`` : gravé ou découpé). Les calques gravés
    utilisent leur propre ``adjust`` mais partagent les ``params`` du job (P/V/
    intervalle) ; les calques découpés partagent les ``cut`` du job. ``pdf_page``
    sélectionne la page d'un PDF (0-based).
    """

    id: str = ""  # identifiant côté client (traçabilité, non utilisé au rendu)
    data_b64: str  # source en base64 (data URL accepté) : PNG/JPG, SVG ou PDF
    kind: LayerKind = LayerKind.raster
    op: LayerOp = LayerOp.engrave
    cut_shape: LayerCutShape = LayerCutShape.silhouette  # forme du contour (si découpé)
    engrave_mode: LayerEngraveMode = LayerEngraveMode.normal  # plat / relief / lithophane
    relief_levels: int = Field(default=6, ge=2, le=24)  # couches de profondeur (relief)
    relief_invert: bool = False  # inverse le sens de profondeur (creux clair<->sombre)
    placement: Placement = Placement()
    adjust: ImageAdjust = ImageAdjust()  # ajustements propres (calque gravé)
    pdf_page: int = Field(default=0, ge=0, le=9999)  # page du PDF (0-based)
    name: str = ""  # nom de fichier (affichage UI ; ignoré au rendu)
    pdf_pages: int = 1  # nb de pages de la source (méta UI ; ignoré au rendu)
    # Œillet d'accroche auto PROPRE à ce calque (1 trou par objet séparé),
    # appliqué quand le calque est découpé (op cut / engrave_cut).
    auto_eyelet: bool = False
    auto_eyelet_diameter_mm: float = Field(default=2.5, gt=0.0, le=100.0)
    auto_eyelet_ring_mm: float = Field(default=2.0, ge=0.0, le=100.0)


class JobSpec(_Model):
    """Spécification complète d'un job soumis par le client.

    - **Image principale** : ``image_b64`` + ``op`` (gravure / découpe-contour /
      œillet / texte…), comme avant.
    - **Calques supplémentaires** (``layers``) : ADDITIFS. Chaque calque (image,
      SVG ou PDF) est gravé ou découpé à sa position ; les calques gravés
      partagent ``params``, les découpés partagent ``cut``. Émis en plus de
      l'image principale.
    """

    image_b64: str | None = None  # PNG/JPG en base64 (data URL accepté)
    layers: list[Layer] = []  # calques multiples (prioritaire sur image_b64)
    adjust: ImageAdjust = ImageAdjust()
    placement: Placement = Placement()
    op: OpKind = OpKind.engrave
    params: EngraveParams = EngraveParams()  # gravure
    cut: CutParams = CutParams()  # découpe du contour (op cut / engrave_cut)
    hole: HoleSpec = HoleSpec()  # trou d'accroche optionnel (découpé)
    text: TextSpec = TextSpec()  # texte gravé optionnel (engrave / engrave_cut)
    s_max: int = Field(default=1000, ge=1, le=100000)  # valeur de $30
    return_home: bool = True  # G0 X0 Y0 en fin de job
    # Miroir horizontal de toute la composition (gravure de la face ARRIÈRE d'une
    # plaque transparente, ex. acrylique éclairé par la tranche).
    mirror: bool = False


class PreparedJob(_Model):
    """Résultat de la préparation d'un job (gcode stocké en mémoire)."""

    gcode_id: str
    line_count: int
    est_time_s: float
    bbox_mm: tuple[float, float, float, float]  # x0,y0,x1,y1
    warnings: list[str] = []


class MaterialOp(_Model):
    """Une opération recommandée pour un matériau."""

    kind: OpKind
    power: int = Field(ge=0, le=100)  # %
    speed: int = Field(ge=1, le=30000)  # mm/min
    passes: int = Field(default=1, ge=1, le=50)
    line_interval_mm: float = Field(default=0.10, ge=0.02, le=2.0)
    laser_mode: LaserMode = LaserMode.dynamic
    air_assist: bool = False
    notes: str = ""


class MaterialPreset(_Model):
    """Preset matériau (builtin ou custom)."""

    id: str
    name: str  # FR
    category: str  # Bois, Cuir, Acrylique, Métal, Pierre, Papier, Textile, Autre
    thickness_mm: float | None = None
    ops: list[MaterialOp]
    safety: str = ""  # avertissements (fumées, non coupable, etc.)
    builtin: bool = True


class MachineStatus(_Model):
    """État courant de la machine."""

    state: MachineState = MachineState.disconnected
    mpos: tuple[float, float, float] = (0, 0, 0)
    wpos: tuple[float, float, float] = (0, 0, 0)
    feed: float = 0
    spindle: float = 0  # S courant
    homed: bool = False  # vrai après un $H réussi cette session


class JobProgress(_Model):
    """Progression d'un job en cours d'exécution."""

    running: bool = False
    line: int = 0
    total: int = 0
    percent: float = 0.0
    elapsed_s: float = 0.0
    eta_s: float = 0.0
    state: MachineState = MachineState.idle


class TestGridSpec(_Model):
    """Spécification d'une grille de test matière (calibration puissance/vitesse).

    Le laser grave une matrice de carrés : les COLONNES font varier la puissance
    (gauche -> droite, croissante), les LIGNES la vitesse (haut -> bas, croissante).
    Les valeurs sont gravées en bordure (étiquettes) pour repérer le meilleur carré.
    """

    power_min: int = Field(default=10, ge=0, le=100)  # % (colonne gauche)
    power_max: int = Field(default=90, ge=0, le=100)  # % (colonne droite)
    power_steps: int = Field(default=5, ge=1, le=40)  # nombre de colonnes
    speed_min: int = Field(default=1000, ge=1, le=30000)  # mm/min (ligne haut)
    speed_max: int = Field(default=4000, ge=1, le=30000)  # mm/min (ligne bas)
    speed_steps: int = Field(default=4, ge=1, le=40)  # nombre de lignes
    cell_mm: float = Field(default=8.0, gt=0.0, le=100.0)  # côté d'un carré
    gap_mm: float = Field(default=3.0, ge=0.0, le=100.0)  # espace entre carrés
    origin_x: float = Field(default=18.0, ge=-1000.0, le=1000.0)  # coin bas-gauche
    origin_y: float = Field(default=10.0, ge=-1000.0, le=1000.0)
    line_interval_mm: float = Field(default=0.12, ge=0.02, le=2.0)  # pas remplissage
    overscan_mm: float = Field(default=5.0, ge=0.0, le=100.0)  # lead-in laser éteint
    laser_mode: LaserMode = LaserMode.dynamic
    passes: int = Field(default=1, ge=1, le=50)
    s_max: int = Field(default=1000, ge=1, le=100000)  # valeur de $30
    labels: bool = True  # graver les valeurs en bordure
    return_home: bool = True


class TestGridPrepared(_Model):
    """Résultat de la préparation d'une grille de test (gcode stocké en mémoire)."""

    gcode_id: str
    line_count: int
    est_time_s: float
    bbox_mm: tuple[float, float, float, float]
    warnings: list[str] = []
    powers: list[int]  # valeurs de puissance par colonne (gauche -> droite)
    speeds: list[int]  # valeurs de vitesse par ligne (haut -> bas)


class TestBidirSpec(_Model):
    """Test de calibration du décalage bidirectionnel.

    Grave un peigne de barres verticales pleines en balayage ALLER-RETOUR, chaque
    barre avec un décalage candidat différent appliqué aux lignes « retour ». À la
    bonne valeur, le bord de la barre est net/droit ; sinon il est dédoublé en
    dents de scie. Le décalage dépend de la VITESSE : on grave à ``speed`` cible.
    """

    speed: int = Field(default=3000, ge=1, le=30000)  # mm/min (vitesse cible)
    power: int = Field(default=60, ge=0, le=100)  # %
    offset_min_mm: float = Field(default=-0.30, ge=-100.0, le=100.0)  # offset min (mm)
    offset_max_mm: float = Field(default=0.30, ge=-100.0, le=100.0)  # offset max (mm)
    offset_steps: int = Field(default=7, ge=1, le=40)  # nombre de barres testées
    bar_width_mm: float = Field(default=1.4, gt=0.0, le=100.0)  # largeur barre
    bar_height_mm: float = Field(default=20.0, gt=0.0, le=100.0)  # hauteur barres
    gap_mm: float = Field(default=6.0, ge=0.0, le=100.0)  # espace entre barres
    origin_x: float = Field(default=14.0, ge=-1000.0, le=1000.0)  # coin bas-gauche
    origin_y: float = Field(default=12.0, ge=-1000.0, le=1000.0)
    line_interval_mm: float = Field(default=0.12, ge=0.02, le=2.0)  # pas remplissage
    s_max: int = Field(default=1000, ge=1, le=100000)  # valeur de $30
    labels: bool = True  # graver le décalage (×100) sous chaque barre
    return_home: bool = True


class TestBidirPrepared(_Model):
    """Résultat de la préparation d'un test de décalage bidirectionnel."""

    gcode_id: str
    line_count: int
    est_time_s: float
    bbox_mm: tuple[float, float, float, float]
    warnings: list[str] = []
    offsets: list[float]  # décalages testés (mm), gauche -> droite


class TestMinPowerSpec(_Model):
    """Test du seuil d'amorçage (puissance minimale qui laisse une marque).

    Grave un peigne de barres à puissance croissante (par petits pas) à vitesse
    fixe. La PREMIÈRE barre visible donne le seuil min-power du matériau (à caler
    pour le blanc des photos / le plancher PWM).
    """

    speed: int = Field(default=3000, ge=1, le=30000)  # mm/min (vitesse fixe)
    power_min: int = Field(default=0, ge=0, le=100)  # % (barre gauche)
    power_max: int = Field(default=30, ge=0, le=100)  # % (barre droite)
    power_steps: int = Field(default=16, ge=1, le=40)  # nombre de barres
    bar_width_mm: float = Field(default=2.0, gt=0.0, le=100.0)
    bar_height_mm: float = Field(default=12.0, gt=0.0, le=100.0)
    gap_mm: float = Field(default=1.5, ge=0.0, le=100.0)
    origin_x: float = Field(default=14.0, ge=-1000.0, le=1000.0)
    origin_y: float = Field(default=14.0, ge=-1000.0, le=1000.0)
    line_interval_mm: float = Field(default=0.12, ge=0.02, le=2.0)
    s_max: int = Field(default=1000, ge=1, le=100000)
    labels: bool = True
    return_home: bool = True


class TestMinPowerPrepared(_Model):
    """Résultat de la préparation d'un test de seuil min-power."""

    gcode_id: str
    line_count: int
    est_time_s: float
    bbox_mm: tuple[float, float, float, float]
    warnings: list[str] = []
    powers: list[int]  # puissances testées (%), gauche -> droite


class TestFocusSpec(_Model):
    """Rampe de focus (sans axe Z) : trait fin + règle graduée gravée.

    On grave un trait vertical fin et une graduation en mm. L'utilisateur incline
    légèrement la matière (cale) le long du trait : la portion la plus FINE du
    trait indique la hauteur de focus optimale, lue sur la graduation.
    """

    length_mm: float = Field(default=40.0, gt=0.0, le=100.0)  # longueur du trait
    power: int = Field(default=35, ge=0, le=100)  # %
    speed: int = Field(default=600, ge=1, le=30000)  # mm/min (lent : trait marqué)
    passes: int = Field(default=1, ge=1, le=50)
    tick_every_mm: float = Field(default=5.0, gt=0.0, le=100.0)  # graduation
    origin_x: float = Field(default=45.0, ge=-1000.0, le=1000.0)  # X du trait
    origin_y: float = Field(default=12.0, ge=-1000.0, le=1000.0)  # bas du trait
    s_max: int = Field(default=1000, ge=1, le=100000)
    labels: bool = True
    return_home: bool = True


class TestFocusPrepared(_Model):
    """Résultat de la préparation d'une rampe de focus."""

    gcode_id: str
    line_count: int
    est_time_s: float
    bbox_mm: tuple[float, float, float, float]
    warnings: list[str] = []


# --------------------------------------------------------------------------- #
# Bibliothèque de projets (sauvegarde / rappel de designs)                     #
# --------------------------------------------------------------------------- #
class RefImage(_Model):
    """Image de RÉFÉRENCE (calque d'alignement) sauvegardée avec un projet.

    Purement visuelle : n'entre JAMAIS dans le job/gcode. ``dataUrl`` reprend le
    nom de champ du frontend (data URL de l'image).
    """

    dataUrl: str
    x_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    y_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    width_mm: float = Field(default=80.0, gt=0.0, le=1000.0)
    height_mm: float = Field(default=60.0, gt=0.0, le=1000.0)
    opacity: float = Field(default=0.5, ge=0.0, le=1.0)


class ProjectSave(_Model):
    """État complet d'un design à sauvegarder (envoyé par le client)."""

    name: str
    image_b64: str  # source (data URL accepté) : permet de tout recharger
    adjust: ImageAdjust = ImageAdjust()
    placement: Placement = Placement()
    op: OpKind = OpKind.engrave
    depth_level: int = Field(default=50, ge=0, le=100)  # curseur de profondeur
    preset_id: str | None = None  # preset matériau sélectionné, si applicable
    cut: CutParams = CutParams()
    hole: HoleSpec = HoleSpec()  # trou d'accroche sauvegardé avec le design
    text: TextSpec = TextSpec()  # texte gravé sauvegardé avec le design
    ref_image: RefImage | None = None  # calque de référence (visuel, hors job)
    layers: list[Layer] = []  # calques supplémentaires (images/SVG/PDF)
    s_max: int = Field(default=1000, ge=1, le=100000)
    mirror: bool = False  # miroir gauche/droite (gravure de la face arrière)


class Project(ProjectSave):
    """Projet sauvegardé (état complet + métadonnées + miniature)."""

    id: str
    created_at: str  # ISO 8601 UTC
    updated_at: str
    thumbnail_b64: str  # miniature (data URL PNG) pour la bibliothèque


class ProjectSummary(_Model):
    """Entrée de liste de la bibliothèque (sans l'image source lourde)."""

    id: str
    name: str
    op: OpKind
    created_at: str
    updated_at: str
    thumbnail_b64: str
