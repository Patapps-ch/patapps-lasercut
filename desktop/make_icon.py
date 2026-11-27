"""Génère l'icône de l'application (desktop/icon.ico) : faisceau laser sur une plaque.

Dessinée par programme (pas de fichier image externe) : python desktop/make_icon.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# Fond : carré arrondi sombre.
d.rounded_rectangle((16, 16, S - 16, S - 16), radius=110, fill=(17, 24, 39, 255))
# Plaque gravée (vue en perspective simple).
d.polygon([(96, 360), (416, 360), (456, 440), (56, 440)], fill=(148, 104, 64, 255))
d.line([(150, 400), (362, 400)], fill=(60, 36, 20, 255), width=10)
# Tête laser.
d.rounded_rectangle((196, 70, 316, 170), radius=18, fill=(203, 213, 225, 255))
d.rectangle((236, 170, 276, 205), fill=(148, 163, 184, 255))

# Faisceau bleu lumineux (lueur + cœur).
glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
g = ImageDraw.Draw(glow)
g.polygon([(244, 205), (268, 205), (262, 380), (250, 380)], fill=(59, 130, 246, 255))
g.ellipse((214, 360, 298, 410), fill=(96, 165, 250, 255))
glow = glow.filter(ImageFilter.GaussianBlur(14))
img = Image.alpha_composite(img, glow)
d = ImageDraw.Draw(img)
d.polygon([(250, 205), (262, 205), (258, 384), (254, 384)], fill=(219, 234, 254, 255))
d.ellipse((240, 372, 272, 396), fill=(255, 255, 255, 255))

out = Path(__file__).with_name("icon.ico")
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.save(out.with_suffix(".png"))
print(out)
