"""Phase 2b - Comparatif scientifique ETENDU (P3), sans reentrainement.

Reutilise STRICTEMENT le protocole de phase2_ablation.py :
  - meme split temporel (train.csv / validation.csv) ;
  - meme echantillon d'utilisateurs (MAX_EVAL_USERS=10000, SEED=42) ;
  - meme catalogue commun (3003 cours) ;
  - exclusion des items deja vus dans le train ;
  - une seule cible pertinente par utilisateur (le "next" de validation).

Objectif P3 : evaluer 8 variantes sur un protocole commun :
  1. Popularite
  2. Matrix Factorization (MF, BPR/SVD)
  3. TF-IDF seul
  4. Item-KNN
  5. MF + TF-IDF
  6. Item-KNN + TF-IDF
  7. Item-KNN + MF + TF-IDF
  8. Meilleur hybride + diversification MMR (lambda optimise sur validation)

Metriques : Precision/Recall/NDCG @5,10,20 ; HR@K ; MRR@K ; Coverage@10 ;
Novelty@10 ; ILD@10 ; Diversite disciplinaire@10 ; latence ms/utilisateur.

Separation warm-start (historique train non vide) / cold-start (sans historique).
Optimisation des poids de fusion sur la VALIDATION uniquement.

IMPORTANT :
  * Lecture seule sur les artefacts ; n'ecrit que dans reports/final/.
  * Aucun remplacement du modele de production (hors ligne uniquement).
  * Aucune valeur inventee : tout est recalcule depuis les artefacts existants.
"""

import json
import random
import time
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
import torch
import torch.nn as nn
from scipy.sparse import csr_matrix, load_npz

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data" / "processed"
MODELS = BASE / "models"
OUT = BASE / "reports" / "final"
OUT.mkdir(parents=True, exist_ok=True)

SEED = 42
KS = [5, 10, 20]
TOP_K_MAX = max(KS)
MAX_EVAL_USERS = 10000
BATCH_SIZE = 256
ALPHA = 0.5          # reference (identique au service de production)
MMR_POOL = 50
WEIGHT_STEP = 0.1    # pas du balayage des poids de fusion (validation)

np.random.seed(SEED)
random.seed(SEED)
torch.manual_seed(SEED)
DEVICE = torch.device("cpu")

LOG = open(OUT / "phase2b_extended_log.txt", "w", encoding="utf-8")


def log(*a):
    print(*a, file=LOG)
    LOG.flush()


class MatrixFactorization(nn.Module):
    def __init__(self, num_users, num_courses, embedding_dim=32):
        super().__init__()
        self.user_embedding = nn.Embedding(num_users, embedding_dim)
        self.course_embedding = nn.Embedding(num_courses, embedding_dim)
        self.user_bias = nn.Embedding(num_users, 1)
        self.course_bias = nn.Embedding(num_courses, 1)

    def forward(self, users, courses):
        return (
            (self.user_embedding(users) * self.course_embedding(courses)).sum(dim=1)
            + self.user_bias(users).squeeze(-1)
            + self.course_bias(courses).squeeze(-1)
        )


# ------------------------------------------------------------------
# 1. Checkpoints -> utilisateurs / catalogue communs
# ------------------------------------------------------------------
ckpt_names = ["matrix_factorization.pth", "ncf_model.pth",
              "two_tower_model.pth", "two_tower_hybrid.pth"]
ckpts = {
    n: torch.load(MODELS / n, map_location=DEVICE, weights_only=False)
    for n in ckpt_names
}

common_users = set(ckpts["matrix_factorization.pth"]["user_to_idx"])
for n in ckpt_names[1:]:
    common_users &= set(ckpts[n]["user_to_idx"])

common_courses = set(ckpts["matrix_factorization.pth"]["course_to_idx"])
for n in ckpt_names[1:]:
    common_courses &= set(ckpts[n]["course_to_idx"])
common_courses = sorted(common_courses)

