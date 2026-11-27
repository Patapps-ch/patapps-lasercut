"""Tests du service de presets matériaux (§7 / §12 du contrat).

Couvre : chargement du dataset livré ``materials.json``, validité du schéma
(:class:`MaterialPreset`), et CRUD custom (create/get/delete) isolé dans
``tmp_path`` pour ne jamais toucher au volume réel.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.models import MaterialOp, MaterialPreset, OpKind
from app.presets.service import PresetService

# Chemin du dataset builtin livré avec le paquet (jamais réécrit par les tests).
_BUILTIN_PATH = Path(__file__).resolve().parents[1] / "app" / "presets" / "materials.json"


@pytest.fixture
def service(tmp_path: Path) -> PresetService:
    """Service avec le builtin réel et un fichier custom isolé dans tmp_path."""
    custom = tmp_path / "custom_presets.json"
    return PresetService(builtin_path=_BUILTIN_PATH, custom_path=custom)


# --------------------------------------------------------------------------- #
# Chargement & schéma                                                          #
# --------------------------------------------------------------------------- #
def test_builtin_existe() -> None:
    """Le dataset livré est présent (prérequis des autres tests)."""
    assert _BUILTIN_PATH.exists()


def test_charge_materials_non_vide(service: PresetService) -> None:
    """materials.json se charge et fournit plusieurs presets."""
    presets = service.list()
    assert len(presets) > 0
    assert all(isinstance(p, MaterialPreset) for p in presets)


def test_schema_valide(service: PresetService) -> None:
    """Chaque preset builtin respecte le schéma MaterialPreset."""
    for p in service.list():
        assert p.id and isinstance(p.id, str)
        assert p.name and isinstance(p.name, str)
        assert p.category in (
            "Bois", "Cuir", "Acrylique", "Métal", "Pierre", "Lumière (LED)",
            "Papier", "Textile", "Autre",
        )
        assert p.builtin is True
        assert len(p.ops) >= 1
        for op in p.ops:
            assert isinstance(op, MaterialOp)
            assert op.kind in (OpKind.engrave, OpKind.cut)
            assert 0 <= op.power <= 100
            assert op.speed > 0
            assert op.passes >= 1
            assert op.line_interval_mm > 0


def test_ids_uniques(service: PresetService) -> None:
    """Les identifiants des presets builtin sont uniques."""
    ids = [p.id for p in service.list()]
    assert len(ids) == len(set(ids))


def test_get_par_id(service: PresetService) -> None:
    """get() retrouve un preset existant et renvoie None sinon."""
    premier = service.list()[0]
    assert service.get(premier.id) is not None
    assert service.get(premier.id).id == premier.id
    assert service.get("identifiant-inexistant-xyz") is None


# --------------------------------------------------------------------------- #
# CRUD custom (isolé dans tmp_path)                                            #
# --------------------------------------------------------------------------- #
def _preset_custom(pid: str = "mon-acrylique") -> MaterialPreset:
    """Construit un preset custom de test."""
    return MaterialPreset(
        id=pid,
        name="Acrylique perso 5 mm",
        category="Acrylique",
        thickness_mm=5.0,
        ops=[
            MaterialOp(kind=OpKind.engrave, power=35, speed=4000),
            MaterialOp(kind=OpKind.cut, power=100, speed=150, passes=2),
        ],
        safety="Ventiler : fumées d'acrylique.",
    )


def test_create_custom(service: PresetService) -> None:
    """create() ajoute un preset custom forcé à builtin=False et persiste."""
    n_avant = len(service.list())
    cree = service.create(_preset_custom())

    assert cree.builtin is False
    # Le fichier custom a bien été écrit.
    assert service.custom_path.exists()
    # Le preset est désormais listé et récupérable.
    assert len(service.list()) == n_avant + 1
    recharge = service.get("mon-acrylique")
    assert recharge is not None
    assert recharge.builtin is False
    assert recharge.name == "Acrylique perso 5 mm"


def test_create_force_builtin_false(service: PresetService) -> None:
    """Même si builtin=True est fourni, le custom est enregistré builtin=False."""
    p = _preset_custom("force-false")
    p_builtin_true = p.model_copy(update={"builtin": True})
    cree = service.create(p_builtin_true)
    assert cree.builtin is False
    assert service.get("force-false").builtin is False


def test_create_remplace_meme_id(service: PresetService) -> None:
    """Créer deux fois le même id remplace (pas de doublon)."""
    service.create(_preset_custom("dup"))
    service.create(_preset_custom("dup").model_copy(update={"name": "Nouveau nom"}))
    customs = [p for p in service.list() if p.id == "dup"]
    assert len(customs) == 1
    assert customs[0].name == "Nouveau nom"


def test_delete_custom(service: PresetService) -> None:
    """delete() supprime un preset custom et renvoie True."""
    service.create(_preset_custom("a-supprimer"))
    assert service.get("a-supprimer") is not None
    assert service.delete("a-supprimer") is True
    assert service.get("a-supprimer") is None


def test_delete_inexistant_renvoie_false(service: PresetService) -> None:
    """Supprimer un id absent renvoie False."""
    assert service.delete("jamais-cree") is False


def test_delete_builtin_refuse(service: PresetService) -> None:
    """Un preset builtin ne peut pas être supprimé (delete renvoie False)."""
    builtin_id = service.list()[0].id
    assert service.delete(builtin_id) is False
    # Le builtin est toujours présent.
    assert service.get(builtin_id) is not None
