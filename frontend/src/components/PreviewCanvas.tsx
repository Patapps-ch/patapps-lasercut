// PreviewCanvas : aperçu de la zone de travail 100×100 mm (ARCHITECTURE.md §10).
//
// Affiche :
//   - la zone utile 100×100 mm avec une grille tous les 10 mm,
//   - l'image traitée (PNG base64 issu de /api/image/process) placée à l'échelle
//     réelle d'après le `Placement` (en mm),
//   - le rectangle de cadrage (emprise du placement),
//   - la bbox réelle du job préparé (si fournie),
//   - un marqueur de la position machine courante (déduite de status.mpos).
//
// Le placement est DÉPLAÇABLE (glisser le centre) et REDIMENSIONNABLE (poignée
// coin bas-droit), au pointeur souris ET tactile (Pointer Events). Aucun appel
// réseau ici : le composant remonte les changements via `onPlacementChange`.

import { useCallback, useEffect, useRef, useState } from "react";
import type { HoleSpec, Layer, MachineStatus, Placement, RefImage, RefShape, TextSpec } from "../types";
import { BED_SIZE_MM, bedScale, clamp, pxToMm } from "../lib/units";

// --- Constantes d'affichage -------------------------------------------------

/** Pas de la grille, en millimètres. */
const GRID_STEP_MM = 10;
/** Marge intérieure (px) autour de la zone, pour laisser respirer le tracé. */
const PADDING_PX = 12;
/** Taille (px) de la poignée de redimensionnement. */
const HANDLE_PX = 14;
/** Dimensions minimales du placement, en millimètres. */
const MIN_SIZE_MM = 2;

// Nature de l'interaction de pointeur en cours.
type DragMode =
  | "move"
  | "resize"
  | "hole"
  | "refmove"
  | "refresize"
  | "layermove"
  | "layerresize"
  | null;

export interface PreviewCanvasProps {
  /** Placement de l'image principale, ou null (UI unifiée : tout passe par les éléments). */
  placement?: Placement | null;
  /** Remonte tout nouveau placement (déplacement / redimensionnement). */
  onPlacementChange?: (placement: Placement) => void;
  /** PNG traité de l'image principale (mode historique) ; null/absent en UI unifiée. */
  previewPng?: string | null;
  /** Dimensions en pixels de l'image traitée (informatif), null si aucune. */
  previewPx?: { w: number; h: number } | null;
  /** Traitement de l'aperçu en cours (affiche un indicateur). */
  loading?: boolean;
  /** État machine courant (pour le marqueur de position). */
  status: MachineStatus;
  /** Bbox réelle du job préparé (x0,y0,x1,y1 en mm) ou null. */
  bbox: [number, number, number, number] | null;
  /** Contours de découpe (polygones en mm) à tracer en rouge, ou null. */
  contours?: [number, number][][] | null;
  /** Texte gravé à prévisualiser (gris), ou null. */
  text?: TextSpec | null;
  /** Trou d'accroche courant (pour le déplacer à la souris), ou null. */
  hole?: HoleSpec | null;
  /** Remonte le nouveau centre du trou (mm) lors d'un glisser. */
  onHoleMove?: (x_mm: number, y_mm: number) => void;
  /** Côté du canvas en pixels (carré). Défaut 480. */
  sizePx?: number;
  /** Image de référence (calque d'alignement), ou null. JAMAIS gravée. */
  refImage?: RefImage | null;
  /** Remonte le nouveau coin bas-gauche (mm) de la référence lors d'un glisser. */
  onRefMove?: (x_mm: number, y_mm: number) => void;
  /** Remonte la nouvelle taille (mm) de la référence (poignée de redimensionnement). */
  onRefResize?: (width_mm: number, height_mm: number) => void;
  /** Formes de référence (rectangle / rond) à tracer en repère. Jamais gravées. */
  refShapes?: RefShape[];
  /** Pas de la règle en mm (graduations). Défaut 20. */
  rulerStepMm?: number;
  /** Remonte un changement d'échelle de la règle (sélecteur sous l'aperçu). */
  onRulerStepChange?: (step_mm: number) => void;
  /** Calques supplémentaires (images/SVG/PDF) à dessiner et rendre interactifs. */
  layers?: Layer[];
  /** Id du calque sélectionné (surbrillance + poignée de redimensionnement). */
  selectedLayerId?: string | null;
  /** Sélectionne un calque (clic dans son emprise). */
  onLayerSelect?: (id: string) => void;
  /** Déplace un calque (glisser). */
  onLayerMove?: (id: string, x_mm: number, y_mm: number) => void;
  /** Redimensionne un calque (poignée bas-droit). */
  onLayerResize?: (id: string, width_mm: number, height_mm: number) => void;
}

// Normalise une chaîne base64 en URL d'image utilisable par <img>/canvas.
function toDataUrl(b64: string): string {
  return b64.startsWith("data:") ? b64 : `data:image/png;base64,${b64}`;
}