mf_ckpt = ckpts["matrix_factorization.pth"]
mf_user_to_idx = mf_ckpt["user_to_idx"]
mf_course_to_idx = mf_ckpt["course_to_idx"]
del ckpts
log("Utilisateurs communs :", len(common_users))
log("Catalogue commun :", len(common_courses))
assert len(common_courses) == 3003, len(common_courses)

course_to_pos = {c: i for i, c in enumerate(common_courses)}
common_set = set(common_courses)
n_catalog = len(common_courses)

# ------------------------------------------------------------------
# 2. Split temporel : cible de validation
# ------------------------------------------------------------------
validation = pd.read_csv(DATA / "validation.csv", dtype={"user_id": str, "course_id": str})
validation = validation.drop_duplicates("user_id", keep="last").copy()
validation = validation[
    validation["user_id"].isin(common_users) & validation["course_id"].isin(common_set)
].copy()
candidate_users = set(validation["user_id"])
log("Utilisateurs candidats :", len(candidate_users))

# ------------------------------------------------------------------
# 3. train.csv : historique, popularite, matrice item-item
# ------------------------------------------------------------------
train_seen_pos = {}
pop_counts = {}
u_codes_list, c_pos_list = [], []

reader = pd.read_csv(DATA / "train.csv", usecols=["user_id", "course_id"],
                     dtype={"user_id": str, "course_id": str}, chunksize=500_000)
for chunk in reader:
    cat_mask = chunk["course_id"].isin(common_set)
    for cid, cnt in chunk.loc[cat_mask, "course_id"].value_counts().items():
        pop_counts[cid] = pop_counts.get(cid, 0) + int(cnt)
    sub = chunk.loc[cat_mask]
    if sub.empty:
        continue
    poses = sub["course_id"].map(course_to_pos).to_numpy(dtype=np.int64)
    for uid, pos in zip(sub["user_id"].to_numpy(), poses):
        s = train_seen_pos.get(uid)
        if s is None:
            train_seen_pos[uid] = {int(pos)}
        else:
            s.add(int(pos))
    u_codes_list.append(sub["user_id"].to_numpy())
    c_pos_list.append(poses)

log("Utilisateurs avec historique :", len(train_seen_pos))

all_users_arr = np.concatenate(u_codes_list)
all_cpos_arr = np.concatenate(c_pos_list)
u_codes, u_uniques = pd.factorize(all_users_arr, sort=False)
R = csr_matrix(
    (np.ones(len(u_codes), dtype=np.float32), (u_codes, all_cpos_arr)),
    shape=(len(u_uniques), n_catalog),
)
R.data[:] = 1.0
Xt = R.T.tocsr()
co = np.asarray((Xt @ Xt.T).todense(), dtype=np.float32)
norms = np.sqrt(np.clip(np.diag(co), 1e-9, None))
item_sim = co / np.outer(norms, norms)  # (n_catalog, n_catalog)
del co, R, Xt
log("Matrice item-item :", item_sim.shape)

target_series = validation["course_id"].map(course_to_pos)
seen_bool = np.array([
    (not pd.isna(pos)) and (int(pos) in train_seen_pos.get(uid, ()))
    for uid, pos in zip(validation["user_id"], target_series)
])
validation = validation[~seen_bool].copy()
if len(validation) > MAX_EVAL_USERS:
    validation = validation.sample(n=MAX_EVAL_USERS, random_state=SEED)
validation = validation.reset_index(drop=True)
eval_users = validation["user_id"].tolist()
targets = np.array([course_to_pos[c] for c in validation["course_id"]], dtype=np.int64)
seen = {u: train_seen_pos.get(u, set()) for u in eval_users}
log("Utilisateurs evalues :", len(eval_users))

# warm / cold : historique train non vide
is_warm = np.array([len(seen[u]) > 0 for u in eval_users])
n_warm = int(is_warm.sum())
n_cold = int((~is_warm).sum())
log("Warm-start :", n_warm, "| Cold-start :", n_cold)

