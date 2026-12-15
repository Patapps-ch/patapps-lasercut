"""Routes REST (§8.1 du contrat ARCHITECTURE.md), préfixe ``/api``.

Le routeur est créé par :func:`create_router` afin que ``main.py`` puisse
injecter les dépendances partagées (``GrblController``, ``PresetService`` et le
store gcode en mémoire) via ``app.state``. Toutes les routes lisent ces
dépendances depuis ``request.app.state`` : aucune instance globale ici.

Partage du store gcode
----------------------
``/job/prepare`` construit le programme gcode via ``engine.job.build_job`` puis
mémorise les lignes dans le dict ``app.state.gcode_store`` (clé = ``gcode_id``
généré par ``uuid4``). Ce dict est le même objet que celui consulté par la
couche WebSocket (``ws.py``) au moment du ``run`` et par ``/job/{id}/gcode``
pour le téléchargement. Il vit le temps du process (mémoire, non persistant).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
from collections import OrderedDict
import io
from uuid import uuid4

import numpy as np
from fastapi import APIRouter, HTTPException, Request, Response
from PIL import Image, ImageDraw
from pydantic import BaseModel, ConfigDict, Field

from ..config import get_settings
from ..connection_store import save_connection
from ..engine import image_pipeline, relief, sources
from ..engine.contour import image_to_contours
from .. import camera, discovery
from ..engine.job import BED_SIZE_MM, build_job, estimate_time
from ..engine.testgrid import (
    build_bidir_test,
    build_focus_ramp,
    build_minpower_test,
    build_test_grid,
)
from ..models import (
    ConnectionConfig,
    MachineState,
    ImageAdjust,
    JobSpec,
    LayerCutShape,
    LayerEngraveMode,
    LayerKind,
    LayerOp,
    MaterialPreset,
    OpKind,
    PreparedJob,
    Project,
    ProjectSave,
    ProjectSummary,
    TestBidirPrepared,
    TestBidirSpec,
    TestFocusPrepared,
    TestFocusSpec,
    TestGridPrepared,
    TestGridSpec,
    TestMinPowerPrepared,
    TestMinPowerSpec,
)

# Limites de taille d'entrée (protection mémoire / CPU).
_MAX_IMAGE_B64_CHARS = 55_000_000
_MAX_RASTER_PIXELS = image_pipeline.MAX_RASTER_PIXELS
_RASTER_TOO_LARGE_MSG = (
    "Image trop grande pour cet intervalle de ligne : "
    "réduis la taille ou augmente l'intervalle"
)


class _RouteModel(BaseModel):
    """Base des schémas spécifiques aux routes : interdit NaN / ±Inf."""

    model_config = ConfigDict(allow_inf_nan=False)


# --------------------------------------------------------------------------- #
# Store G-code borné (LRU)                                                     #
# --------------------------------------------------------------------------- #
class GcodeStore(OrderedDict[str, list[str]]):
    """Store LRU borné de programmes G-code en mémoire.

    Conserve au plus ``max_items`` jobs récents (défaut 12) pour éviter une
    croissance mémoire sans fin. Utilisable comme un ``dict`` (``[k] = v``,
    ``.get(k)``, ``k in store``).
    """

    def __init__(self, max_items: int = 12) -> None:
        super().__init__()
        self.max_items = max(1, int(max_items))

    def __setitem__(self, key: str, value: list[str]) -> None:
        if key in self:
            self.move_to_end(key)
        super().__setitem__(key, value)
        while len(self) > self.max_items:
            self.popitem(last=False)

    def get(self, key: str, default: list[str] | None = None) -> list[str] | None:  # type: ignore[override]
        if key in self:
            self.move_to_end(key)
            return super().__getitem__(key)
        return default


# --------------------------------------------------------------------------- #
# Schémas de corps spécifiques aux routes (non partagés dans models.py)        #
# --------------------------------------------------------------------------- #
class ImageProcessRequest(_RouteModel):
    """Corps de ``POST /image/process``."""

    image_b64: str
    adjust: ImageAdjust = ImageAdjust()
    width_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    height_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    line_interval_mm: float = Field(default=0.10, ge=0.02, le=2.0)


class ImageProcessResponse(_RouteModel):
    """Réponse de ``POST /image/process`` : image traitée EXACTE (= gravée)."""

    preview_png_b64: str
    px_w: int
    px_h: int


class ContourRequest(_RouteModel):
    """Corps de ``POST /image/contour`` (aperçu du contour de découpe)."""

    image_b64: str
    x_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    y_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    width_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    height_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    threshold: int = Field(default=250, ge=0, le=255)
    margin_mm: float = Field(default=0.0, ge=-100.0, le=100.0)
    simplify_mm: float = Field(default=0.3, ge=0.0, le=100.0)
    smoothing: int = Field(default=2, ge=0, le=10)
    # Œillet renforcé intégré (optionnel) : disque (centre + rayon extérieur).
    eyelet_x_mm: float | None = Field(default=None, ge=-1000.0, le=1000.0)
    eyelet_y_mm: float | None = Field(default=None, ge=-1000.0, le=1000.0)
    eyelet_r_mm: float | None = Field(default=None, gt=0.0, le=100.0)
    # Œillets AUTO : 1 trou d'accroche par objet séparé détecté.
    auto_eyelet: bool = False
    auto_eyelet_diameter_mm: float = Field(default=2.5, gt=0.0, le=100.0)
    auto_eyelet_ring_mm: float = Field(default=2.0, ge=0.0, le=100.0)


class ContourResponse(_RouteModel):
    """Réponse de ``POST /image/contour`` : polygones (mm) du contour du dessin."""

    polygons: list[list[tuple[float, float]]]


class LayerProcessRequest(_RouteModel):
    """Corps de ``POST /layer/process`` : aperçu de GRAVURE d'un calque (tout type)."""

    data_b64: str  # PNG/JPG, SVG ou PDF en base64 (data URL accepté)
    kind: LayerKind = LayerKind.raster
    adjust: ImageAdjust = ImageAdjust()
    width_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    height_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    line_interval_mm: float = Field(default=0.10, ge=0.02, le=2.0)
    pdf_page: int = Field(default=0, ge=0, le=9999)
    rotation_deg: float = Field(default=0.0, ge=-360.0, le=360.0)  # quarts de tour horaires
    # Mode tracé : mêmes réglages de silhouette que le job (seuil, lissage).
    threshold: int = Field(default=250, ge=0, le=255)
    smoothing: int = Field(default=2, ge=0, le=10)
    engrave_mode: LayerEngraveMode = LayerEngraveMode.normal
    relief_levels: int = Field(default=6, ge=2, le=24)
    relief_invert: bool = False


