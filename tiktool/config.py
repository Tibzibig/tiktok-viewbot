"""Configuration personnalisable.

Ordre de priorité : valeurs par défaut < fichier config.json < variables
d'environnement (pour les secrets). Le fichier config.json n'est pas
versionné (voir .gitignore) ; config.example.json sert de modèle.
"""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

from .errors import InvalidInput

DEFAULTS: dict[str, Any] = {
    "host": "127.0.0.1",
    "port": 8000,
    "data_dir": "data",
    "request_timeout": 10,
    "max_retries": 2,
    "history_limit": 200,
    "theme": "auto",
    "log_level": "INFO",
    "tiktok": {
        "client_key": "",
        "client_secret": "",
        "redirect_uri": "http://127.0.0.1:8000/auth/callback",
    },
}

# Les secrets peuvent venir de l'environnement plutôt que du fichier.
ENV_OVERRIDES = {
    ("tiktok", "client_key"): "TIKTOOL_CLIENT_KEY",
    ("tiktok", "client_secret"): "TIKTOOL_CLIENT_SECRET",
}

THEMES = ("auto", "light", "dark")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _int_in(values: dict, key: str, low: int, high: int, label: str) -> None:
    try:
        number = int(values[key])
    except (TypeError, ValueError):
        raise InvalidInput(f"{label} doit être un nombre entier.") from None
    if not low <= number <= high:
        raise InvalidInput(f"{label} doit être compris entre {low} et {high}.")
    values[key] = number


def validate(values: dict) -> dict:
    """Vérifie et normalise une configuration complète. Lève InvalidInput."""
    values = copy.deepcopy(values)
    _int_in(values, "port", 1, 65535, "Le port")
    _int_in(values, "request_timeout", 1, 120, "Le délai de requête")
    _int_in(values, "max_retries", 0, 5, "Le nombre de nouvelles tentatives")
    _int_in(values, "history_limit", 10, 5000, "La taille de l'historique")
    if values["theme"] not in THEMES:
        raise InvalidInput("Thème inconnu.")
    values["log_level"] = str(values["log_level"]).upper()
    if values["log_level"] not in LOG_LEVELS:
        raise InvalidInput("Niveau de journal inconnu.")
    if not str(values["host"]).strip():
        raise InvalidInput("L'adresse d'écoute ne peut pas être vide.")
    redirect = str(values["tiktok"].get("redirect_uri", "")).strip()
    if redirect and not redirect.startswith(("http://", "https://")):
        raise InvalidInput("L'URL de redirection doit commencer par http:// ou https://.")
    values["tiktok"]["redirect_uri"] = redirect
    for key in ("client_key", "client_secret"):
        values["tiktok"][key] = str(values["tiktok"].get(key, "")).strip()
    return values


class Config:
    """Configuration chargée depuis un fichier JSON, modifiable à chaud."""

    def __init__(self, path: str | os.PathLike = "config.json"):
        self.path = Path(path).resolve()
        self._lock = threading.Lock()
        self._file_data: dict = {}
        self.reload()

    def reload(self) -> None:
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise InvalidInput(
                    f"Le fichier de configuration {self.path.name} est mal formé "
                    f"(ligne {exc.lineno}).") from None
            if not isinstance(data, dict):
                raise InvalidInput(f"{self.path.name} doit contenir un objet JSON.")
        else:
            data = {}
        validate(_deep_merge(DEFAULTS, data))
        self._file_data = data

    @property
    def values(self) -> dict:
        merged = _deep_merge(DEFAULTS, self._file_data)
        for (section, key), env_name in ENV_OVERRIDES.items():
            if os.environ.get(env_name):
                merged[section][key] = os.environ[env_name]
        return validate(merged)

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def secret_from_env(self, key: str) -> bool:
        return bool(os.environ.get(ENV_OVERRIDES[("tiktok", key)]))

    @property
    def data_dir(self) -> Path:
        path = Path(self.values["data_dir"])
        if not path.is_absolute():
            path = self.path.parent / path
        path.mkdir(parents=True, exist_ok=True)
        return path

    def update(self, changes: dict) -> None:
        """Applique des changements, les valide, puis les écrit dans le fichier."""
        with self._lock:
            new_file_data = _deep_merge(self._file_data, changes)
            validate(_deep_merge(DEFAULTS, new_file_data))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(new_file_data, indent=2, ensure_ascii=False),
                           encoding="utf-8")
            os.chmod(tmp, 0o600)  # le fichier peut contenir le client_secret
            tmp.replace(self.path)
            self._file_data = new_file_data