# ------------------------------------------------------------------
# 4. Caracteristiques : TF-IDF, popularite, embeddings
# ------------------------------------------------------------------
tfidf_all = load_npz(DATA / "course_tfidf.npz").tocsr().astype(np.float32)
mapping = pd.read_csv(DATA / "course_mapping_hybrid.csv", dtype={"course_id": str})
map_by_id = dict(zip(mapping["course_id"], mapping["idx"].astype(int)))
tfidf_common = tfidf_all[[map_by_id[c] for c in common_courses]].tocsr()
log("TF-IDF commun :", tfidf_common.shape)

pop_scores = np.array([pop_counts.get(c, 0) for c in common_courses], dtype=np.float32)
total_train = float(pop_scores.sum())

mf_model = MatrixFactorization(len(mf_user_to_idx), len(mf_course_to_idx),
                               mf_ckpt["embedding_dim"]).to(DEVICE)
mf_model.load_state_dict(mf_ckpt["model_state_dict"])
mf_model.eval()
mf_course_idx = np.array([mf_course_to_idx[c] for c in common_courses], dtype=np.int64)

u_emb = mf_model.user_embedding.weight.detach().numpy()
c_emb = mf_model.course_embedding.weight.detach().numpy()
u_emb_n = (u_emb / (np.linalg.norm(u_emb, axis=1, keepdims=True) + 1e-9)).astype(np.float32)
c_emb_n = (c_emb / (np.linalg.norm(c_emb, axis=1, keepdims=True) + 1e-9)).astype(np.float32)
c_emb_common = c_emb_n[mf_course_idx]  # (n_catalog, dim) normalise

# disciplines par cours (derives du train, jamais du test)
meta = pd.read_csv(BASE / "course_metadata_light(1).csv")
meta["course_id"] = meta["course_id"].astype(str)
meta_by_id = meta.set_index("course_id")["field"].to_dict()
course_disciplines = {}
for c in common_courses:
    field = meta_by_id.get(c)
    if isinstance(field, str) and field:
        course_disciplines[c] = {f.strip() for f in field.split("|")}
log("Cours avec disciplines :", len(course_disciplines))

# ------------------------------------------------------------------
# 5. Scores pre-calcules (matrices n_eval x n_catalog)
# ------------------------------------------------------------------
history_pos_by_user = {u: sorted(train_seen_pos.get(u, set())) for u in eval_users}

pop_matrix = np.tile(pop_scores, (len(eval_users), 1)).astype(np.float32)

tfidf_rows = []
for u in eval_users:
    h = history_pos_by_user[u]
    if not h:
        tfidf_rows.append(np.zeros(n_catalog, dtype=np.float32))
        continue
    profile = tfidf_common[h].mean(axis=0)
    tfidf_rows.append(np.asarray(profile @ tfidf_common.T).ravel().astype(np.float32))
tfidf_matrix = np.vstack(tfidf_rows)

mf_scores_matrix = np.empty((len(eval_users), n_catalog), dtype=np.float32)
with torch.no_grad():
    cidx = torch.tensor(mf_course_idx, dtype=torch.long, device=DEVICE)
    cvec = mf_model.course_embedding(cidx)
    cb = mf_model.course_bias(cidx).reshape(-1)
    for s in range(0, len(eval_users), BATCH_SIZE):
        b = eval_users[s:s + BATCH_SIZE]
        uidx = torch.tensor([mf_user_to_idx[u] for u in b], dtype=torch.long, device=DEVICE)
        uvec = mf_model.user_embedding(uidx)
        sc = (uvec @ cvec.T + mf_model.user_bias(uidx)).cpu().numpy()
        mf_scores_matrix[s:s + BATCH_SIZE] = (sc + cb.cpu().numpy()).astype(np.float32)

hist_bin = csr_matrix(
    (np.ones(sum(len(history_pos_by_user[u]) for u in eval_users), dtype=np.float32),
     (np.repeat(np.arange(len(eval_users)),
                [len(history_pos_by_user[u]) for u in eval_users]),
      np.concatenate([history_pos_by_user[u] for u in eval_users]))),
    shape=(len(eval_users), n_catalog),
)
itemknn_matrix = np.asarray(hist_bin @ item_sim, dtype=np.float32)
log("Item-KNN scores OK")


