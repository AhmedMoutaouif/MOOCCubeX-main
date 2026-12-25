"""Phase 1 - Coherence scientifique : statistiques reelles par etape de pretraitement.

Calcule, pour chaque fichier du pipeline de donnees, des statistiques VERIFIEES
(non inventees) : nombre de lignes, utilisateurs, cours, couples user-item
UNIQUES, doublons, densite et sparsite.

Sortie : reports/final/phase1_dataset_coherence.json + .md

Lecture seule sur les donnees existantes ; n'ecrit que dans reports/final/.
"""

import json
from pathlib import Path

import pandas as pd
import torch

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data" / "processed"
OUT_DIR = BASE / "reports" / "final"
OUT_DIR.mkdir(parents=True, exist_ok=True)

# Fichiers du pipeline, dans l'ordre logique de construction.
STAGES = [
    ("raw_combined", DATA / "user-course-enrollments.csv", "Fusion brute user/course (avant validation)"),
    ("validated", DATA / "enrollments_valid.csv", "Apres validation notebook 02"),
    ("invalid", DATA / "enrollments_invalid.csv", "Rejetees par la validation notebook 02"),
    ("kcore_filtered", DATA / "enrollments_filtered.csv", "Apres k-core (>=5 user, >=10 cours) notebook 03"),
    ("split_train", DATA / "train.csv", "Split temporel - entrainement notebook 04"),
    ("split_validation", DATA / "validation.csv", "Split temporel - validation notebook 04"),
    ("split_test", DATA / "test.csv", "Split temporel - test notebook 04"),
    ("interactions", DATA / "user-course-interactions.csv", "Interactions agregees"),
]


def stats_for_file(path: Path):
    if not path.exists():
        return {"exists": False}

    df = pd.read_csv(
        path,
        usecols=["user_id", "course_id"],
        dtype={"user_id": "category", "course_id": "category"},
    )

    n_rows = int(len(df))
    n_users = int(df["user_id"].nunique())
    n_courses = int(df["course_id"].nunique())
    n_unique_pairs = int(df.drop_duplicates().shape[0])
    n_duplicates = n_rows - n_unique_pairs

    cells = n_users * n_courses
    density = (n_unique_pairs / cells) if cells else 0.0
    sparsity = 1.0 - density if cells else 0.0

    del df

    return {
        "exists": True,
        "n_interactions": n_rows,
        "n_users": n_users,
        "n_courses": n_courses,
        "n_unique_user_item_pairs": n_unique_pairs,
        "n_duplicate_rows": n_duplicates,
        "n_cells": cells,
        "density_unique_pairs": round(density, 12),
        "sparsity_unique_pairs": round(sparsity, 12),
        "avg_interactions_per_user": round(n_rows / n_users, 4) if n_users else 0,
        "avg_interactions_per_course": round(n_rows / n_courses, 4) if n_courses else 0,
    }


def checkpoint_mappings():
    """Tailles des mappings reellement utilises a l'entrainement (checkpoints)."""
    result = {}
    for name, fname in [
        ("mf", "matrix_factorization.pth"),
        ("ncf", "ncf_model.pth"),
        ("two_tower", "two_tower_model.pth"),
        ("two_tower_hybrid", "two_tower_hybrid.pth"),
    ]:
        path = BASE / "models" / fname
        if not path.exists():
            result[name] = {"exists": False}
            continue
        ckpt = torch.load(path, map_location="cpu", weights_only=False)
        result[name] = {
            "exists": True,
            "n_users_mapped": len(ckpt.get("user_to_idx", {})),
            "n_courses_mapped": len(ckpt.get("course_to_idx", {})),
        }
        del ckpt
    return result


def main():
    report = {
        "note": (
            "Statistiques calculees directement depuis les fichiers (lecture seule). "
            "La sparsite est basee sur les couples (user, item) UNIQUES."
        ),
        "stages": {},
    }

    for key, path, desc in STAGES:
        s = stats_for_file(path)
        s["description"] = desc
        s["file"] = str(path.relative_to(BASE))
        report["stages"][key] = s
        print(key, "->", {k: s.get(k) for k in ("n_interactions", "n_users", "n_courses", "n_unique_user_item_pairs")})

    report["checkpoints"] = checkpoint_mappings()

    (OUT_DIR / "phase1_dataset_coherence.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("Wrote", OUT_DIR / "phase1_dataset_coherence.json")


if __name__ == "__main__":
    main()
