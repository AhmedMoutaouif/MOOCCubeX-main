"""Reentrainement versionne du modele Matrix Factorization.

Effectue un reentrainement INCREMENTAL (fine-tuning) du modele MF de production
a partir d'un echantillon des interactions historiques (train.csv) et des
nouvelles interactions nettoyees (table `interactions_clean`, issues du
pipeline ETL). Le nouveau checkpoint est sauvegarde comme version dans le
registre ; l'activation en production est explicite.

INTEGRATION DES NOUVEAUX COMPTES (STU_ / participants reels)
------------------------------------------------------------
Les comptes crees apres l'entrainement initial (inscription libre STU_...) sont
ABSENTS du mapping `user_to_idx`. Sans traitement, leurs interactions sont
ecartees et le modele ne les connait que par *fold-in* a l'inference.

Ce script les INTEGRE au mapping : les nouveaux identifiants sont ajoutes en
FIN d'index (les indices existants sont donc PRESERVES, ce qui rend le
fine-tuning possible sans re-entrainer les anciens utilisateurs). Les lignes
correspondantes des embeddings utilisateur sont initialisees puis affinees.
Le mapping resultant est embarque DANS le checkpoint : chaque version est donc
auto-porteuse (modele + mapping), et un `--rollback` restaure a la fois le
modele ET le mapping de la version precedente.

Important : la prod n'est JAMAIS modifiee tant que `--activate` n'est pas passe.
Ce script ne cree aucune donnee et n'effectue aucune rotation d'identifiants.

Aucune performance n'est inventee : seules les valeurs reellement observees
(nombre d'exemples, loss d'entrainement) sont reportees.

Usage :
    python pipelines/retrain.py --bootstrap              # enregistre la prod comme v1
    python pipelines/retrain.py --dry-run                # montre les comptes a integrer (aucune ecriture)
    python pipelines/retrain.py --epochs 1               # cree une nouvelle version
    python pipelines/retrain.py --epochs 1    # candidat à examiner
    python pipelines/retrain.py --activate v2            # met v2 en production
    python pipelines/retrain.py --rollback               # revient a la version precedente
    python pipelines/retrain.py --list                   # liste les versions
"""

import argparse
import json
import os
import time
from datetime import datetime, timezone
import numpy as np
import sys
from pathlib import Path

import pandas as pd
import torch
import torch.nn as nn
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deployment"))

from app.database.db import get_connection  # noqa: E402
from app.services import model_registry as registry  # noqa: E402

MF_PATH = ROOT / "models" / "matrix_factorization.pth"
TRAIN_PATH = ROOT / "data" / "processed" / "train.csv"
TMP_CHECKPOINT = ROOT / "models" / "_retrain_tmp.pth"

DEFAULT_SAMPLE = 200_000
DEFAULT_EPOCHS = 1
BATCH_SIZE = 8192
LR = 1e-3
SEED = 42

# Ecart-type d'initialisation des embeddings des NOUVEAUX utilisateurs
# (avant fine-tuning). Petit pour ne pas perturber l'espace latent appris.
NEW_USER_INIT_STD = 0.01

POSITIVE_EVENT_TYPES = ("click", "view_time", "completion", "feedback")


class MatrixFactorization(nn.Module):
    def __init__(self, num_users, num_courses, embedding_dim=32):
        super().__init__()
        self.user_embedding = nn.Embedding(num_users, embedding_dim)
        self.course_embedding = nn.Embedding(num_courses, embedding_dim)
        self.user_bias = nn.Embedding(num_users, 1)
        self.course_bias = nn.Embedding(num_courses, 1)

    def forward(self, users, courses):
        interaction = (
            self.user_embedding(users) * self.course_embedding(courses)
        ).sum(dim=1)
        return (
            interaction
            + self.user_bias(users).squeeze(-1)
            + self.course_bias(courses).squeeze(-1)
        )


def load_production_checkpoint():
    return torch.load(MF_PATH, map_location="cpu", weights_only=False)


def ensure_required_tables():
    """Verifie que les tables necessaires existent (SANS creer ni modifier).

    On ne fait volontairement PAS appel a `init_db()` ici : `init_db()` peut
    declencher une rotation du mot de passe administrateur (effet de bord non
    souhaitable dans un pipeline). Un reentrainement s'execute sur une base
    deja initialisee.
    """

    conn = get_connection()

    try:
        names = {
            row[0]
            for row in conn.execute(
                ("SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema()"
                 if "MOOCCUBEX_DATABASE_URL" in os.environ else
                 "SELECT name FROM sqlite_master WHERE type = 'table'")
            )
        }

    finally:
        conn.close()

    missing = [t for t in ("users", "interactions_clean") if t not in names]

    if missing:
        raise SystemExit(
            "Tables manquantes : " + ", ".join(missing)
            + ". Initialisez l'application (init_db) puis lancez l'ETL "
            "avant le reentrainement."
        )