def minmax_rows(m):
    mn = m.min(axis=1, keepdims=True)
    mx = m.max(axis=1, keepdims=True)
    den = np.where(mx > mn, mx - mn, 1.0)
    return (m - mn) / den


def mask_seen_scores(scores):
    s = scores.copy()
    for r, u in enumerate(eval_users):
        p = history_pos_by_user[u]
        if p:
            s[r, list(p)] = -np.inf
    return s


def topk_positions(scores, k=TOP_K_MAX):
    part = np.argpartition(-scores, kth=k - 1, axis=1)[:, :k]
    rows = np.arange(scores.shape[0])[:, None]
    order = np.argsort(-scores[rows, part], axis=1)
    return part[rows, order]


# ------------------------------------------------------------------
# 6. Metriques (identiques a phase2_ablation + diversite disciplinaire)
# ------------------------------------------------------------------
def evaluate(rankings, k_values=KS, mask=None, targets_arr=None):
    idx = np.arange(len(eval_users)) if mask is None else np.where(mask)[0]
    tgt = targets if targets_arr is None else targets_arr
    rank_sub = rankings[idx]
    tar_sub = tgt[idx]
    n = len(idx)
    if n == 0:
        return {}
    out = {}
    for k in k_values:
        rk = rank_sub[:, :k]
        hit = (rk == tar_sub[:, None])
        any_hit = hit.any(axis=1)
        ranks = np.where(any_hit, hit.argmax(axis=1) + 1, 0)
        prec = any_hit.mean() / k
        rec = any_hit.mean()
        ndcg = np.where(any_hit, 1.0 / np.log2(ranks + 1), 0.0).mean()
        mrr = np.where(any_hit, 1.0 / ranks, 0.0).mean()
        out[f"Precision@{k}"] = round(float(prec), 6)
        out[f"Recall@{k}"] = round(float(rec), 6)
        out[f"NDCG@{k}"] = round(float(ndcg), 6)
        out[f"HR@{k}"] = round(float(any_hit.mean()), 6)
        out[f"MRR@{k}"] = round(float(mrr), 6)
    return out


def ild_at_k(rankings, k=10, emb=c_emb_common, mask=None):
    idx = np.arange(len(eval_users)) if mask is None else np.where(mask)[0]
    sims = emb @ emb.T
    vals = []
    for r in rankings[idx, :k]:
        sub = sims[np.ix_(r, r)]
        iu = np.triu_indices(k, k=1)
        vals.append(float(np.mean(1 - sub[iu])))
    return round(float(np.mean(vals)), 6) if vals else None


def coverage_at_k(rankings, k=10, mask=None):
    idx = np.arange(len(eval_users)) if mask is None else np.where(mask)[0]
    used = np.unique(rankings[idx, :k])
    return round(len(used) / n_catalog, 6)


def novelty_at_k(rankings, k=10, mask=None):
    idx = np.arange(len(eval_users)) if mask is None else np.where(mask)[0]
    p = np.clip(pop_scores / total_train, 1e-12, None)
    self_info = -np.log2(p)
    vals = [float(np.mean(self_info[r])) for r in rankings[idx, :k]]
    return round(float(np.mean(vals)), 6) if vals else None


def disc_diversity_at_k(rankings, k=10, mask=None):
    """Nombre moyen de disciplines DISTINCTES dans le top-k (catalogue commun)."""
    idx = np.arange(len(eval_users)) if mask is None else np.where(mask)[0]
    vals = []
    for r in rankings[idx, :k]:
        discs = set()
        for pos in r:
            discs |= course_disciplines.get(common_courses[pos], set())
        vals.append(len(discs))
    return round(float(np.mean(vals)), 6) if vals else None