export function PreviewCanvas({
  placement = null,
  onPlacementChange,
  previewPng = null,
  previewPx = null,
  loading = false,
  status,
  bbox,
  contours = null,
  text = null,
  hole = null,
  onHoleMove,
  sizePx = 480,
  refImage = null,
  onRefMove,
  onRefResize,
  refShapes = [],
  rulerStepMm = 20,
  onRulerStepChange,
  layers = [],
  selectedLayerId = null,
  onLayerSelect,
  onLayerMove,
  onLayerResize,
}: PreviewCanvasProps) {
  // Côté effectif du canvas (px) : adapté à la largeur disponible, borné à sizePx
  // (utile sur mobile où la colonne fait moins de 480 px). Voir l'effet plus bas.
  const [side, setSide] = useState(sizePx);

  // Côté de la zone dessinée (px), hors padding.
  const bedPx = side - PADDING_PX * 2;
  const scale = bedScale(bedPx); // px/mm

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  // Image décodée (rechargée quand le PNG change).
  const imgRef = useRef<HTMLImageElement | null>(null);
  // Compteur incrémenté à CHAQUE (re)chargement d'image. Un booléen "prêt" ne
  // suffisait pas : passer de true à true ne déclenche aucun re-render, donc le
  // canvas n'était PAS redessiné quand l'aperçu changeait (ex. changer le tramage
  // après avoir ouvert un projet). Le compteur garantit un redraw à chaque image.
  const [imgVersion, setImgVersion] = useState(0);

  // Image de RÉFÉRENCE (calque d'alignement), chargée séparément du PNG gravé.
  const refImgRef = useRef<HTMLImageElement | null>(null);
  const [refVersion, setRefVersion] = useState(0);

  // Responsive : ajuste le côté du canvas à la largeur du conteneur (mobile),
  // borné entre 220 px et sizePx. On lit ``clientWidth`` EN DIRECT (et pas le
  // contentRect de l'entrée, qui peut être transitoire au montage) + une mesure
  // immédiate, sinon le canvas peut rester coincé à une valeur initiale erronée.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const measure = () => {
      const w = el.clientWidth;
      if (w > 0) setSide(Math.max(220, Math.min(sizePx, Math.floor(w))));
    };
    measure();
    window.addEventListener("resize", measure);
    let ro: ResizeObserver | undefined;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(measure);
      ro.observe(el);
    }
    return () => {
      window.removeEventListener("resize", measure);
      ro?.disconnect();
    };
  }, [sizePx]);

  // Position du laser en mm (X, Y) dans le repère DE TRAVAIL (WPos) : c'est le
  // repère du gcode/dessin (0..100). Le marqueur doit donc suivre WPos, pas la
  // position machine absolue (MPos), sinon il est décalé du dessin par le WCO.
  const machinePosMm =
    status.state === "Disconnected"
      ? null
      : { x: status.wpos[0], y: status.wpos[1] };

  // État de glisser-déposer en cours (ref pour ne pas re-rendre à chaque move).
  const dragRef = useRef<{
    mode: DragMode;
    startX: number; // px pointeur au début
    startY: number;
    origin: Placement; // placement au début de l'interaction
    layerId?: string; // calque concerné (modes layermove / layerresize)
  } | null>(null);

  // (Re)charge l'image quand le base64 change.
  useEffect(() => {
    if (!previewPng) {
      imgRef.current = null;
      setImgVersion((v) => v + 1);
      return;
    }
    const img = new Image();
    img.onload = () => {
      imgRef.current = img;
      setImgVersion((v) => v + 1);
    };
    img.onerror = () => {
      imgRef.current = null;
      setImgVersion((v) => v + 1);
    };
    img.src = toDataUrl(previewPng);
    return () => {
      img.onload = null;
      img.onerror = null;
    };
  }, [previewPng]);

  // (Re)charge l'image de référence quand son data URL change.
  useEffect(() => {
    const url = refImage?.dataUrl;
    if (!url) {
      refImgRef.current = null;
      setRefVersion((v) => v + 1);
      return;
    }
    const img = new Image();
    img.onload = () => {
      refImgRef.current = img;
      setRefVersion((v) => v + 1);
    };
    img.onerror = () => {
      refImgRef.current = null;
      setRefVersion((v) => v + 1);
    };
    img.src = url;
    return () => {
      img.onload = null;
      img.onerror = null;
    };
  }, [refImage?.dataUrl]);

  // Images des calques (aperçu de gravure) : map id -> HTMLImageElement, rechargée
  // quand un aperçu change. Purge les entrées des calques supprimés.
  const layerImgsRef = useRef<Map<string, HTMLImageElement>>(new Map());
  const [layerImgVersion, setLayerImgVersion] = useState(0);
  const layerPngSig = layers
    .map((l) => `${l.id}:${l.op}:${l.previewPng ? `${l.previewPng.length}:${l.previewPng.slice(-32)}` : 0}`)
    .join("|");
  useEffect(() => {
    let cancelled = false;
    const map = layerImgsRef.current;
    const ids = new Set(layers.map((l) => l.id));
    for (const key of [...map.keys()]) if (!ids.has(key)) map.delete(key);
    layers.forEach((l) => {
      if (l.op !== "cut" && l.previewPng) {
        const src = toDataUrl(l.previewPng);
        const existing = map.get(l.id);
        if (existing && existing.src === src) return;
        const img = new Image();
        img.onload = () => {
          if (cancelled) return;
          map.set(l.id, img);
          setLayerImgVersion((v) => v + 1);
        };
        img.onerror = () => {
          if (cancelled) return;
          map.delete(l.id);
          setLayerImgVersion((v) => v + 1);
        };
        img.src = src;
      } else {
        map.delete(l.id); // calque en découpe ou sans aperçu : pas d'image
      }
    });
    setLayerImgVersion((v) => v + 1);
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layerPngSig]);

  // --- Conversions repère mm (origine bas-gauche) <-> repère canvas (origine haut-gauche) ---

  // X mm -> X px canvas.
  const xToPx = useCallback((xMm: number) => PADDING_PX + xMm * scale, [scale]);
  // Y mm (vers le haut) -> Y px canvas (vers le bas) : on inverse l'axe Y.
  const yToPx = useCallback(
    (yMm: number) => PADDING_PX + (BED_SIZE_MM - yMm) * scale,
    [scale],
  );

  // --- Rendu sur le canvas ---------------------------------------------------

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    // Gestion de la densité de pixels (écrans HiDPI / tablettes).
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== side * dpr || canvas.height !== side * dpr) {
      canvas.width = side * dpr;
      canvas.height = side * dpr;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, side, side);

    // Fond de la zone utile.
    const x0 = xToPx(0);
    const y0 = yToPx(BED_SIZE_MM); // haut
    ctx.fillStyle = "#0b0f17";
    ctx.fillRect(x0, y0, bedPx, bedPx);

    // Grille tous les 10 mm.
    ctx.lineWidth = 1;
    for (let mm = 0; mm <= BED_SIZE_MM; mm += GRID_STEP_MM) {
      const major = mm % 50 === 0; // axes principaux plus marqués
      ctx.strokeStyle = major ? "#33405a" : "#1c2638";
      // Verticales
      ctx.beginPath();
      ctx.moveTo(xToPx(mm), yToPx(0));
      ctx.lineTo(xToPx(mm), yToPx(BED_SIZE_MM));
      ctx.stroke();
      // Horizontales
      ctx.beginPath();
      ctx.moveTo(xToPx(0), yToPx(mm));
      ctx.lineTo(xToPx(BED_SIZE_MM), yToPx(mm));
      ctx.stroke();
    }

    // Bordure de la zone.
    ctx.strokeStyle = "#4b5d7a";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(x0, y0, bedPx, bedPx);

    // Règle : graduations en mm à l'ÉCHELLE choisie (rulerStepMm) sur les axes X/Y,
    // avec un petit trait à chaque graduation.
    const rStep = Math.max(1, Math.round(rulerStepMm));
    const rulerFont = Math.max(8, Math.round(side * 0.021));
    ctx.font = `${rulerFont}px sans-serif`;
    // Graduations MINEURES tous les 1 mm (traits fins), si la résolution le permet
    // (sinon elles se chevauchent et forment une bouillie sur petit écran).
    if (scale >= 2.5) {
      ctx.strokeStyle = "#3c4d68";
      ctx.lineWidth = 1;
      ctx.beginPath();
      for (let mm = 1; mm < BED_SIZE_MM; mm += 1) {
        ctx.moveTo(xToPx(mm), yToPx(0));
        ctx.lineTo(xToPx(mm), yToPx(0) - 2);
        ctx.moveTo(xToPx(0), yToPx(mm));
        ctx.lineTo(xToPx(0) + 2, yToPx(mm));
      }
      ctx.stroke();
    }
    for (let mm = 0; mm <= BED_SIZE_MM + 1e-6; mm += rStep) {
      const m = Math.min(BED_SIZE_MM, Math.round(mm));
      // Petits traits de graduation (axe X en bas, axe Y à gauche).
      ctx.strokeStyle = "#6b7c99";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(xToPx(m), yToPx(0));
      ctx.lineTo(xToPx(m), yToPx(0) - 4);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(xToPx(0), yToPx(m));
      ctx.lineTo(xToPx(0) + 4, yToPx(m));
      ctx.stroke();
      // Étiquettes chiffrées.
      ctx.fillStyle = "#8294b0";
      ctx.textBaseline = "bottom";
      ctx.textAlign = m === 0 ? "left" : m === BED_SIZE_MM ? "right" : "center";
      ctx.fillText(`${m}`, xToPx(m), yToPx(0) - 5);
      if (m > 0) {
        ctx.textBaseline = m === BED_SIZE_MM ? "top" : "middle";
        ctx.textAlign = "left";
        ctx.fillText(`${m}`, xToPx(0) + 6, yToPx(m));
      }
    }
    // Unité dans le coin haut-droit.
    ctx.fillStyle = "#5b6b85";
    ctx.textAlign = "right";
    ctx.textBaseline = "top";
    ctx.fillText("mm", xToPx(BED_SIZE_MM) - 2, yToPx(BED_SIZE_MM) + 2);
    // Réinitialise l'alignement du texte pour les rendus suivants (texte gravé, etc.).
    ctx.textAlign = "left";
    ctx.textBaseline = "alphabetic";

    // Image de RÉFÉRENCE (calque, dessiné SOUS le dessin) + poignée bleue de déplacement.
    const rImg = refImgRef.current;
    if (refImage && rImg) {
      const rpx = xToPx(refImage.x_mm);
      const rpyTop = yToPx(refImage.y_mm + refImage.height_mm);
      const rwPx = refImage.width_mm * scale;
      const rhPx = refImage.height_mm * scale;
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, refImage.opacity));
      ctx.drawImage(rImg, rpx, rpyTop, rwPx, rhPx);
      ctx.restore();
      ctx.strokeStyle = "#38bdf8";
      ctx.setLineDash([4, 3]);
      ctx.lineWidth = 1;
      ctx.strokeRect(rpx, rpyTop, rwPx, rhPx);
      ctx.setLineDash([]);
      // Poignée de déplacement (coin haut-gauche à l'écran).
      ctx.fillStyle = "#38bdf8";
      ctx.fillRect(rpx, rpyTop, HANDLE_PX, HANDLE_PX);
      // Poignée de redimensionnement (coin bas-droit, comme le dessin).
      ctx.fillRect(rpx + rwPx - HANDLE_PX, rpyTop + rhPx - HANDLE_PX, HANDLE_PX, HANDLE_PX);
    }

    // Emprise du placement PRINCIPAL (mode historique) : absent en UI unifiée.
    if (placement) {
      const px = xToPx(placement.x_mm);
      const pyTop = yToPx(placement.y_mm + placement.height_mm);
      const wPx = placement.width_mm * scale;
      const hPx = placement.height_mm * scale;

      // Image traitée placée à l'échelle réelle.
      const img = imgRef.current;
      if (img) {
        // La rotation n'est PAS appliquée par le backend (gravure/découpe) : on
        // dessine l'image telle qu'elle sera gravée, pour rester fidèle au G-code.
        ctx.save();
        ctx.imageSmoothingEnabled = false;
        ctx.globalAlpha = 0.95;
        ctx.drawImage(img, px, pyTop, wPx, hPx);
        ctx.restore();
      } else {
        // Pas d'image : zone hachurée légère pour visualiser le placement.
        ctx.fillStyle = "rgba(96,116,150,0.12)";
        ctx.fillRect(px, pyTop, wPx, hPx);
      }

      // Rectangle de cadrage (framing) + poignée de redimensionnement.
      ctx.strokeStyle = "#f59e0b";
      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 1.5;
      ctx.strokeRect(px, pyTop, wPx, hPx);
      ctx.setLineDash([]);
      ctx.fillStyle = "#f59e0b";
      ctx.fillRect(px + wPx - HANDLE_PX, pyTop + hPx - HANDLE_PX, HANDLE_PX, HANDLE_PX);
    }

    // Bbox réelle du job préparé (verte) si fournie.
    if (bbox) {
      const [bx0, by0, bx1, by1] = bbox;
      const bxPx = xToPx(Math.min(bx0, bx1));
      const byTop = yToPx(Math.max(by0, by1));
      const bwPx = Math.abs(bx1 - bx0) * scale;
      const bhPx = Math.abs(by1 - by0) * scale;
      ctx.strokeStyle = "#22c55e";
      ctx.setLineDash([3, 3]);
      ctx.lineWidth = 1;
      ctx.strokeRect(bxPx, byTop, bwPx, bhPx);
      ctx.setLineDash([]);
    }

    // Contours de découpe (rouge plein) : tracé réel de la découpe du dessin.
    if (contours && contours.length > 0) {
      ctx.strokeStyle = "#ef4444";
      ctx.lineWidth = 1.5;
      for (const poly of contours) {
        if (poly.length < 2) continue;
        ctx.beginPath();
        ctx.moveTo(xToPx(poly[0][0]), yToPx(poly[0][1]));
        for (let i = 1; i < poly.length; i++) {
          ctx.lineTo(xToPx(poly[i][0]), yToPx(poly[i][1]));
        }
        ctx.stroke();
      }
    }

    // Texte gravé (aperçu gris clair). Le backend cale le BAS du bloc sur y_mm :
    // on dessine donc en textBaseline "bottom", interligne aligné sur Pillow (~1.16).
    if (text && text.text.trim()) {
      const fontPx = Math.max(6, (text.height_mm * scale) / 0.7);
      ctx.font = `${text.bold ? "bold " : ""}${fontPx}px sans-serif`;
      ctx.fillStyle = "rgba(226,232,240,0.9)";
      ctx.textBaseline = "bottom";
      const lines = text.text.split("\n");
      const lh = fontPx * 1.16;
      const tx = xToPx(text.x_mm);
      for (let i = 0; i < lines.length; i++) {
        const fromBottom = lines.length - 1 - i;
        ctx.fillText(lines[i], tx, yToPx(text.y_mm) - fromBottom * lh);
      }
    }

    // Marqueur déplaçable du trou d'accroche (petit point rouge au centre).
    if (hole && hole.kind !== "none") {
      const hxp = xToPx(hole.x_mm);
      const hyp = yToPx(hole.y_mm);
      ctx.strokeStyle = "#ef4444";
      ctx.fillStyle = "rgba(239,68,68,0.55)";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(hxp, hyp, 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }

    // Formes de RÉFÉRENCE (rectangle / rond) : repères violets en pointillés.
    if (refShapes && refShapes.length) {
      ctx.strokeStyle = "#a78bfa";
      ctx.setLineDash([5, 3]);
      ctx.lineWidth = 1.5;
      for (const s of refShapes) {
        const spx = xToPx(s.x_mm);
        const spyTop = yToPx(s.y_mm + s.height_mm);
        const sw = s.width_mm * scale;
        const sh = s.height_mm * scale;
        if (s.kind === "circle") {
          ctx.beginPath();
          ctx.ellipse(spx + sw / 2, spyTop + sh / 2, sw / 2, sh / 2, 0, 0, Math.PI * 2);
          ctx.stroke();
        } else {
          ctx.strokeRect(spx, spyTop, sw, sh);
        }
      }
      ctx.setLineDash([]);
    }

    // Calques supplémentaires : image gravée (aperçu) ou contours de découpe
    // (orange), + emprise indigo (surbrillance + poignée si sélectionné).
    if (layers && layers.length) {
      for (const l of layers) {
        const lpx = xToPx(l.placement.x_mm);
        const lpyTop = yToPx(l.placement.y_mm + l.placement.height_mm);
        const lw = l.placement.width_mm * scale;
        const lh = l.placement.height_mm * scale;
        const selL = l.id === selectedLayerId;
        // engrave_cut = image gravée ET contours de découpe superposés.
        const drawEngrave = l.op !== "cut";
        const drawCut = l.op !== "engrave";
        if (drawEngrave) {
          const limg = layerImgsRef.current.get(l.id);
          if (limg) {
            ctx.save();
            ctx.imageSmoothingEnabled = false;
            ctx.globalAlpha = 0.95;
            ctx.drawImage(limg, lpx, lpyTop, lw, lh);
            ctx.restore();
          } else if (!drawCut) {
            ctx.fillStyle = "rgba(129,140,248,0.12)";
            ctx.fillRect(lpx, lpyTop, lw, lh);
          }
        }
        if (drawCut) {
          if (l.polygons && l.polygons.length) {
            ctx.strokeStyle = "#f97316"; // orange = découpe d'un élément
            ctx.lineWidth = 1.5;
            for (const poly of l.polygons) {
              if (poly.length < 2) continue;
              ctx.beginPath();
              ctx.moveTo(xToPx(poly[0][0]), yToPx(poly[0][1]));
              for (let i = 1; i < poly.length; i++) {
                ctx.lineTo(xToPx(poly[i][0]), yToPx(poly[i][1]));
              }
              ctx.stroke();
            }
          } else if (!drawEngrave) {
            ctx.strokeStyle = "rgba(249,115,22,0.5)";
            ctx.lineWidth = 1;
            ctx.strokeRect(lpx, lpyTop, lw, lh);
          }
        }
        // Emprise du calque (indigo) : trait plein + poignée si sélectionné.
        ctx.strokeStyle = selL ? "#818cf8" : "rgba(129,140,248,0.55)";
        ctx.setLineDash(selL ? [] : [4, 3]);
        ctx.lineWidth = selL ? 2 : 1;
        ctx.strokeRect(lpx, lpyTop, lw, lh);
        ctx.setLineDash([]);
        if (selL) {
          ctx.fillStyle = "#818cf8";
          ctx.fillRect(lpx + lw - HANDLE_PX, lpyTop + lh - HANDLE_PX, HANDLE_PX, HANDLE_PX);
        }
      }
    }

    // Marqueur de position machine (croix + point) si connue.
    if (machinePosMm) {
      const mx = xToPx(clamp(machinePosMm.x, 0, BED_SIZE_MM));
      const my = yToPx(clamp(machinePosMm.y, 0, BED_SIZE_MM));
      ctx.strokeStyle = "#22d3ee";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(mx - 8, my);
      ctx.lineTo(mx + 8, my);
      ctx.moveTo(mx, my - 8);
      ctx.lineTo(mx, my + 8);
      ctx.stroke();
      ctx.fillStyle = "#22d3ee";
      ctx.beginPath();
      ctx.arc(mx, my, 2.5, 0, Math.PI * 2);
      ctx.fill();
    }
  }, [
    bbox,
    contours,
    text,
    hole,
    bedPx,
    imgVersion,
    refImage,
    refVersion,
    refShapes,
    rulerStepMm,
    machinePosMm,
    placement,
    scale,
    side,
    xToPx,
    yToPx,
    layers,
    selectedLayerId,
    layerImgVersion,
  ]);

  // Redessine à chaque changement d'état pertinent.
  useEffect(() => {
    draw();
  }, [draw]);

  // --- Interaction pointeur (déplacer / redimensionner) ----------------------

  // Coordonnées du pointeur en px relatifs au canvas.
  const pointerPx = useCallback((e: React.PointerEvent) => {
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }, []);

  // Teste si un point px tombe sur la poignée de redimensionnement.
  const onHandle = useCallback(
    (ptx: number, pty: number): boolean => {
      if (!placement) return false;
      const px = xToPx(placement.x_mm);
      const pyTop = yToPx(placement.y_mm + placement.height_mm);
      const wPx = placement.width_mm * scale;
      const hPx = placement.height_mm * scale;
      const hx = px + wPx - HANDLE_PX;
      const hy = pyTop + hPx - HANDLE_PX;
      // Zone de capture un peu élargie (confort tactile).
      const pad = 4;
      return (
        ptx >= hx - pad &&
        ptx <= hx + HANDLE_PX + pad &&
        pty >= hy - pad &&
        pty <= hy + HANDLE_PX + pad
      );
    },
    [placement, scale, xToPx, yToPx],
  );

  // Teste si un point px tombe dans l'emprise du placement.
  const insidePlacement = useCallback(
    (ptx: number, pty: number): boolean => {
      if (!placement) return false;
      const px = xToPx(placement.x_mm);
      const pyTop = yToPx(placement.y_mm + placement.height_mm);
      const wPx = placement.width_mm * scale;
      const hPx = placement.height_mm * scale;
      return ptx >= px && ptx <= px + wPx && pty >= pyTop && pty <= pyTop + hPx;
    },
    [placement, scale, xToPx, yToPx],
  );

  // Teste si un point px tombe sur la poignée (coin haut-gauche) de la référence.
  const onRefHandle = useCallback(
    (ptx: number, pty: number): boolean => {
      if (!refImage) return false;
      const rpx = xToPx(refImage.x_mm);
      const rpyTop = yToPx(refImage.y_mm + refImage.height_mm);
      const pad = 4;
      return (
        ptx >= rpx - pad &&
        ptx <= rpx + HANDLE_PX + pad &&
        pty >= rpyTop - pad &&
        pty <= rpyTop + HANDLE_PX + pad
      );
    },
    [refImage, xToPx, yToPx],
  );

  // Teste si un point px tombe sur la poignée de redimensionnement (coin bas-droit) de la référence.
  const onRefResizeHandle = useCallback(
    (ptx: number, pty: number): boolean => {
      if (!refImage) return false;
      const rpx = xToPx(refImage.x_mm);
      const rpyTop = yToPx(refImage.y_mm + refImage.height_mm);
      const rwPx = refImage.width_mm * scale;
      const rhPx = refImage.height_mm * scale;
      const hx = rpx + rwPx - HANDLE_PX;
      const hy = rpyTop + rhPx - HANDLE_PX;
      const pad = 4;
      return (
        ptx >= hx - pad &&
        ptx <= hx + HANDLE_PX + pad &&
        pty >= hy - pad &&
        pty <= hy + HANDLE_PX + pad
      );
    },
    [refImage, scale, xToPx, yToPx],
  );

  // Calque sous le pointeur (le plus au-dessus = dernier de la liste), ou null.
  const layerAt = useCallback(
    (ptx: number, pty: number): Layer | null => {
      for (let i = layers.length - 1; i >= 0; i--) {
        const l = layers[i];
        const px = xToPx(l.placement.x_mm);
        const pyTop = yToPx(l.placement.y_mm + l.placement.height_mm);
        const w = l.placement.width_mm * scale;
        const h = l.placement.height_mm * scale;
        if (ptx >= px && ptx <= px + w && pty >= pyTop && pty <= pyTop + h) return l;
      }
      return null;
    },
    [layers, scale, xToPx, yToPx],
  );

  // Poignée de redimensionnement (coin bas-droit) du calque SÉLECTIONNÉ.
  const onLayerResizeHandle = useCallback(
    (ptx: number, pty: number): boolean => {
      const l = layers.find((x) => x.id === selectedLayerId);
      if (!l) return false;
      const px = xToPx(l.placement.x_mm);
      const pyTop = yToPx(l.placement.y_mm + l.placement.height_mm);
      const w = l.placement.width_mm * scale;
      const h = l.placement.height_mm * scale;
      const hx = px + w - HANDLE_PX;
      const hy = pyTop + h - HANDLE_PX;
      const pad = 4;
      return (
        ptx >= hx - pad && ptx <= hx + HANDLE_PX + pad && pty >= hy - pad && pty <= hy + HANDLE_PX + pad
      );
    },
    [layers, selectedLayerId, scale, xToPx, yToPx],
  );

  const handlePointerDown = useCallback(
    (e: React.PointerEvent) => {
      const { x, y } = pointerPx(e);
      let mode: DragMode = null;
      let hitLayerId: string | undefined;
      // Priorité maximale : poignées de la référence (calque d'alignement).
      if (onRefResizeHandle(x, y) && onRefResize) mode = "refresize";
      if (!mode && onRefHandle(x, y) && onRefMove) mode = "refmove";
      // Poignée de redimensionnement du calque sélectionné.
      if (!mode && onLayerResize && onLayerResizeHandle(x, y)) {
        mode = "layerresize";
        hitLayerId = selectedLayerId ?? undefined;
      }
      // Clic dans un calque -> le sélectionner (et le déplacer au glisser).
      if (!mode) {
        const hit = layerAt(x, y);
        if (hit) {
          onLayerSelect?.(hit.id);
          hitLayerId = hit.id;
          if (onLayerMove) mode = "layermove";
        }
      }
      // Puis : saisir le trou d'accroche s'il est sous le pointeur.
      if (!mode && hole && hole.kind !== "none" && onHoleMove) {
        const hxp = xToPx(hole.x_mm);
        const hyp = yToPx(hole.y_mm);
        const rPx =
          (hole.kind === "round"
            ? hole.diameter_mm / 2
            : Math.max(hole.slot_length_mm, hole.slot_width_mm) / 2) * scale;
        if (Math.hypot(x - hxp, y - hyp) <= Math.max(12, rPx)) mode = "hole";
      }
      if (!mode && placement && onPlacementChange) {
        if (onHandle(x, y)) mode = "resize";
        else if (insidePlacement(x, y)) mode = "move";
      }
      if (!mode) return;
      e.preventDefault();
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
      // Placement de secours (jamais utilisé pour les modes hole/layer/ref).
      const fallback: Placement = placement ?? {
        x_mm: 0,
        y_mm: 0,
        width_mm: 0,
        height_mm: 0,
        rotation_deg: 0,
      };
      let origin: Placement;
      if ((mode === "layermove" || mode === "layerresize") && hitLayerId) {
        const l = layers.find((x2) => x2.id === hitLayerId);
        origin = l ? { ...l.placement } : fallback;
      } else if ((mode === "refmove" || mode === "refresize") && refImage) {
        origin = {
          x_mm: refImage.x_mm,
          y_mm: refImage.y_mm,
          width_mm: refImage.width_mm,
          height_mm: refImage.height_mm,
          rotation_deg: 0,
        };
      } else {
        origin = fallback;
      }
      dragRef.current = { mode, startX: x, startY: y, origin, layerId: hitLayerId };
    },
    [
      hole,
      insidePlacement,
      layerAt,
      layers,
      onHandle,
      onHoleMove,
      onLayerMove,
      onLayerResize,
      onLayerResizeHandle,
      onLayerSelect,
      onRefHandle,
      onRefMove,
      onRefResize,
      onRefResizeHandle,
      placement,
      pointerPx,
      refImage,
      scale,
      selectedLayerId,
      xToPx,
      yToPx,
    ],
  );

  const handlePointerMove = useCallback(
    (e: React.PointerEvent) => {
      const drag = dragRef.current;
      if (!drag || !drag.mode) return;
      e.preventDefault();
      const { x, y } = pointerPx(e);

      // Déplacement du trou d'accroche : positionnement absolu (mm) du centre.
      if (drag.mode === "hole") {
        const xMm = clamp((x - PADDING_PX) / scale, 0, BED_SIZE_MM);
        const yMm = clamp(BED_SIZE_MM - (y - PADDING_PX) / scale, 0, BED_SIZE_MM);
        onHoleMove?.(xMm, yMm);
        return;
      }

      // Déplacement d'un calque (par delta, comme le placement principal).
      if (drag.mode === "layermove" && drag.layerId) {
        const o = drag.origin;
        const nx = clamp(o.x_mm + pxToMm(x - drag.startX, scale), 0, BED_SIZE_MM - o.width_mm);
        const ny = clamp(o.y_mm - pxToMm(y - drag.startY, scale), 0, BED_SIZE_MM - o.height_mm);
        onLayerMove?.(drag.layerId, round2(nx), round2(ny));
        return;
      }

      // Redimensionnement d'un calque : coin bas-droit visuel, bord supérieur fixe.
      if (drag.mode === "layerresize" && drag.layerId) {
        const o = drag.origin;
        const newW = clamp(o.width_mm + pxToMm(x - drag.startX, scale), MIN_SIZE_MM, BED_SIZE_MM - o.x_mm);
        const newH = clamp(o.height_mm + pxToMm(y - drag.startY, scale), MIN_SIZE_MM, o.y_mm + o.height_mm);
        onLayerResize?.(drag.layerId, round2(newW), round2(newH));
        return;
      }

      // Déplacement de la référence (par delta, comme le placement).
      if (drag.mode === "refmove") {
        const rddxMm = pxToMm(x - drag.startX, scale);
        const rddyMm = pxToMm(y - drag.startY, scale);
        const o = drag.origin;
        const nx = clamp(o.x_mm + rddxMm, 0, BED_SIZE_MM - o.width_mm);
        const ny = clamp(o.y_mm - rddyMm, 0, BED_SIZE_MM - o.height_mm);
        onRefMove?.(round2(nx), round2(ny));
        return;
      }

      // Redimensionnement de la référence : ancre = coin bas-gauche, aspect conservé.
      if (drag.mode === "refresize") {
        const o = drag.origin;
        const dMm = pxToMm(x - drag.startX, scale);
        const ratio = o.width_mm > 0 ? o.height_mm / o.width_mm : 1;
        let nw = clamp(o.width_mm + dMm, MIN_SIZE_MM, BED_SIZE_MM - o.x_mm);
        let nh = nw * ratio;
        if (nh > BED_SIZE_MM - o.y_mm) {
          nh = BED_SIZE_MM - o.y_mm;
          nw = ratio > 0 ? nh / ratio : nw;
        }
        onRefResize?.(round2(Math.max(MIN_SIZE_MM, nw)), round2(Math.max(MIN_SIZE_MM, nh)));
        return;
      }

      const ddxMm = pxToMm(x - drag.startX, scale);
      // L'axe Y est inversé : un déplacement vers le bas (px+) = Y mm en baisse.
      const ddyMm = pxToMm(y - drag.startY, scale);
      const o = drag.origin;

      if (drag.mode === "move") {
        const nx = clamp(o.x_mm + ddxMm, 0, BED_SIZE_MM - o.width_mm);
        const ny = clamp(o.y_mm - ddyMm, 0, BED_SIZE_MM - o.height_mm);
        onPlacementChange?.({ ...o, x_mm: round2(nx), y_mm: round2(ny) });
      } else {
        // Redimensionnement par le coin bas-droit visuel : largeur suit +X,
        // hauteur suit +px vers le bas (donc Y bas-gauche descend).
        const newW = clamp(
          o.width_mm + ddxMm,
          MIN_SIZE_MM,
          BED_SIZE_MM - o.x_mm,
        );
        const newH = clamp(
          o.height_mm + ddyMm,
          MIN_SIZE_MM,
          o.y_mm + o.height_mm, // garde le haut fixe : y_bas ne descend pas < 0
        );
        // Garde le bord supérieur fixe : y_mm = (haut) - newH.
        const top = o.y_mm + o.height_mm;
        const ny = clamp(top - newH, 0, BED_SIZE_MM);
        onPlacementChange?.({
          ...o,
          width_mm: round2(newW),
          height_mm: round2(newH),
          y_mm: round2(ny),
        });
      }
    },
    [onHoleMove, onLayerMove, onLayerResize, onPlacementChange, onRefMove, onRefResize, pointerPx, scale],
  );

  const endDrag = useCallback((e: React.PointerEvent) => {
    if (dragRef.current) {
      try {
        (e.currentTarget as HTMLElement).releasePointerCapture(e.pointerId);
      } catch {
        // Capture déjà relâchée : sans conséquence.
      }
    }
    dragRef.current = null;
  }, []);

  return (
    <div
      ref={containerRef}
      className="flex flex-col items-center gap-2 select-none"
    >
      <div className="relative">
        <canvas
          ref={canvasRef}
          style={{ width: side, height: side, touchAction: "none" }}
          className="rounded-lg border border-slate-700 bg-slate-900 cursor-move"
          onPointerDown={handlePointerDown}
          onPointerMove={handlePointerMove}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
        />
        {loading && (
          <div className="pointer-events-none absolute right-2 top-2 rounded bg-slate-900/80 px-2 py-1 text-xs text-amber-300">
            Traitement…
          </div>
        )}
      </div>
      <div className="text-xs text-slate-400">
        Zone {BED_SIZE_MM}×{BED_SIZE_MM} mm
        {placement && (
          <>
            {" "}
            : position : {placement.x_mm.toFixed(1)}, {placement.y_mm.toFixed(1)} mm ·{" "}
            {placement.width_mm.toFixed(1)}×{placement.height_mm.toFixed(1)} mm
          </>
        )}
        {!placement && layers && layers.length > 0 && (
          <span className="ml-1 text-slate-500">
            : {layers.length} élément{layers.length > 1 ? "s" : ""} ·{" "}
            {layers.filter((l) => l.op !== "engrave").length} découpé(s)
          </span>
        )}
        {previewPx && (
          <span className="ml-2 text-slate-500">
            ({previewPx.w}×{previewPx.h} px)
          </span>
        )}
      </div>
      {onRulerStepChange && (
        <label className="flex items-center gap-1.5 text-xs text-slate-400">
          Règle (échelle)
          <select
            value={rulerStepMm}
            onChange={(e) => onRulerStepChange(Number(e.target.value))}
            className="rounded border border-slate-600 bg-slate-900 px-1.5 py-0.5 text-slate-100"
          >
            {[5, 10, 20, 25, 50].map((s) => (
              <option key={s} value={s}>
                {s} mm
              </option>
            ))}
          </select>
        </label>
      )}
    </div>
  );
}

export default PreviewCanvas;

// Arrondi à 2 décimales (millimètres) pour des placements propres.
function round2(v: number): number {
  return Math.round(v * 100) / 100;
}
