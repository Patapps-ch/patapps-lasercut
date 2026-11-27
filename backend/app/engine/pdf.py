"""Rendu de PDF -> image (gravure) et métadonnées, via pypdfium2.

pypdfium2 embarque le binaire PDFium (wheels multi-plateformes, aucune lib
système requise). On rend une page en RGB pour la faire ensuite passer dans le
pipeline image -> trame habituel. La DÉCOUPE d'un PDF se fait en rasterisant la
page puis en extrayant la silhouette (voir ``sources.source_to_contours``).

Sortie déterministe (mêmes octets + même page -> même image).
"""

from __future__ import annotations

import pypdfium2 as pdfium
from PIL import Image


def pdf_page_count(data: bytes) -> int:
    """Nombre de pages du PDF (>= 0)."""
    doc = pdfium.PdfDocument(data)
    try:
        return len(doc)
    finally:
        doc.close()


def pdf_page_size(data: bytes, *, page: int = 0) -> tuple[float, float]:
    """Taille (largeur, hauteur) en points de la page (1 pt = 1/72 pouce)."""
    doc = pdfium.PdfDocument(data)
    try:
        if len(doc) == 0:
            return (1.0, 1.0)
        idx = max(0, min(int(page), len(doc) - 1))
        w, h = doc[idx].get_size()
        return (float(w), float(h))
    finally:
        doc.close()


def pdf_to_image(data: bytes, *, page: int = 0, px_w: int = 1000, px_h: int = 1000) -> Image.Image:
    """Rend une page de PDF en image RGB visant AU MOINS (px_w, px_h) de résolution.

    Le facteur d'échelle est choisi pour couvrir la cible sur chaque axe (évite le
    flou) ; le pipeline aval redimensionne ensuite à la taille exacte du placement.
    Fond blanc (= ne pas brûler). Renvoie une image indépendante du document (le
    document est fermé avant le retour).
    """
    doc = pdfium.PdfDocument(data)
    try:
        if len(doc) == 0:
            raise ValueError("PDF sans page.")
        idx = max(0, min(int(page), len(doc) - 1))
        pg = doc[idx]
        w_pt = max(1.0, float(pg.get_size()[0]))
        h_pt = max(1.0, float(pg.get_size()[1]))
        scale = max(float(px_w) / w_pt, float(px_h) / h_pt)
        scale = max(0.2, min(scale, 12.0))  # borne le coût de rendu
        bitmap = pg.render(scale=scale)
        # .convert("RGB") détache le buffer partagé avant la fermeture du document.
        return bitmap.to_pil().convert("RGB")
    finally:
        doc.close()
