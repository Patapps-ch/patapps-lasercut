# -*- mode: python ; coding: utf-8 -*-
# Recette PyInstaller de Patapps LaserCut (application Windows autonome, hors ligne).
# Construire : pyinstaller desktop/lasercut.spec --noconfirm   (depuis la racine du dépôt,
# après `npm run build` dans frontend/ : l'interface compilée est embarquée).
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # racine du dépôt
DIST_FRONT = ROOT / "frontend" / "dist"
if not (DIST_FRONT / "index.html").is_file():
    raise SystemExit("Interface non compilée : lancer d'abord `npm run build` dans frontend/")

datas = [
    (str(DIST_FRONT), "app/dist"),  # interface servie par le backend (app/dist)
    (str(ROOT / "backend" / "app" / "presets" / "materials.json"), "app/presets"),
]
binaries = []
hiddenimports = (
    collect_submodules("app")
    + collect_submodules("uvicorn")
    + collect_submodules("websockets")
)
for pkg in ("pypdfium2", "pypdfium2_raw", "ezdxf", "svgelements", "webview"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(ROOT / "backend")],
    datas=datas,
    binaries=binaries,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "pytest", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PatappsLaserCut",
    icon=str(ROOT / "desktop" / "icon.ico"),
    console=False,  # application fenêtrée : pas de console noire
    version=str(ROOT / "desktop" / "version_info.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="PatappsLaserCut")
