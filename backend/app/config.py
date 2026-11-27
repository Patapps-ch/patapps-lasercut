"""Configuration applicative (pydantic-settings)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from . import __version__


class Settings(BaseSettings):
    """Paramètres runtime du backend.

    Les valeurs peuvent être surchargées par variables d'environnement
    (``PIXI_HOST``, ``PIXI_PORT``...) ou un fichier ``.env``.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # IP/port du laser par défaut (réglables dans l'interface, puis mémorisés sur
    # disque). 192.168.4.1 = adresse habituelle du point d'accès WiFi d'un ESP32.
    pixi_host: str = "192.168.4.1"
    pixi_port: int = 23

    # Dossier de données persistantes (presets custom, jobs).
    # En production : volume monté sur /data. En dev : fallback local.
    data_dir: Path = Path("/data")

    # Version applicative (synchronisée sur app.__version__).
    version: str = __version__

    @field_validator("data_dir")
    @classmethod
    def _ensure_data_dir(cls, value: Path) -> Path:
        """Garantit un dossier de données utilisable.

        Si ``/data`` (ou la valeur fournie) n'est pas accessible en écriture -
        typiquement en développement local : on bascule sur un dossier local
        ``./pixiforge_data`` à côté du backend.
        """
        try:
            value.mkdir(parents=True, exist_ok=True)
            # Vérifie l'accès en écriture par un fichier sentinelle.
            probe = value / ".write_test"
            probe.touch()
            probe.unlink()
            return value
        except OSError:
            fallback = Path(__file__).resolve().parent.parent / "pixiforge_data"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback


@lru_cache
def get_settings() -> Settings:
    """Retourne l'instance unique des paramètres (mise en cache)."""
    return Settings()
