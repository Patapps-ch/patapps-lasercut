"""Tests de sûreté du stockage fichier (écritures atomiques, tolérance aux corruptions)."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from app import storage
from app.library import ProjectStore
from app.models import MaterialOp, MaterialPreset, OpKind, ProjectSave
from app.presets.service import PresetService

_BUILTIN_PATH = Path(__file__).resolve().parents[1] / "app" / "presets" / "materials.json"


def _preset_custom(pid: str) -> MaterialPreset:
    """Construit un preset custom minimal pour les tests."""
    return MaterialPreset(
        id=pid,
        name=f"Preset {pid}",
        category="Bois",
        ops=[MaterialOp(kind=OpKind.engrave, power=40, speed=3000)],
    )


def test_atomic_write_cree_remplace_et_nettoie(tmp_path: Path) -> None:
    """atomic_write_text crée, remplace et ne laisse aucun fichier temporaire."""
    cible = tmp_path / "sous_dossier" / "donnees.json"

    storage.atomic_write_text(cible, '{"v": 1}')
    assert cible.read_text(encoding="utf-8") == '{"v": 1}'
    assert list(cible.parent.iterdir()) == [cible]

    storage.atomic_write_text(cible, '{"v": 2}')
    assert cible.read_text(encoding="utf-8") == '{"v": 2}'
    assert list(cible.parent.iterdir()) == [cible]


def test_atomic_write_nettoie_temp_en_cas_derreur(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """En cas d'échec lors du remplacement, le fichier temporaire est supprimé."""
    cible = tmp_path / "donnees.json"
    cible.write_text("initial", encoding="utf-8")

    def _echoue(_src: object, _dst: object) -> None:
        raise OSError("échec simulé")

    monkeypatch.setattr(storage.os, "replace", _echoue)

    with pytest.raises(OSError, match="échec simulé"):
        storage.atomic_write_text(cible, "nouveau")

    assert cible.read_text(encoding="utf-8") == "initial"
    assert list(tmp_path.iterdir()) == [cible]


def test_custom_presets_corrompu_renomme_en_bak_et_liste_builtin(tmp_path: Path) -> None:
    """Un custom_presets.json corrompu est mis en .bak sans bloquer les presets intégrés."""
    custom_path = tmp_path / "custom_presets.json"
    custom_path.write_text("{pas du json", encoding="utf-8")

    service = PresetService(builtin_path=_BUILTIN_PATH, custom_path=custom_path)
    presets = service.list()

    assert len(presets) > 0
    assert all(p.builtin is True for p in presets)
    assert not custom_path.exists()

    backups = list(tmp_path.glob("custom_presets.json.corrompu-*.bak"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{pas du json"


def test_builtin_presets_corrompu_leve_toujours(tmp_path: Path) -> None:
    """Une erreur sur le fichier builtin ne doit pas être masquée."""
    builtin_corrompu = tmp_path / "materials.json"
    builtin_corrompu.write_text("{pas du json", encoding="utf-8")
    custom_path = tmp_path / "custom_presets.json"

    service = PresetService(builtin_path=builtin_corrompu, custom_path=custom_path)
    with pytest.raises(json.JSONDecodeError):
        service.list()


def test_create_presets_concurrents_sans_perte(tmp_path: Path) -> None:
    """Des créations concurrentes protégées par verrou ne perdent aucune entrée."""
    custom_path = tmp_path / "custom_presets.json"
    service = PresetService(builtin_path=_BUILTIN_PATH, custom_path=custom_path)

    n = 8
    erreurs: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            service.create(_preset_custom(f"concurrent-{idx}"))
        except Exception as exc:  # pragma: no cover
            erreurs.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert erreurs == []
    custom_ids = {p.id for p in service.list() if not p.builtin}
    assert custom_ids == {f"concurrent-{i}" for i in range(n)}


def test_library_ignore_projet_corrompu(tmp_path: Path) -> None:
    """Un fichier projet corrompu n'empêche pas de lister les autres projets."""
    projects_dir = tmp_path / "projects"
    store = ProjectStore(projects_dir)

    sauve = store.create(ProjectSave(name="Mon design", image_b64=""))
    (projects_dir / "corrompu.json").write_text("{pas du json", encoding="utf-8")

    summaries = store.list()
    assert len(summaries) == 1
    assert summaries[0].id == sauve.id
    assert summaries[0].name == "Mon design"
