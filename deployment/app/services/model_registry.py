"""Registre de modeles versionnes (sauvegarde + rollback).

Organisation sur disque :

    models/
      matrix_factorization.pth          <- artefact de PRODUCTION (actif)
      versions/
        registry.json                   <- manifeste (versions + version active)
        v1/matrix_factorization.pth
        v2/matrix_factorization.pth
        ...

Le registre ne fait aucune supposition sur la performance des modeles : il
stocke un identifiant de version, une date, des metriques (facultatives) et un
chemin. La bascule se fait en copiant l'artefact d'une version vers le chemin
de production.
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]
MODELS_DIR = BASE_DIR / "models"
VERSIONS_DIR = MODELS_DIR / "versions"
REGISTRY_PATH = VERSIONS_DIR / "registry.json"

# Nom de l'artefact gere par le registre (modele MF servant la production)
ARTIFACT_NAME = "matrix_factorization.pth"
PRODUCTION_PATH = MODELS_DIR / ARTIFACT_NAME


def _load_manifest():
    if REGISTRY_PATH.exists():
        return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    return {"active": None, "versions": []}


def _save_manifest(manifest):
    VERSIONS_DIR.mkdir(parents=True, exist_ok=True)
    REGISTRY_PATH.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _find(manifest, version):
    return next(
        (v for v in manifest["versions"] if v["version"] == version), None
    )


def list_versions():
    """Retourne le manifeste complet (versions + version active)."""
    return _load_manifest()


def get_active_version():
    return _load_manifest().get("active")


def register_version(checkpoint_path, metrics=None, notes=""):
    """Enregistre un nouveau checkpoint comme version suivante.

    La version n'est PAS activee automatiquement : la mise en production est un
    choix explicite via `activate`.
    """

    checkpoint_path = Path(checkpoint_path)

    if not checkpoint_path.exists():
        raise FileNotFoundError(f"Checkpoint introuvable : {checkpoint_path}")

    manifest = _load_manifest()

    version = f"v{len(manifest['versions']) + 1}"
    dest_dir = VERSIONS_DIR / version
    dest_dir.mkdir(parents=True, exist_ok=True)

    dest = dest_dir / ARTIFACT_NAME
    shutil.copy2(checkpoint_path, dest)

    entry = {
        "version": version,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
        "metrics": metrics or {},
        "notes": notes,
    }

    manifest["versions"].append(entry)
    _save_manifest(manifest)

    return entry


def activate(version):
    """Copie l'artefact de `version` vers le chemin de production."""

    manifest = _load_manifest()
    entry = _find(manifest, version)

    if entry is None:
        raise ValueError(f"Version inconnue : {version}")

    source = BASE_DIR / entry["path"]

    if not source.exists():
        raise FileNotFoundError(f"Artefact de version absent : {source}")

    shutil.copy2(source, PRODUCTION_PATH)

    manifest["active"] = version
    _save_manifest(manifest)

    return entry


def rollback():
    """Reactive la version precedant la version active."""

    manifest = _load_manifest()
    versions = manifest["versions"]

    if not versions:
        raise ValueError("Aucune version enregistree : rollback impossible")

    active = manifest.get("active")

    if active is None:
        return activate(versions[-1]["version"])

    index = next(
        (i for i, v in enumerate(versions) if v["version"] == active), None
    )

    if index is None or index == 0:
        raise ValueError(
            f"Aucune version anterieure a {active} : rollback impossible"
        )

    return activate(versions[index - 1]["version"])
