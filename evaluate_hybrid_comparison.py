"""Evaluation hors ligne : ajoute le modele Hybrid MF + TF-IDF au comparatif.

Reproduit EXACTEMENT le protocole du notebook 17 (meme split temporel, meme
echantillon de 10 000 utilisateurs, memes metriques Precision@10 / Recall@10 /
NDCG@10), puis evalue en plus le modele Hybrid MF + TF-IDF (fusion min-max
alpha * MF + (1 - alpha) * contenu TF-IDF, alpha = 0.5) tel qu'industrialise
dans deployment/app/services/recommender.py.

Aucun resultat n'est invente : les scores Popularite / TF-IDF / MF sont
recalcules et compares aux valeurs existantes du CSV a titre de controle.
"""

import gc
import json
import random
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from scipy.sparse import load_npz

BASE_DIR = Path(r"C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main")
DATA_DIR = BASE_DIR / "data" / "processed"
MODELS_DIR = BASE_DIR / "models"
CSV_PATH = DATA_DIR / "comparison_validation_common.csv"

SEED = 42
TOP_K = 10
MAX_EVAL_USERS = 10_000
BATCH_SIZE = 64
ALPHA = 0.5  # poids MF dans la fusion hybride (identique au service)

np.random.seed(SEED)
random.seed(SEED)
torch.manual_seed(SEED)

DEVICE = torch.device("cpu")

OUT = open("_eval_out.txt", "w", encoding="utf-8")


def log(*args):
    print(*args, file=OUT)
    OUT.flush()


class MatrixFactorization(nn.Module):
    def __init__(self, num_users, num_courses, embedding_dim=32):
        super().__init__()
        self.user_embedding = nn.Embedding(num_users, embedding_dim)
        self.course_embedding = nn.Embedding(num_courses, embedding_dim)
        self.user_bias = nn.Embedding(num_users, 1)
        self.course_bias = nn.Embedding(num_courses, 1)
        nn.init.normal_(self.user_embedding.weight, std=0.01)
        nn.init.normal_(self.course_embedding.weight, std=0.01)
        nn.init.zeros_(self.user_bias.weight)
        nn.init.zeros_(self.course_bias.weight)

    def forward(self, users, courses):
        user_vectors = self.user_embedding(users)
        course_vectors = self.course_embedding(courses)
        interaction = (user_vectors * course_vectors).sum(dim=1)
        user_bias = self.user_bias(users).squeeze(-1)
        course_bias = self.course_bias(courses).squeeze(-1)
        return interaction + user_bias + course_bias


# -----------------------------------------------------
# 1. Chargement des checkpoints -> utilisateurs/catalogue communs
# -----------------------------------------------------
checkpoint_files = {
    "mf": "matrix_factorization.pth",
    "ncf": "ncf_model.pth",
    "tt": "two_tower_model.pth",
    "hybrid": "two_tower_hybrid.pth",
}
ckpts = {
    name: torch.load(MODELS_DIR / filename, map_location=DEVICE, weights_only=False)
    for name, filename in checkpoint_files.items()
}

common_users = set(ckpts["mf"]["user_to_idx"])
for name in ("ncf", "tt", "hybrid"):
    common_users &= set(ckpts[name]["user_to_idx"])

common_course_ids = sorted(
    set(ckpts["mf"]["course_to_idx"])
    & set(ckpts["tt"]["course_to_idx"])
    & set(ckpts["hybrid"]["course_to_idx"])
    & set(ckpts["ncf"]["course_to_idx"])
)
log("Utilisateurs communs :", len(common_users))
log("Catalogue commun :", len(common_course_ids))
assert len(common_course_ids) == 3003, "Catalogue commun != 3003"

mf_ckpt = ckpts["mf"]
mf_course_to_idx = mf_ckpt["course_to_idx"]
mf_user_to_idx = mf_ckpt["user_to_idx"]

del ckpts["ncf"], ckpts["tt"], ckpts["hybrid"]
gc.collect()

course_to_pos = {c: i for i, c in enumerate(common_course_ids)}
common_course_set = set(common_course_ids)

# -----------------------------------------------------
# 2. Split temporel : preparation de la validation
# -----------------------------------------------------
validation = pd.read_csv(
    DATA_DIR / "validation.csv",
    dtype={"user_id": str, "course_id": str},
)
validation = validation.drop_duplicates("user_id", keep="last").copy()
validation = validation[
    validation["user_id"].isin(common_users)
    & validation["course_id"].isin(common_course_set)
].copy()

candidate_users = set(validation["user_id"])
log("Utilisateurs candidats (post-filtre catalogue) :", len(candidate_users))