def full_metrics(rankings, elapsed=None, mask=None):
    m = evaluate(rankings, mask=mask)
    if not m:
        return m
    m["ILD@10"] = ild_at_k(rankings, 10, mask=mask)
    m["Coverage@10"] = coverage_at_k(rankings, 10, mask=mask)
    m["Novelty@10"] = novelty_at_k(rankings, 10, mask=mask)
    m["DivDisc@10"] = disc_diversity_at_k(rankings, 10, mask=mask)
    if elapsed is not None:
        n = int(mask.sum()) if mask is not None else len(eval_users)
        m["Temps_inference_ms_par_user"] = round(elapsed * 1000.0 / max(n, 1), 4)
    return m


def rank_and_time(score_matrix):
    t0 = time.perf_counter()
    r = topk_positions(mask_seen_scores(score_matrix))
    return r, time.perf_counter() - t0


def ndcg10(rankings, mask=None):
    return evaluate(rankings, k_values=[10], mask=mask).get("NDCG@10", 0.0)


# ------------------------------------------------------------------
# 7. MMR hors ligne
# ------------------------------------------------------------------
def mmr_rerank(scores_matrix, lambda_param, pool=MMR_POOL, k=TOP_K_MAX):
    if lambda_param >= 1.0:
        return topk_positions(mask_seen_scores(scores_matrix), k)
    sm = mask_seen_scores(scores_matrix)
    out = np.empty((sm.shape[0], k), dtype=np.int64)
    for r in range(sm.shape[0]):
        row = sm[r]
        cand = np.argpartition(-row, pool - 1)[:pool]
        cand = cand[np.argsort(-row[cand])]
        rel = row[cand]
        rmin, rmax = rel.min(), rel.max()
        rel = (rel - rmin) / (rmax - rmin) if rmax > rmin else np.ones_like(rel)
        emb = c_emb_common[cand]
        sim = emb @ emb.T
        selected = []
        avail = list(range(len(cand)))
        while avail and len(selected) < k:
            if not selected:
                best = max(avail, key=lambda i: rel[i])
            else:
                best, best_val = None, None
                for i in avail:
                    div = float(sim[i, selected].max())
                    val = lambda_param * rel[i] - (1 - lambda_param) * div
                    if best_val is None or val > best_val:
                        best_val, best = val, i
            selected.append(best)
            avail.remove(best)
        out[r] = cand[selected]
    return out


# ------------------------------------------------------------------
# 8. Normalisation + optimisation des poids (VALIDATION uniquement)
# ------------------------------------------------------------------
mf_norm = minmax_rows(mf_scores_matrix)
tfidf_norm = minmax_rows(tfidf_matrix)
itemknn_norm = minmax_rows(itemknn_matrix)
pop_norm = minmax_rows(pop_matrix)

log("\n=== Optimisation des poids de fusion (NDCG@10, validation) ===")
weight_rows = []

# 5. MF + TF-IDF (2 poids)
best_mf_tf = (None, -1, None)
for w in np.round(np.arange(0.0, 1.0 + 1e-9, WEIGHT_STEP), 2):
    fused = ((1 - w) * mf_norm + w * tfidf_norm).astype(np.float32)
    r, _ = rank_and_time(fused)
    v = ndcg10(r)
    weight_rows.append({"famille": "MF+TFIDF", "w_MF": float(round(1 - w, 2)),
                        "w_TFIDF": float(w), "NDCG@10": v})
    if v > best_mf_tf[1]:
        best_mf_tf = (float(round(1 - w, 2)), v, fused.copy())
log("MF+TFIDF : meilleur w_MF=%.2f (NDCG@10=%.6f)" % (best_mf_tf[0], best_mf_tf[1]))

# 6. Item-KNN + TF-IDF (2 poids)
best_ik_tf = (None, -1, None)
for w in np.round(np.arange(0.0, 1.0 + 1e-9, WEIGHT_STEP), 2):
    fused = ((1 - w) * itemknn_norm + w * tfidf_norm).astype(np.float32)
    r, _ = rank_and_time(fused)
    v = ndcg10(r)
    weight_rows.append({"famille": "ItemKNN+TFIDF", "w_ItemKNN": float(round(1 - w, 2)),
                        "w_TFIDF": float(w), "NDCG@10": v})
    if v > best_ik_tf[1]:
        best_ik_tf = (float(round(1 - w, 2)), v, fused.copy())