def collect_new_user_ids(user_to_idx):
    """Identifiants d'etudiants REELS presents dans `interactions_clean` mais
    absents du mapping courant (ex. comptes STU_ crees apres l'entrainement).

    Sont EXCLUS :
      - les comptes de demonstration (`is_demo = 1`) ;
      - les comptes PREPARES non encore actives (`students.account_type =
        'prepared') : leurs donnees ne doivent pas alimenter le modele servant
        les participants reels.

    Les identifiants sont tries pour un resultat deterministe (reproductibilite).
    """

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT DISTINCT ic.user_id
            FROM interactions_clean ic
            JOIN users u ON u.user_id = ic.user_id
            LEFT JOIN students s ON s.user_id = ic.user_id
            WHERE u.is_demo = 0
              AND s.account_type='real' AND s.consent=1
            """
        ).fetchall()

    finally:
        conn.close()

    present = {row["user_id"] for row in rows}
    return sorted(present - set(user_to_idx.keys()))


def extend_mapping(user_to_idx, new_ids):
    """Etend le mapping en AJOUTANT les nouveaux identifiants en fin d'index.

    Les indices existants sont PRESERVES (indispensable pour un fine-tuning
    incremental : les embeddings deja appris restent alignes).
    """

    if not new_ids:
        return dict(user_to_idx)

    start = len(user_to_idx)
    new_mapping = dict(user_to_idx)

    for offset, user_id in enumerate(new_ids):
        new_mapping[user_id] = start + offset

    return new_mapping


def extend_state_dict(state_dict, n_old_users, n_new_users, dim):
    """Etend les parametres utilisateur du modele aux nouveaux comptes.

    Seules les lignes utilisateur (`user_embedding.weight`, `user_bias.weight`)
    sont etendues : les anciennes lignes sont copiees telles quelles, les
    nouvelles sont initialisees aleatoirement (petit ecart-type). Les parametres
    COURS sont inchanges (catalogue fixe).
    """

    if n_new_users <= 0:
        return dict(state_dict)

    torch.manual_seed(SEED)

    extended = {}

    for key, tensor in state_dict.items():

        if key in ("user_embedding.weight", "user_bias.weight"):

            n_cols = tensor.shape[1]
            new_tensor = torch.zeros(
                n_old_users + n_new_users, n_cols, dtype=tensor.dtype
            )
            new_tensor[:n_old_users] = tensor
            new_tensor[n_old_users:] = torch.randn(
                n_new_users, n_cols, dtype=tensor.dtype
            ) * NEW_USER_INIT_STD
            extended[key] = new_tensor

        else:
            extended[key] = tensor

    return extended


def collect_positives(user_to_idx, course_to_idx, sample_rows):
    """Positifs = echantillon train.csv + interactions nettoyees positives."""

    positives = []

    if TRAIN_PATH.exists():
        df = pd.read_csv(
            TRAIN_PATH,
            usecols=["user_id", "course_id"],
            dtype={"user_id": str, "course_id": str},
            nrows=sample_rows,
        )
        for user_id, course_id in zip(df["user_id"], df["course_id"]):
            ui = user_to_idx.get(user_id)
            ci = course_to_idx.get(course_id)
            if ui is not None and ci is not None:
                positives.append((ui, ci))

    conn = get_connection()
    try:
        placeholders = ",".join("?" for _ in POSITIVE_EVENT_TYPES)
        rows = conn.execute(
            f"""
            SELECT DISTINCT ic.user_id, ic.course_id FROM interactions_clean ic
            JOIN students s ON s.user_id=ic.user_id
            JOIN users u ON u.user_id=ic.user_id
            LEFT JOIN feedback f ON f.user_id=ic.user_id AND f.course_id=ic.course_id
            WHERE ic.event_type IN ({placeholders}) AND s.account_type='real'
              AND s.consent=1 AND u.is_demo=0 AND (f.rating IS NULL OR f.rating>=3)
              AND (ic.event_type='completion' OR (ic.event_type='feedback' AND f.rating>=4)
                   OR (ic.event_type='view_time' AND ic.value>=60))
            """,
            POSITIVE_EVENT_TYPES,
        ).fetchall()
    finally:
        conn.close()

    for row in rows:
        ui = user_to_idx.get(row["user_id"])
        ci = course_to_idx.get(row["course_id"])
        if ui is not None and ci is not None:
            positives.append((ui, ci))

    return positives


def finetune(positives, num_users, num_courses, dim, state_dict, epochs):
    """Fine-tuning par échantillonnage negatif (BCE sur les logits)."""

    torch.manual_seed(SEED)

    model = MatrixFactorization(num_users, num_courses, dim)
    model.load_state_dict(state_dict)
    model.train()

    optimizer = torch.optim.Adam(model.parameters(), lr=LR)

    pos = torch.tensor(positives, dtype=torch.long)

    known = {}
    for uid,cid in positives:
        known.setdefault(uid,set()).add(cid)
    if any(len(items)>=num_courses for items in known.values()):
        raise ValueError("Aucun négatif disponible pour un des profils")
    last_loss = None

    for _ in range(epochs):
        perm = torch.randperm(len(pos))
        for start in range(0, len(pos), BATCH_SIZE):
            batch = pos[perm[start:start + BATCH_SIZE]]
            users = batch[:, 0]
            courses = batch[:, 1]
            negatives = torch.randint(0, num_courses, (len(users),))

            for i,uid in enumerate(users.tolist()):
                while int(negatives[i]) in known[uid]:
                    negatives[i] = torch.randint(num_courses,())
            pos_scores = model(users, courses)
            neg_scores = model(users, negatives)

            logits = torch.cat([pos_scores, neg_scores])
            labels = torch.cat([
                torch.ones_like(pos_scores),
                torch.zeros_like(neg_scores),
            ])

            loss = F.binary_cross_entropy_with_logits(logits, labels)

            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

            last_loss = float(loss.item())

    model.eval()
    return model, last_loss


def save_checkpoint(model, checkpoint, out_path):
    new_checkpoint = dict(checkpoint)
    new_checkpoint["model_state_dict"] = model.state_dict()
    torch.save(new_checkpoint, out_path)
    return out_path


def validate_catalog(weights, courses, validation, train):
    """Score du profil moyen sur validation publique, sans données TN/TA."""
    mapping = {c:i for i,c in enumerate(courses)}
    vectors = F.normalize(weights["course_embedding.weight"].detach().cpu(),dim=1)
    bias = weights["course_bias.weight"].detach().cpu().flatten()
    profiles, targets, excludes = [],[],[]
    for uid,cid in validation[["user_id","course_id"]].itertuples(index=False,name=None):
        seen = [mapping[c] for c in train.get(uid,()) if c in mapping]
        if seen and cid in mapping and mapping[cid] not in seen:
            profiles.append(vectors[seen].mean(0))
            targets.append(mapping[cid])
            excludes.append(seen)
    if not profiles:
        raise ValueError("Validation sans profil exploitable")
    scores = F.normalize(torch.stack(profiles),dim=1) @ vectors.T + bias
    if not torch.isfinite(scores).all():
        raise ValueError("Scores non finis")
    for i,seen in enumerate(excludes):
        scores[i,seen] = -torch.inf
    ranking = scores.topk(min(10,len(courses))).indices
    gains = (ranking==torch.tensor(targets)[:,None]).float()
    return float((gains/torch.log2(torch.arange(ranking.shape[1])+2)).sum(1).mean())


def cmd_retrain(args):
    started = time.perf_counter()
    ensure_required_tables()

    checkpoint = load_production_checkpoint()
    user_to_idx = dict(checkpoint["user_to_idx"])
    course_to_idx = checkpoint["course_to_idx"]
    dim = checkpoint["embedding_dim"]

    print(
        f"Mapping courant : {len(user_to_idx)} utilisateurs, "
        f"{len(course_to_idx)} cours"
    )

    # --- Integration des nouveaux comptes (STU_ / participants reels) -----
    new_ids = collect_new_user_ids(user_to_idx)
    print(f"Nouveaux comptes a integrer au mapping : {len(new_ids)}")



    if args.dry_run:
        print(
            "[dry-run] Aucune modification : aucun entrainement, "
            "aucune version creee, production inchangee."
        )
        return

    new_user_to_idx = extend_mapping(user_to_idx, new_ids)
    n_new = len(new_ids)

    state_dict = extend_state_dict(
        checkpoint["model_state_dict"], len(user_to_idx), n_new, dim
    )
    # Le checkpoint est mis a jour AVANT sauvegarde : le mapping resultant y est
    # embarque (version auto-porteuse modele + mapping).
    checkpoint["user_to_idx"] = new_user_to_idx
    checkpoint["model_state_dict"] = state_dict

    print(f"Positifs : echantillon train.csv (nrows={args.sample}) "
          f"+ interactions nettoyees")

    positives = collect_positives(new_user_to_idx, course_to_idx, args.sample)

    if not positives:
        print("Aucun positif disponible : reentrainement annule.")
        return

    print(f"Positifs retenus : {len(positives)}")

    validation = pd.read_csv(TRAIN_PATH.with_name("validation.csv")).sample(frac=1,random_state=42).head(512)
    parts = [chunk[chunk.user_id.isin(validation.user_id)] for chunk in
             pd.read_csv(TRAIN_PATH,usecols=["user_id","course_id"],chunksize=150000)]
    histories = pd.concat(parts).groupby("user_id").course_id.apply(list).to_dict()
    ordered = sorted(course_to_idx,key=course_to_idx.get)
    prior = validate_catalog(state_dict,ordered,validation,histories)
    model, last_loss = finetune(
        positives,
        len(new_user_to_idx),
        len(course_to_idx),
        dim,
        state_dict,
        args.epochs,
    )

    current = validate_catalog(model.state_dict(),ordered,validation,histories)
    save_checkpoint(model, checkpoint, TMP_CHECKPOINT)

    metrics = {
        "validation_ndcg10_before":prior, "validation_ndcg10_after":current,
        "duration_seconds":round(time.perf_counter()-started,3),
        "positives": len(positives),
        "epochs": args.epochs,
        "final_train_loss": (round(last_loss, 6) if last_loss is not None else None),
        "new_users": n_new,
        "total_users": len(new_user_to_idx),
        "total_courses": len(course_to_idx),
    }

    entry = registry.register_version(
        TMP_CHECKPOINT,
        metrics=metrics,
        notes=(
            "Fine-tuning incremental (train.csv echantillon + interactions "
            f"nettoyees) avec integration de {n_new} nouveau(x) compte(s) "
            "(STU_/reels) dans le mapping"
        ),
    )

    TMP_CHECKPOINT.unlink(missing_ok=True)

    print(f"Nouvelle version enregistree : {entry['version']} | metriques : {metrics}")

    status = dict(metrics,version=entry["version"],run_at=datetime.now(timezone.utc).isoformat(),
                  status="review" if current>=prior else "degraded")
    conn=get_connection()
    try:
        conn.execute("INSERT INTO pipeline_runs(kind,report) VALUES (?,?)",("candidate",json.dumps(status)))
        conn.commit()
    finally:
        conn.close()
    if current >= prior:
        with np.load(ROOT/"deployment/catalog.npz") as base:
            if set(base["courses"])!=set(ordered):
                raise ValueError("Catalogue incompatible")
            order=[course_to_idx[c] for c in base["courses"]]
            np.savez_compressed((ROOT/entry["path"]).with_suffix(".npz"),
                courses=base["courses"],ranking=base["ranking"],popularity=base["popularity"],
                embeddings=model.course_embedding.weight.detach().cpu().numpy()[order],
                bias=model.course_bias.weight.detach().cpu().numpy()[order])
    print("Candidat hors ligne",status["status"],"aucune activation automatique.")


def cmd_bootstrap():
    if registry.get_active_version() is not None or registry.list_versions()["versions"]:
        print("Registre deja initialise :", registry.get_active_version())
        return

    entry = registry.register_version(
        MF_PATH,
        metrics={},
        notes="Version initiale : modele de production existant",
    )
    registry.activate(entry["version"])
    print(f"Version initiale enregistree et activee : {entry['version']}")


def main():
    parser = argparse.ArgumentParser(description="Reentrainement versionne MF")
    parser.add_argument("--epochs", type=int, default=DEFAULT_EPOCHS)
    parser.add_argument("--sample", type=int, default=DEFAULT_SAMPLE)
    parser.add_argument("--activate", metavar="VERSION",
                        help="Activer la nouvelle version apres enregistrement")
    parser.add_argument("--dry-run", action="store_true",
                        help="Afficher les comptes a integrer sans rien modifier")
    parser.add_argument("--bootstrap", action="store_true")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--list", action="store_true")

    args = parser.parse_args()

    if args.activate:
        entry=next((v for v in registry.list_versions()["versions"] if v["version"]==args.activate),None)
        if not entry or not (ROOT/entry["path"]).with_suffix(".npz").exists():
            raise SystemExit("Aucun candidat validé pour cette version.")
        registry.activate(args.activate)
    elif args.bootstrap:
        cmd_bootstrap()
    elif args.rollback:
        entry = registry.rollback()
        print(f"Rollback effectue. Version active : {entry['version']}")
    elif args.list:
        manifest = registry.list_versions()
        print("Version active :", manifest.get("active"))
        for item in manifest["versions"]:
            print(" ", item["version"], item["created_at"], item["metrics"])
    else:
        cmd_retrain(args)


if __name__ == "__main__":
    main()