# -----------------------------------------------------
# 3. Lecture de train.csv par lots -> historique + popularite
# -----------------------------------------------------
train_seen_pos = {}
pop_counts = {}

reader = pd.read_csv(
    DATA_DIR / "train.csv",
    usecols=["user_id", "course_id"],
    dtype={"user_id": str, "course_id": str},
    chunksize=500_000,
)

n_chunk = 0
for chunk in reader:
    n_chunk += 1
    cat_mask = chunk["course_id"].isin(common_course_set)

    # Popularite (uniquement les cours du catalogue)
    for cid, count in chunk.loc[cat_mask, "course_id"].value_counts().items():
        pop_counts[cid] = pop_counts.get(cid, 0) + int(count)

    # Historique des utilisateurs candidats uniquement (positions).
    # Boucle zip vectorisee (plus rapide que groupby().agg(lambda) sur
    # plusieurs centaines de milliers de groupes).
    sub = chunk.loc[cat_mask & chunk["user_id"].isin(candidate_users)]
    if not sub.empty:
        poses = sub["course_id"].map(course_to_pos).to_numpy(dtype=np.int64)
        for uid, pos in zip(sub["user_id"].to_numpy(), poses):
            entry = train_seen_pos.get(uid)
            if entry is None:
                train_seen_pos[uid] = {int(pos)}
            else:
                entry.add(int(pos))

    log(f"  chunk {n_chunk} traite | users avec historique: {len(train_seen_pos)}")

log("Utilisateurs avec historique :", len(train_seen_pos))

# Exclure les cibles deja vues dans le train
target_pos_series = validation["course_id"].map(course_to_pos)
seen_bool = np.array([
    (not pd.isna(pos)) and (int(pos) in train_seen_pos.get(uid, ()))
    for uid, pos in zip(validation["user_id"], target_pos_series)
])
validation = validation[~seen_bool].copy()

if len(validation) > MAX_EVAL_USERS:
    validation = validation.sample(n=MAX_EVAL_USERS, random_state=SEED)
validation = validation.reset_index(drop=True)

eval_user_ids = validation["user_id"].tolist()
target_positions = np.array(
    [course_to_pos[c] for c in validation["course_id"]], dtype=np.int64
)
seen_positions = {
    uid: train_seen_pos.get(uid, []) for uid in eval_user_ids
}
log("Utilisateurs evalues :", len(eval_user_ids))

# -----------------------------------------------------
# 4. Caracteristiques TF-IDF + popularite + modele MF
# -----------------------------------------------------
tfidf_all = load_npz(DATA_DIR / "course_tfidf.npz").tocsr().astype(np.float32)
mapping = pd.read_csv(
    DATA_DIR / "course_mapping_hybrid.csv", dtype={"course_id": str}
)
mapping_by_id = mapping.set_index("course_id")["idx"].to_dict()
tfidf_common = tfidf_all[[mapping_by_id[c] for c in common_course_ids]].tocsr()
log("TF-IDF commun :", tfidf_common.shape)

popularity_scores = np.array(
    [pop_counts.get(c, 0) for c in common_course_ids], dtype=np.float32
)

mf_model = MatrixFactorization(
    len(mf_user_to_idx), len(mf_course_to_idx), mf_ckpt["embedding_dim"]
).to(DEVICE)
mf_model.load_state_dict(mf_ckpt["model_state_dict"])
mf_model.eval()

mf_course_idx_np = np.array(
    [mf_course_to_idx[c] for c in common_course_ids], dtype=np.int64
)

# -----------------------------------------------------
# 5. Scoring + metriques (identiques au notebook 17)
# -----------------------------------------------------
def topk_from_scores(scores, k=TOP_K):
    k_eff = min(k, scores.shape[1])
    part = np.argpartition(-scores, kth=k_eff - 1, axis=1)[:, :k_eff]
    row_idx = np.arange(scores.shape[0])[:, None]
    order = np.argsort(-scores[row_idx, part], axis=1)
    return part[row_idx, order]


def mask_seen(scores, batch_user_ids):
    scores = scores.copy()
    for row, uid in enumerate(batch_user_ids):
        positions = seen_positions[uid]
        if positions:
            scores[row, list(positions)] = -np.inf
    return scores


def evaluate_rankings(rankings):
    hits, ndcgs = [], []
    for row, recs in enumerate(rankings):
        target = target_positions[row]
        matches = np.flatnonzero(recs == target)
        if len(matches):
            rank = int(matches[0]) + 1
            hits.append(1.0)
            ndcgs.append(1.0 / np.log2(rank + 1))
        else:
            hits.append(0.0)
            ndcgs.append(0.0)
    return {
        f"Precision@{TOP_K}": float(np.mean(hits) / TOP_K),
        f"Recall@{TOP_K}": float(np.mean(hits)),
        f"NDCG@{TOP_K}": float(np.mean(ndcgs)),
    }