log("ItemKNN+TFIDF : meilleur w_ItemKNN=%.2f (NDCG@10=%.6f)" % (best_ik_tf[0], best_ik_tf[1]))

# 7. Item-KNN + MF + TF-IDF (3 poids, simplexe, pas=0.1)
best_ik_mf_tf = (None, -1, None)
grid = np.round(np.arange(0.0, 1.0 + 1e-9, WEIGHT_STEP), 2)
for a, b in product(grid, grid):
    if a + b > 1.0 + 1e-9:
        continue
    c = round(1.0 - a - b, 2)
    fused = (a * itemknn_norm + b * mf_norm + c * tfidf_norm).astype(np.float32)
    r, _ = rank_and_time(fused)
    v = ndcg10(r)
    weight_rows.append({"famille": "ItemKNN+MF+TFIDF", "w_ItemKNN": float(a),
                        "w_MF": float(b), "w_TFIDF": float(c), "NDCG@10": v})
    if v > best_ik_mf_tf[1]:
        best_ik_mf_tf = ((float(a), float(b), float(c)), v, fused.copy())
log("ItemKNN+MF+TFIDF : meilleurs poids %s (NDCG@10=%.6f)"
    % (best_ik_mf_tf[0], best_ik_mf_tf[1]))

weight_df = pd.DataFrame(weight_rows)
weight_df.to_csv(OUT / "phase2b_weight_optimization.csv", index=False, encoding="utf-8-sig")

# ------------------------------------------------------------------
# 9. Table principale (8 variantes)
# ------------------------------------------------------------------
log("\n=== Comparatif etendu (8 variantes) ===")
results = {}

r, t = rank_and_time(pop_matrix)
results["1. Popularite (baseline)"] = full_metrics(r, t)

r, t = rank_and_time(mf_scores_matrix)
results["2. MF (BPR/SVD)"] = full_metrics(r, t)

r, t = rank_and_time(tfidf_matrix)
results["3. TF-IDF"] = full_metrics(r, t)

r, t = rank_and_time(itemknn_matrix)
results["4. Item-KNN"] = full_metrics(r, t)

results["5. MF + TF-IDF"] = full_metrics(*rank_and_time(best_mf_tf[2]))
results["6. Item-KNN + TF-IDF"] = full_metrics(*rank_and_time(best_ik_tf[2]))
results["7. Item-KNN + MF + TF-IDF"] = full_metrics(*rank_and_time(best_ik_mf_tf[2]))

# meilleur hybride = meilleur NDCG@10 parmi 5/6/7 sur validation
best_row = max(
    [("5. MF + TF-IDF", best_mf_tf), ("6. Item-KNN + TF-IDF", best_ik_tf),
     ("7. Item-KNN + MF + TF-IDF", best_ik_mf_tf)],
    key=lambda kv: kv[1][1],
)
best_name, (best_w, best_v, best_fused) = best_row
log("Meilleur hybride (validation) :", best_name, "poids=", best_w, "NDCG@10=", best_v)

# 8. meilleur hybride + MMR (lambda optimise sur validation)
lambda_rows = []
best_lam, best_lam_v, best_lam_rank = None, -1, None
for lam in np.round(np.arange(0.0, 1.0 + 1e-9, 0.1), 2):
    t0 = time.perf_counter()
    rr = mmr_rerank(best_fused, float(lam))
    t = time.perf_counter() - t0
    m_lam = evaluate(rr, k_values=[10])
    lambda_rows.append({"lambda": float(lam), "NDCG@10": m_lam["NDCG@10"]})
    if m_lam["NDCG@10"] > best_lam_v:
        best_lam, best_lam_v, best_lam_rank = float(lam), m_lam["NDCG@10"], rr
log("Meilleur lambda (validation) :", best_lam, "NDCG@10=", best_lam_v)

t0 = time.perf_counter()
r_mmr = mmr_rerank(best_fused, best_lam)
t_mmr = time.perf_counter() - t0
results[f"8. {best_name} + MMR (lambda={best_lam})"] = full_metrics(r_mmr, t_mmr)