class LayerContourRequest(_RouteModel):
    """Corps de ``POST /layer/contour`` : aperçu de DÉCOUPE d'un calque (tout type)."""

    data_b64: str
    kind: LayerKind = LayerKind.raster
    cut_shape: LayerCutShape = LayerCutShape.silhouette
    x_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    y_mm: float = Field(default=0.0, ge=-1000.0, le=1000.0)
    width_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    height_mm: float = Field(default=50.0, gt=0.0, le=1000.0)
    threshold: int = Field(default=250, ge=0, le=255)
    margin_mm: float = Field(default=0.0, ge=-100.0, le=100.0)
    simplify_mm: float = Field(default=0.3, ge=0.0, le=100.0)
    smoothing: int = Field(default=2, ge=0, le=10)
    pdf_page: int = Field(default=0, ge=0, le=9999)
    rotation_deg: float = Field(default=0.0, ge=-360.0, le=360.0)
    stencil_bridges: int = Field(default=0, ge=0, le=12)  # pochoir : ponts par îlot
    bridge_mm: float = Field(default=1.0, ge=0.2, le=5.0)
    auto_eyelet: bool = False
    auto_eyelet_diameter_mm: float = Field(default=2.5, gt=0.0, le=100.0)
    auto_eyelet_ring_mm: float = Field(default=2.0, ge=0.0, le=100.0)


class SourceInfoRequest(_RouteModel):
    """Corps de ``POST /source/info`` : métadonnées d'une source importée."""

    data_b64: str
    kind: LayerKind = LayerKind.raster
    pdf_page: int = Field(default=0, ge=0, le=9999)


class SourceInfoResponse(_RouteModel):
    """Réponse de ``POST /source/info`` : nb de pages + ratio largeur/hauteur."""

    pages: int
    aspect: float  # largeur / hauteur naturel de la source


class HealthResponse(_RouteModel):
    """Réponse de ``GET /health``."""

    status: str
    version: str


class DeletedResponse(_RouteModel):
    """Réponse de ``DELETE /presets/{id}``."""

    deleted: bool


class ConnectionResponse(_RouteModel):
    """Réponse de ``GET /connection`` : config mémorisée + état machine."""

    config: ConnectionConfig
    status: object  # MachineStatus sérialisé par le controller


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #
def _check_b64_size(data_b64: str) -> None:
    """Refuse une chaîne base64 > 55 Mo caractères (~40 Mo décodés) avec 413."""
    if len(data_b64) > _MAX_IMAGE_B64_CHARS:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (max 40 Mo)")


def _decode_image_b64(image_b64: str) -> bytes:
    """Décode une image base64 (data URL accepté) en octets bruts.

    Lève ``HTTPException 413`` au-delà de 40 Mo ou ``400`` si le base64 est invalide.
    """
    _check_b64_size(image_b64)
    payload = image_b64.strip()
    # Accepte un data URL "data:image/png;base64,...." : on garde la partie utile.
    if payload.startswith("data:"):
        comma = payload.find(",")
        if comma != -1:
            payload = payload[comma + 1 :]
    try:
        return base64.b64decode(payload, validate=False)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Image base64 invalide : {exc}") from exc


def _checked_raster_size(
    width_mm: float, height_mm: float, line_interval_mm: float
) -> tuple[int, int]:
    """Calcule ``(px_w, px_h)`` depuis mm/intervalle et refuse au-delà de 40 Mpx."""
    if line_interval_mm <= 0:
        raise HTTPException(
            status_code=400, detail="line_interval_mm doit être strictement positif"
        )
    px_w = max(1, round(width_mm / line_interval_mm))
    px_h = max(1, round(height_mm / line_interval_mm))
    if px_w * px_h > _MAX_RASTER_PIXELS:
        raise HTTPException(status_code=400, detail=_RASTER_TOO_LARGE_MSG)
    return px_w, px_h