def batched_user_scores(score_function, user_ids, batch_size=BATCH_SIZE):
    outputs = []
    for start in range(0, len(user_ids), batch_size):
        batch_ids = user_ids[start:start + batch_size]
        scores = score_function(batch_ids)
        scores = mask_seen(scores, batch_ids)
        outputs.append(topk_from_scores(scores))
    return np.vstack(outputs)


train_courses_by_user = {
    uid: [common_course_ids[p] for p in train_seen_pos.get(uid, ())]
    for uid in eval_user_ids
}


def popularity_score_batch(batch_ids):
    return np.tile(popularity_scores, (len(batch_ids), 1)).astype(np.float32)


def tfidf_score_batch(batch_ids):
    rows = []
    for uid in batch_ids:
        history = [
            course_to_pos[c]
            for c in train_courses_by_user.get(uid, [])
            if c in course_to_pos
        ]
        if not history:
            rows.append(np.zeros(len(common_course_ids), dtype=np.float32))
            continue
        profile = tfidf_common[history].mean(axis=0)
        rows.append(
            np.asarray(profile @ tfidf_common.T).ravel().astype(np.float32)
        )
    return np.vstack(rows)


@torch.no_grad()
def mf_score_batch(batch_ids):
    uidx = torch.tensor(
        [mf_user_to_idx[u] for u in batch_ids], dtype=torch.long, device=DEVICE
    )
    cidx = torch.tensor(mf_course_idx_np, dtype=torch.long, device=DEVICE)
    uvec = mf_model.user_embedding(uidx)
    cvec = mf_model.course_embedding(cidx)
    scores = uvec @ cvec.T
    scores += mf_model.user_bias(uidx)
    scores += mf_model.course_bias(cidx).T
    return scores.cpu().numpy().astype(np.float32)


def minmax_rows(matrix):
    mn = matrix.min(axis=1, keepdims=True)
    mx = matrix.max(axis=1, keepdims=True)
    denom = np.where(mx > mn, mx - mn, 1.0)
    return (matrix - mn) / denom


def hybrid_score_batch(batch_ids):
    mf_scores = mf_score_batch(batch_ids)
    content_scores = tfidf_score_batch(batch_ids)
    fused = ALPHA * minmax_rows(mf_scores) + (1 - ALPHA) * minmax_rows(content_scores)
    return fused.astype(np.float32)


log("\nEvaluation en cours...")
pop_rankings = batched_user_scores(popularity_score_batch, eval_user_ids)
tfidf_rankings = batched_user_scores(tfidf_score_batch, eval_user_ids, batch_size=32)
mf_rankings = batched_user_scores(mf_score_batch, eval_user_ids)
hybrid_rankings = batched_user_scores(hybrid_score_batch, eval_user_ids)

metrics = {
    "Popularité": evaluate_rankings(pop_rankings),
    "TF-IDF": evaluate_rankings(tfidf_rankings),
    "Matrix Factorization": evaluate_rankings(mf_rankings),
    "Hybrid MF + TF-IDF": evaluate_rankings(hybrid_rankings),
}

log("\n=== Resultats recalcules (controle) ===")
for name, m in metrics.items():
    log(f"  {name}: {json.dumps(m, ensure_ascii=False)}")

# -----------------------------------------------------
# 6. Fusion avec le CSV existant (on conserve les lignes existantes)
# -----------------------------------------------------
existing = pd.read_csv(CSV_PATH)
log("\n=== Comparaison avec le CSV existant (controle de fidelite) ===")
for name in ("Popularité", "TF-IDF", "Matrix Factorization"):
    row = existing[existing["Modèle"] == name]
    if not row.empty:
        old = row.iloc[0]
        log(
            f"  {name}: CSV NDCG={old['NDCG@10']:.6f} "
            f"| recalcule NDCG={metrics[name]['NDCG@10']:.6f}"
        )

# Retirer une eventuelle ancienne ligne hybride pour eviter les doublons
existing = existing[existing["Modèle"] != "Hybrid MF + TF-IDF"].copy()

new_row = {"Modèle": "Hybrid MF + TF-IDF"}
new_row.update(metrics["Hybrid MF + TF-IDF"])
combined = pd.concat([existing, pd.DataFrame([new_row])], ignore_index=True)
combined = combined.sort_values("NDCG@10", ascending=False).reset_index(drop=True)

combined.to_csv(CSV_PATH, index=False)
log("\nCSV mis a jour :", CSV_PATH)
log(combined.to_string(index=False))

OUT.close()