pd.DataFrame(lambda_rows).to_csv(
    OUT / "phase2b_lambda_best.csv", index=False, encoding="utf-8-sig")

df = pd.DataFrame(results).T
cols_order = (
    [f"Precision@{k}" for k in KS] +
    [f"Recall@{k}" for k in KS] +
    [f"NDCG@{k}" for k in KS] +
    [f"HR@{k}" for k in KS] +
    [f"MRR@{k}" for k in KS] +
    ["ILD@10", "Coverage@10", "Novelty@10", "DivDisc@10",
     "Temps_inference_ms_par_user"]
)
df = df[[c for c in cols_order if c in df.columns]]
df.index.name = "Modele"
df.to_csv(OUT / "phase2b_extended_models.csv", encoding="utf-8-sig")
log(df.to_string())

# ------------------------------------------------------------------
# 10. Separation warm-start / cold-start
# ------------------------------------------------------------------
log("\n=== Warm-start vs Cold-start ===")
warm_rows = []
variant_ranks = {
    "1. Popularite (baseline)": rank_and_time(pop_matrix)[0],
    "2. MF (BPR/SVD)": rank_and_time(mf_scores_matrix)[0],
    "3. TF-IDF": rank_and_time(tfidf_matrix)[0],
    "4. Item-KNN": rank_and_time(itemknn_matrix)[0],
    "5. MF + TF-IDF": rank_and_time(best_mf_tf[2])[0],
    "6. Item-KNN + TF-IDF": rank_and_time(best_ik_tf[2])[0],
    "7. Item-KNN + MF + TF-IDF": rank_and_time(best_ik_mf_tf[2])[0],
    f"8. {best_name} + MMR (lambda={best_lam})": r_mmr,
}
for name, rk in variant_ranks.items():
    mw = evaluate(rk, k_values=[5, 10, 20], mask=is_warm)
    mc = evaluate(rk, k_values=[5, 10, 20], mask=~is_warm)
    row = {"Modele": name}
    for k in KS:
        row[f"NDCG@{k}_warm"] = mw.get(f"NDCG@{k}")
        row[f"NDCG@{k}_cold"] = mc.get(f"NDCG@{k}")
    row["HR@10_warm"] = mw.get("HR@10")
    row["HR@10_cold"] = mc.get("HR@10")
    row["n_warm"] = n_warm
    row["n_cold"] = n_cold
    warm_rows.append(row)
warm_df = pd.DataFrame(warm_rows).set_index("Modele")
warm_df.to_csv(OUT / "phase2b_warm_cold.csv", encoding="utf-8-sig")
log(warm_df.to_string())

# ------------------------------------------------------------------
# 11. Metadata
# ------------------------------------------------------------------
meta_out = {
    "n_eval_users": len(eval_users),
    "n_warm": n_warm,
    "n_cold": n_cold,
    "n_catalog": n_catalog,
    "seed": SEED,
    "protocol": "split temporel strict ; une cible/user ; exclusion du vu",
    "best_fusion": best_name,
    "best_fusion_weights": best_w,
    "best_mmr_lambda": best_lam,
    "weights_optimized_on": "validation (seul split disponible ; pas de test tenu a part)",
    "caveats": [
        "Les poids de fusion et lambda sont optimises sur la validation : "
        "risque de sur-ajustement a documenter (pas de jeu test independant).",
        "Cold-start hors ligne : sans onboarding (themes), TF-IDF/Item-KNN sont "
        "degeneres ; le cold-start reel repose sur TF-IDF + themes choisis par l'etudiant.",
        "Comparatif HORS LIGNE : ne remplace en aucun cas le modele de production.",
    ],
}
(OUT / "phase2b_extended_meta.json").write_text(
    json.dumps(meta_out, ensure_ascii=False, indent=2), encoding="utf-8")

log("\nTermine.")
LOG.close()
print("OK ->", OUT / "phase2b_extended_models.csv")