# --------------------------------------------------------------------------- #
# Construction du routeur                                                       #
# --------------------------------------------------------------------------- #
class CalibCrossSpec(BaseModel):
    """Réglages de gravure des croix de calibration caméra."""

    power: int = Field(default=20, ge=1, le=100)
    speed: int = Field(default=1200, ge=1, le=30000)
    s_max: int = Field(default=1000, ge=1, le=100000)


class GridCalibSpec(BaseModel):
    """3 clics (px de la photo brute) : croisements 0/0, X=50 et Y=50 de la grille du tapis."""

    clicks: list[tuple[float, float]] = Field(min_length=3, max_length=3)


class OffsetSpec(BaseModel):
    """Décalage machine = tapis + (dx, dy), en mm."""

    dx: float = Field(default=0.0, ge=-30.0, le=30.0)
    dy: float = Field(default=0.0, ge=-30.0, le=30.0)


def create_router() -> APIRouter:
    """Crée le routeur REST préfixé ``/api``.

    Les dépendances (controller, presets, store gcode) sont récupérées à la
    volée depuis ``request.app.state`` pour partager les singletons créés dans
    le lifespan de ``main.py``.
    """
    router = APIRouter(prefix="/api")

    # ----------------------------------------------------------------------- #
    # Santé                                                                    #
    # ----------------------------------------------------------------------- #
    @router.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        """État du service + version applicative."""
        return HealthResponse(status="ok", version=get_settings().version)

    # ----------------------------------------------------------------------- #
    # Presets matériaux                                                        #
    # ----------------------------------------------------------------------- #
    @router.get("/presets", response_model=list[MaterialPreset])
    async def list_presets(request: Request) -> list[MaterialPreset]:
        """Liste des presets builtin + custom."""
        return request.app.state.presets.list()

    @router.post("/presets", response_model=MaterialPreset)
    async def create_preset(preset: MaterialPreset, request: Request) -> MaterialPreset:
        """Crée un preset custom (persisté dans le volume de données)."""
        return request.app.state.presets.create(preset)

    @router.delete("/presets/{preset_id}", response_model=DeletedResponse)
    async def delete_preset(preset_id: str, request: Request) -> DeletedResponse:
        """Supprime un preset custom (les builtin ne sont pas supprimables)."""
        return DeletedResponse(deleted=request.app.state.presets.delete(preset_id))

    # ----------------------------------------------------------------------- #
    # Bibliothèque de projets (sauvegarde / rappel de designs)                 #
    # ----------------------------------------------------------------------- #
    @router.get("/projects", response_model=list[ProjectSummary])
    async def list_projects(request: Request) -> list[ProjectSummary]:
        """Liste les projets sauvegardés (résumés + miniatures, récents d'abord)."""
        return request.app.state.projects.list()

    @router.post("/projects", response_model=Project)
    async def create_project(save: ProjectSave, request: Request) -> Project:
        """Sauvegarde le design courant comme nouveau projet (génère la miniature)."""
        return request.app.state.projects.create(save)

    @router.get("/projects/{project_id}", response_model=Project)
    async def get_project(project_id: str, request: Request) -> Project:
        """Charge un projet complet (image source + tous les réglages)."""
        project = request.app.state.projects.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Projet introuvable")
        return project

    @router.delete("/projects/{project_id}", response_model=DeletedResponse)
    async def delete_project(project_id: str, request: Request) -> DeletedResponse:
        """Supprime un projet de la bibliothèque."""
        return DeletedResponse(deleted=request.app.state.projects.delete(project_id))

    # ----------------------------------------------------------------------- #
    # Traitement d'image : renvoie l'image traitée EXACTE en PNG base64        #
    # ----------------------------------------------------------------------- #
    @router.post("/image/process", response_model=ImageProcessResponse)
    async def image_process(body: ImageProcessRequest) -> ImageProcessResponse:
        """Applique le pipeline image (ajustements + tramage) et renvoie le PNG.

        Le rendu correspond EXACTEMENT à la trame qui sera gravée : on convertit
        directement le tableau ``uint8`` issu de ``to_raster`` en PNG niveaux de
        gris (0 = brûler le plus, 255 = ne pas brûler).
        """
        data = _decode_image_b64(body.image_b64)
        _checked_raster_size(body.width_mm, body.height_mm, body.line_interval_mm)
        try:
            img = image_pipeline.load_image(data)
        except Exception as exc:  # PIL lève des exceptions variées sur image corrompue.
            raise HTTPException(status_code=400, detail=f"Image illisible : {exc}") from exc

        try:
            arr = image_pipeline.to_raster(
                img,
                width_mm=body.width_mm,
                height_mm=body.height_mm,
                line_interval_mm=body.line_interval_mm,
                adjust=body.adjust,
            )
            px_h, px_w = int(arr.shape[0]), int(arr.shape[1])

            # Aperçu : si l'image source a de la transparence, on la PRÉSERVE (PNG RGBA)
            # pour que les zones transparentes laissent voir le calque de référence /
            # le plateau au lieu de les masquer en blanc opaque. Sinon, niveaux de gris.
            alpha = image_pipeline.load_alpha(data, px_w=px_w, px_h=px_h)
            if alpha is not None and alpha.shape == arr.shape:
                rgba = np.dstack([arr, arr, arr, alpha]).astype(np.uint8)
                preview = Image.fromarray(rgba, mode="RGBA")
            else:
                preview = Image.fromarray(arr, mode="L")
            buffer = io.BytesIO()
            preview.save(buffer, format="PNG")
            preview_b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
        except (ValueError, ArithmeticError, MemoryError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return ImageProcessResponse(preview_png_b64=preview_b64, px_w=px_w, px_h=px_h)

    # ----------------------------------------------------------------------- #
    # Contour de découpe : polygones (mm) de la silhouette du dessin           #
    # ----------------------------------------------------------------------- #
    @router.post("/image/contour", response_model=ContourResponse)
    async def image_contour(body: ContourRequest) -> ContourResponse:
        """Extrait le contour du dessin pour l'aperçu (tracé de découpe)."""
        data = _decode_image_b64(body.image_b64)
        eyelet = None
        if body.eyelet_x_mm is not None and body.eyelet_y_mm is not None and body.eyelet_r_mm is not None:
            eyelet = (body.eyelet_x_mm, body.eyelet_y_mm, body.eyelet_r_mm)
        try:
            polys = image_to_contours(
                data,
                x_mm=body.x_mm,
                y_mm=body.y_mm,
                width_mm=body.width_mm,
                height_mm=body.height_mm,
                threshold=body.threshold,
                margin_mm=body.margin_mm,
                simplify_mm=body.simplify_mm,
                smoothing=body.smoothing,
                eyelet=eyelet,
            )
        except Exception as exc:  # image illisible / paramètres invalides
            raise HTTPException(status_code=400, detail=f"Contour impossible : {exc}") from exc
        if body.auto_eyelet:
            try:
                polys = polys + sources.source_eyelets(
                    data,
                    LayerKind.raster,
                    x_mm=body.x_mm,
                    y_mm=body.y_mm,
                    width_mm=body.width_mm,
                    height_mm=body.height_mm,
                    diameter_mm=body.auto_eyelet_diameter_mm,
                    ring_mm=body.auto_eyelet_ring_mm,
                    threshold=body.threshold,
                )
            except Exception:  # aperçu des œillets non bloquant
                pass
        return ContourResponse(polygons=polys)

    # ----------------------------------------------------------------------- #
    # Calques : aperçu gravure / découpe pour PNG-JPG, SVG et PDF              #
    # ----------------------------------------------------------------------- #
    # Cache des derniers aperçus : une requête IDENTIQUE (rechargement de la page,
    # reprise d'un brouillon, retour au même réglage) ne refait pas des secondes
    # de calcul. Clé = empreinte du corps complet de la requête.
    preview_cache: GcodeStore = GcodeStore(max_items=24)

    def _cache_key(kind: str, body: BaseModel) -> str:
        return kind + hashlib.sha1(body.model_dump_json().encode("utf-8")).hexdigest()

    @router.post("/layer/process", response_model=ImageProcessResponse)
    async def layer_process(body: LayerProcessRequest) -> ImageProcessResponse:
        key = _cache_key("p", body)
        hit = preview_cache.get(key)
        if hit is not None:
            return hit  # type: ignore[return-value]
        res = await _layer_process(body)
        preview_cache[key] = res  # type: ignore[assignment]
        return res

    async def _layer_process(body: LayerProcessRequest) -> ImageProcessResponse:
        """Aperçu de GRAVURE d'un calque (raster/SVG/PDF) : PNG traité EXACT.

        La source est d'abord rasterisée (SVG via renderPM, PDF via PDFium) puis
        passée dans le pipeline image -> trame. La transparence n'est préservée
        que pour les sources raster (SVG/PDF sont aplaties sur blanc).
        """
        data = _decode_image_b64(body.data_b64)
        line_interval = body.line_interval_mm if body.line_interval_mm > 0 else 0.10
        px_w, px_h = _checked_raster_size(body.width_mm, body.height_mm, line_interval)
        try:
            img = sources.rasterize_source(
                data, body.kind, px_w=px_w, px_h=px_h, pdf_page=body.pdf_page,
                rotation_deg=body.rotation_deg,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Source illisible : {exc}") from exc

        # Aperçu RELIEF : rendu VISUEL 3D (emboss ombré pour le relief bois,
        # rétroéclairé pour le lithophane) : montre ce que la pièce donnera, pas
        # une simple carte de gris (illisible pour l'œil).
        if body.engrave_mode == LayerEngraveMode.trace:
            # Aperçu du TRACÉ au trait : les traits qui seront suivis, en noir fin.
            try:
                polys = sources.layer_contours(
                    data,
                    body.kind,
                    cut_shape=LayerCutShape.silhouette,
                    x_mm=0.0,
                    y_mm=0.0,
                    width_mm=body.width_mm,
                    height_mm=body.height_mm,
                    simplify_mm=0.1,
                    threshold=body.threshold,
                    smoothing=body.smoothing,
                    pdf_page=body.pdf_page,
                    rotation_deg=body.rotation_deg,
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Source illisible : {exc}") from exc
            canvas = Image.new("L", (px_w, px_h), 255)
            draw = ImageDraw.Draw(canvas)
            lw = max(1, round(0.25 / line_interval))
            for poly in polys:
                pts = [
                    (x / body.width_mm * px_w, (body.height_mm - y) / body.height_mm * px_h)
                    for x, y in poly
                ]
                if len(pts) >= 2:
                    draw.line(pts, fill=0, width=lw)
            buf = io.BytesIO()
            canvas.save(buf, format="PNG")
            return ImageProcessResponse(
                preview_png_b64=base64.b64encode(buf.getvalue()).decode("ascii"),
                px_w=px_w,
                px_h=px_h,
            )

        if body.engrave_mode != LayerEngraveMode.normal:
            try:
                gray = image_pipeline.to_gray(
                    img,
                    width_mm=body.width_mm,
                    height_mm=body.height_mm,
                    line_interval_mm=line_interval,
                    adjust=body.adjust,
                )
                levels = max(2, min(int(body.relief_levels), 24))
                deep_is_dark = (
                    (body.engrave_mode == LayerEngraveMode.relief) != body.relief_invert
                )
                rgb = relief.preview_render(
                    gray,
                    levels=levels,
                    deep_is_dark=deep_is_dark,
                    lithophane=(body.engrave_mode == LayerEngraveMode.lithophane),
                )
                r_h, r_w = int(rgb.shape[0]), int(rgb.shape[1])
                buf = io.BytesIO()
                Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
                preview_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            except (ValueError, ArithmeticError, MemoryError, OSError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return ImageProcessResponse(
                preview_png_b64=preview_b64,
                px_w=r_w,
                px_h=r_h,
            )

        try:
            arr = image_pipeline.to_raster(
                img,
                width_mm=body.width_mm,
                height_mm=body.height_mm,
                line_interval_mm=line_interval,
                adjust=body.adjust,
            )
            p_h, p_w = int(arr.shape[0]), int(arr.shape[1])
            alpha = (
                image_pipeline.load_alpha(data, px_w=p_w, px_h=p_h)
                if body.kind == LayerKind.raster
                else None
            )
            if alpha is not None and alpha.shape == arr.shape:
                rgba = np.dstack([arr, arr, arr, alpha]).astype(np.uint8)
                preview = Image.fromarray(rgba, mode="RGBA")
            else:
                preview = Image.fromarray(arr, mode="L")
            buffer = io.BytesIO()
            preview.save(buffer, format="PNG")
            preview_b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
        except (ValueError, ArithmeticError, MemoryError, OSError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return ImageProcessResponse(preview_png_b64=preview_b64, px_w=p_w, px_h=p_h)

    @router.post("/layer/contour", response_model=ContourResponse)
    async def layer_contour(body: LayerContourRequest) -> ContourResponse:
        key = _cache_key("c", body)
        hit = preview_cache.get(key)
        if hit is not None:
            return hit  # type: ignore[return-value]
        res = await _layer_contour(body)
        preview_cache[key] = res  # type: ignore[assignment]
        return res

    async def _layer_contour(body: LayerContourRequest) -> ContourResponse:
        """Aperçu de DÉCOUPE d'un calque : polygones (mm). SVG = vrai vectoriel."""
        data = _decode_image_b64(body.data_b64)
        try:
            polys = sources.layer_contours(
                data,
                body.kind,
                cut_shape=body.cut_shape,
                x_mm=body.x_mm,
                y_mm=body.y_mm,
                width_mm=body.width_mm,
                height_mm=body.height_mm,
                threshold=body.threshold,
                margin_mm=body.margin_mm,
                simplify_mm=body.simplify_mm,
                smoothing=body.smoothing,
                pdf_page=body.pdf_page,
                rotation_deg=body.rotation_deg,
                stencil_bridges=body.stencil_bridges,
                bridge_mm=body.bridge_mm,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Contour impossible : {exc}") from exc
        if body.auto_eyelet:
            try:
                polys = polys + sources.source_eyelets(
                    data,
                    body.kind,
                    x_mm=body.x_mm,
                    y_mm=body.y_mm,
                    width_mm=body.width_mm,
                    height_mm=body.height_mm,
                    diameter_mm=body.auto_eyelet_diameter_mm,
                    ring_mm=body.auto_eyelet_ring_mm,
                    threshold=body.threshold,
                    pdf_page=body.pdf_page,
                    rotation_deg=body.rotation_deg,
                )
            except Exception:  # aperçu des œillets non bloquant
                pass
        return ContourResponse(polygons=polys)

    @router.post("/source/info", response_model=SourceInfoResponse)
    async def source_info_route(body: SourceInfoRequest) -> SourceInfoResponse:
        """Métadonnées d'une source importée : nb de pages (PDF) + ratio naturel."""
        data = _decode_image_b64(body.data_b64)
        try:
            pages, aspect = sources.source_info(data, body.kind, pdf_page=body.pdf_page)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Source illisible : {exc}") from exc
        return SourceInfoResponse(pages=pages, aspect=aspect)

    # ----------------------------------------------------------------------- #
    # Préparation de job : build_job -> stockage en mémoire -> PreparedJob     #
    # ----------------------------------------------------------------------- #
    @router.post("/job/prepare", response_model=PreparedJob)
    async def job_prepare(spec: JobSpec, request: Request) -> PreparedJob:
        """Construit le gcode du job, le stocke en mémoire et renvoie le récap.

        Le gcode (liste de lignes) est mémorisé dans ``app.state.gcode_store``
        sous une clé ``gcode_id`` générée par ``uuid4``. La couche WebSocket
        récupère ces lignes par cet identifiant au moment du ``run``.
        """
        if spec.image_b64 is not None:
            _check_b64_size(spec.image_b64)
            if spec.op in (OpKind.engrave, OpKind.engrave_cut):
                _checked_raster_size(
                    spec.placement.width_mm,
                    spec.placement.height_mm,
                    spec.params.line_interval_mm,
                )
        for ly in spec.layers:
            _check_b64_size(ly.data_b64)
            if ly.op in (LayerOp.engrave, LayerOp.engrave_cut):
                _checked_raster_size(
                    ly.placement.width_mm,
                    ly.placement.height_mm,
                    spec.params.line_interval_mm,
                )

        try:
            gcode_lines, prepared = build_job(spec)
        except (ValueError, ArithmeticError, MemoryError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        gcode_id = uuid4().hex
        # build_job renvoie un PreparedJob ; on impose notre gcode_id et on
        # garantit la cohérence line_count avec les lignes réellement stockées.
        prepared = prepared.model_copy(
            update={"gcode_id": gcode_id, "line_count": len(gcode_lines)}
        )

        request.app.state.gcode_store[gcode_id] = gcode_lines
        # Infos gardées pour l'historique (durée estimée, ce qui est gravé).
        meta = getattr(request.app.state, "job_meta", None)
        if meta is not None:
            elems = [f"{ly.name or ly.kind.value} ({ly.op.value})" for ly in spec.layers]
            if spec.text.text.strip():
                elems.append(f"texte « {spec.text.text.strip()[:30]} »")
            meta[gcode_id] = {
                "est_time_s": round(prepared.est_time_s, 1),
                "line_count": prepared.line_count,
                "summary": ", ".join(elems)[:200] or "job",
                "mirror": spec.mirror,
            }
        return prepared

    @router.get("/history")
    async def job_history(request: Request, limit: int = 50) -> list[dict]:
        """Derniers jobs exécutés (le plus récent en premier)."""
        history = getattr(request.app.state, "history", None)
        return history.recent(max(1, min(limit, 500))) if history is not None else []

    @router.post("/job/testgrid", response_model=TestGridPrepared)
    async def job_testgrid(spec: TestGridSpec, request: Request) -> TestGridPrepared:
        """Construit une grille de test matière (calibration P/V), la stocke et renvoie le récap.

        Le gcode est mémorisé dans ``app.state.gcode_store`` (même mécanisme que
        ``/job/prepare``) : il s'exécute via le ``run`` WebSocket avec son ``gcode_id``.
        La réponse inclut la légende (``powers`` par colonne, ``speeds`` par ligne).
        """
        try:
            gcode_lines, meta = build_test_grid(spec)
        except (ValueError, ArithmeticError, MemoryError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        gcode_id = uuid4().hex
        request.app.state.gcode_store[gcode_id] = gcode_lines
        return TestGridPrepared(
            gcode_id=gcode_id,
            line_count=len(gcode_lines),
            est_time_s=meta["est_time_s"],
            bbox_mm=meta["bbox"],
            warnings=meta["warnings"],
            powers=meta["powers"],
            speeds=meta["speeds"],
        )

    @router.post("/job/bidirtest", response_model=TestBidirPrepared)
    async def job_bidirtest(spec: TestBidirSpec, request: Request) -> TestBidirPrepared:
        """Construit un test de décalage bidirectionnel (peigne de barres), le stocke.

        La réponse inclut la légende ``offsets`` (mm, gauche -> droite) : la barre
        aux bords les plus nets donne le ``bidir_offset_mm`` à reporter en gravure.
        """
        try:
            gcode_lines, meta = build_bidir_test(spec)
        except (ValueError, ArithmeticError, MemoryError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        gcode_id = uuid4().hex
        request.app.state.gcode_store[gcode_id] = gcode_lines
        return TestBidirPrepared(
            gcode_id=gcode_id,
            line_count=len(gcode_lines),
            est_time_s=meta["est_time_s"],
            bbox_mm=meta["bbox"],
            warnings=meta["warnings"],
            offsets=meta["offsets"],
        )

    @router.post("/job/minpowertest", response_model=TestMinPowerPrepared)
    async def job_minpowertest(spec: TestMinPowerSpec, request: Request) -> TestMinPowerPrepared:
        """Construit un test de seuil min-power (peigne de barres), le stocke.

        La réponse inclut la légende ``powers`` : la première barre visible donne
        le seuil d'amorçage du matériau.
        """
        try:
            gcode_lines, meta = build_minpower_test(spec)
        except (ValueError, ArithmeticError, MemoryError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        gcode_id = uuid4().hex
        request.app.state.gcode_store[gcode_id] = gcode_lines
        return TestMinPowerPrepared(
            gcode_id=gcode_id,
            line_count=len(gcode_lines),
            est_time_s=meta["est_time_s"],
            bbox_mm=meta["bbox"],
            warnings=meta["warnings"],
            powers=meta["powers"],
        )

    @router.post("/job/focustest", response_model=TestFocusPrepared)
    async def job_focustest(spec: TestFocusSpec, request: Request) -> TestFocusPrepared:
        """Construit une rampe de focus (trait fin + règle), la stocke.

        À graver sur une matière inclinée : la portion la plus fine du trait donne
        la hauteur de focus optimale, lue sur la graduation.
        """
        try:
            gcode_lines, meta = build_focus_ramp(spec)
        except (ValueError, ArithmeticError, MemoryError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        gcode_id = uuid4().hex
        request.app.state.gcode_store[gcode_id] = gcode_lines
        return TestFocusPrepared(
            gcode_id=gcode_id,
            line_count=len(gcode_lines),
            est_time_s=meta["est_time_s"],
            bbox_mm=meta["bbox"],
            warnings=meta["warnings"],
        )

    @router.get("/job/{job_id}/gcode")
    async def job_gcode(job_id: str, request: Request) -> Response:
        """Télécharge le programme gcode d'un job préparé en ``.nc``."""
        lines = request.app.state.gcode_store.get(job_id)
        if lines is None:
            raise HTTPException(status_code=404, detail="Job introuvable ou expiré")
        body = "\n".join(lines) + "\n"
        return Response(
            content=body,
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{job_id}.nc"'},
        )

    # ----------------------------------------------------------------------- #
    # Connexion : mémorise la config, ne connecte pas la machine               #
    # ----------------------------------------------------------------------- #
    @router.get("/connection")
    async def get_connection(request: Request) -> dict:
        """Renvoie la config mémorisée et l'état courant de la machine."""
        cfg: ConnectionConfig = request.app.state.connection_config
        controller = request.app.state.controller
        return {"config": cfg.model_dump(), "status": controller.status.model_dump()}

    @router.post("/connection", response_model=ConnectionConfig)
    async def set_connection(config: ConnectionConfig, request: Request) -> ConnectionConfig:
        """Mémorise la configuration de connexion (sans connecter la machine)."""
        request.app.state.connection_config = config
        save_connection(getattr(request.app.state, "data_dir", None), config)
        return config

    # ----------------------------------------------------------------------- #
    # Détection réseau (graveuse + caméra)                                     #
    # ----------------------------------------------------------------------- #
    @router.get("/discover")
    async def discover_devices(request: Request, kind: str = "all") -> dict:
        """Balaye le réseau local : graveuses grbl (port 23) et caméras IP Webcam (8080).

        Si une machine est déjà connectée, on ne la sonde pas (une seule liaison
        telnet à la fois sur grblHAL) : on la renvoie directement.
        """
        controller = request.app.state.controller
        cfg: ConnectionConfig = request.app.state.connection_config
        skip: set[str] = set()
        if controller.status.state != MachineState.disconnected:
            skip.add(cfg.host)
        if kind not in ("all", "laser", "camera"):
            raise HTTPException(status_code=400, detail="kind = all, laser ou camera")
        found = await discovery.discover(
            skip_laser_hosts=skip, lasers_wanted=kind != "camera", cameras_wanted=kind != "laser"
        )
        if kind != "camera" and controller.status.state != MachineState.disconnected:
            found["lasers"].insert(0, {"host": cfg.host, "port": cfg.port, "connected": True})
        return found

    # ----------------------------------------------------------------------- #
    # Caméra de placement                                                      #
    # ----------------------------------------------------------------------- #
    def _cam_cfg(request: Request) -> camera.CameraConfig:
        cfg = getattr(request.app.state, "camera_config", None)
        if cfg is None:
            cfg = camera.load_camera(getattr(request.app.state, "data_dir", None))
            request.app.state.camera_config = cfg
        return cfg

    @router.get("/camera/config", response_model=camera.CameraConfig)
    async def get_camera(request: Request) -> camera.CameraConfig:
        return _cam_cfg(request)

    @router.put("/camera/config", response_model=camera.CameraConfig)
    async def put_camera(cfg: camera.CameraConfig, request: Request) -> camera.CameraConfig:
        if cfg.url:
            try:
                camera.check_url(cfg.url)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        if cfg.image_points is not None and len(cfg.image_points) != 4:
            raise HTTPException(status_code=400, detail="Il faut exactement 4 points de calibration")
        request.app.state.camera_config = cfg
        camera.save_camera(getattr(request.app.state, "data_dir", None), cfg)
        return cfg

    @router.get("/camera/crosses")
    async def camera_crosses() -> dict:
        """Positions (mm) des 4 croix de calibration, dans l'ordre des clics."""
        return {
            "points": camera.cross_positions(BED_SIZE_MM),
            "arms_mm": list(camera.CROSS_ARMS_MM),
            "bed_mm": BED_SIZE_MM,
        }

    async def _park_for_calibration(request: Request) -> str:
        """Gare la tête en haut au centre : elle ne cache aucune des 4 croix ni le coin 0/0."""
        ok = await request.app.state.controller.park(BED_SIZE_MM / 2, BED_SIZE_MM)
        return "done" if ok else "skipped"

    @router.get("/camera/raw")
    async def camera_raw(request: Request, park: bool = False) -> Response:
        """Photo brute (pour la calibration) ; ``park=true`` gare d'abord la tête."""
        if park:
            await _park_for_calibration(request)
        try:
            data = await camera.capture(_cam_cfg(request))
        except ValueError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        request.app.state.camera_last_raw = data  # pour la calibration par la grille (clics)
        return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.post("/camera/gridcalib")
    async def camera_gridcalib(spec: GridCalibSpec, request: Request) -> dict:
        """Calibration par la grille imprimée : 3 clics (0/0, X=50, Y=50) sur la dernière photo brute."""
        data = getattr(request.app.state, "camera_last_raw", None)
        if data is None:
            raise HTTPException(status_code=409, detail="Prends d'abord la photo brute")
        try:
            h, count, err, size = camera.grid_calibrate(data, [tuple(c) for c in spec.clicks])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        cfg = _cam_cfg(request).model_copy(
            update={"grid_h": h.tolist(), "offset_mm": (0.0, 0.0), "image_size": size}
        )
        cfg = cfg.model_copy(update={"image_points": camera.points_from_grid(cfg, BED_SIZE_MM)})
        request.app.state.camera_config = cfg
        camera.save_camera(getattr(request.app.state, "data_dir", None), cfg)
        return {"config": cfg.model_dump(), "intersections": count, "error_px": round(err, 2)}

    @router.put("/camera/offset", response_model=camera.CameraConfig)
    async def camera_offset(spec: OffsetSpec, request: Request) -> camera.CameraConfig:
        """Corrige le décalage machine/tapis (calibration par la grille uniquement)."""
        cfg = _cam_cfg(request)
        if cfg.grid_h is None:
            raise HTTPException(status_code=409, detail="Calibre d'abord par la grille")
        cfg = cfg.model_copy(update={"offset_mm": (spec.dx, spec.dy)})
        cfg = cfg.model_copy(update={"image_points": camera.points_from_grid(cfg, BED_SIZE_MM)})
        request.app.state.camera_config = cfg
        camera.save_camera(getattr(request.app.state, "data_dir", None), cfg)
        return cfg

    @router.post("/job/camframe")
    async def job_camframe(request: Request) -> dict:
        """G-code de référence pour le test de cadrage : rectangle X 20->80, Y 20->40 mm."""
        lines = ["G90", "G0 X20 Y20", "G0 X80 Y20", "G0 X80 Y40", "G0 X20 Y40", "G0 X20 Y20"]
        gcode_id = uuid4().hex
        request.app.state.gcode_store[gcode_id] = lines
        return {"gcode_id": gcode_id, "bbox_mm": [20, 20, 80, 40]}

    @router.get("/camera/bed")
    async def camera_bed(request: Request, park: bool = False) -> Response:
        """Photo redressée : vue de dessus du plateau, BED_SIZE_MM x BED_SIZE_MM.

        ``park=true`` : si la machine est connectée, référencée et au repos, la
        tête est d'abord garée au coin haut-droit pour dégager la matière.
        L'en-tête ``X-Park`` dit ce qui s'est passé (done / skipped).
        """
        cfg = _cam_cfg(request)
        if not cfg.image_points:
            raise HTTPException(status_code=409, detail="Caméra non calibrée")
        parked = "off"
        if park:
            ok = await request.app.state.controller.park(BED_SIZE_MM, BED_SIZE_MM)
            parked = "done" if ok else "skipped"
        try:
            data = await camera.capture(cfg)
            out = camera.rectify(data, cfg, BED_SIZE_MM)
        except ValueError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return Response(
            content=out,
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store", "X-Park": parked},
        )

    @router.post("/camera/autocalib", response_model=camera.CameraConfig)
    async def camera_autocalib(request: Request, park: bool = False) -> camera.CameraConfig:
        """Prend la photo brute, trouve les 4 croix gravées et enregistre la calibration."""
        if park:
            await _park_for_calibration(request)
        cfg = _cam_cfg(request)
        try:
            data = await camera.capture(cfg)
            pts, size = camera.detect_crosses(data)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        new = cfg.model_copy(
            update={"image_points": pts, "image_size": size, "grid_h": None, "offset_mm": (0.0, 0.0)}
        )
        request.app.state.camera_config = new
        camera.save_camera(getattr(request.app.state, "data_dir", None), new)
        return new

    @router.post("/job/camcross", response_model=TestFocusPrepared)
    async def job_camcross(spec: CalibCrossSpec, request: Request) -> TestFocusPrepared:
        """Prépare les 4 croix de calibration caméra (à graver sur un carton)."""
        lines = camera.build_calib_crosses(BED_SIZE_MM, power=spec.power, speed=spec.speed, s_max=spec.s_max)
        gcode_id = uuid4().hex
        request.app.state.gcode_store[gcode_id] = lines
        arm = max(camera.CROSS_ARMS_MM)
        lo, hi = BED_SIZE_MM * 0.1 - arm, BED_SIZE_MM * 0.9 + arm
        return TestFocusPrepared(
            gcode_id=gcode_id,
            line_count=len(lines),
            est_time_s=estimate_time(lines),
            bbox_mm=(lo, lo, hi, hi),
            warnings=[],
        )

    return router


__all__ = ["GcodeStore", "create_router"]
