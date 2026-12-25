"""Phase 2 - Etude d'ablation reproductible (sans reentrainement).

Protocole commun a tous les modeles :
  - meme split temporel (train.csv / validation.csv) ;
  - meme echantillon d'utilisateurs (MAX_EVAL_USERS, graine fixe) ;
  - meme catalogue commun (3003 cours) ;
  - exclusion des items deja vus dans le train ;
  - une seule cible pertinente par utilisateur (le "next" de validation).

Modeles / variantes compares :
  1. Popularite
  2. MF seul (BPR/SVD)
  3. TF-IDF seul
  4. MF + TF-IDF (alpha = 0.5)
  5. Item-KNN (baseline "Item-Based" legere, exigence Ch.1-3)
  6. Hybride sans theme_boost
  7. Hybride avec theme_boost
  8. Hybride sans MMR
  9. Hybride avec MMR (lambda < 1)

Metriques : Precision/Recall/NDCG @5,10,20 ; HR@K ; MRR@K ; ILD@10 ;
Coverage@10 ; Novelty@10 ; temps d'inference (ms/utilisateur).

Balayages : alpha (fusion Weighted) et lambda (MMR).

Sorties : reports/final/phase2_*.csv + figures PNG.
Lecture seule sur les artefacts ; n'ecrit que dans reports/final/.
"""

import json
import random
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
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
ALPHA = 0.5
THEME_BOOST = 0.15
MMR_POOL = 50

np.random.seed(SEED)
random.seed(SEED)
torch.manual_seed(SEED)
DEVICE = torch.device("cpu")

LOG = open(OUT / "phase2_ablation_log.txt", "w", encoding="utf-8")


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
    # matrice item-item : tous les utilisateurs du train
    u_codes_list.append(sub["user_id"].to_numpy())
    c_pos_list.append(poses)

log("Utilisateurs avec historique :", len(train_seen_pos))

# matrice item-item (cosinus) construite sur l'ensemble du train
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

# cibles de validation (exclure cibles deja vues)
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
c_bias = mf_model.course_bias.weight.detach().numpy().reshape(-1)
u_emb_n = (u_emb / (np.linalg.norm(u_emb, axis=1, keepdims=True) + 1e-9)).astype(np.float32)
c_emb_n = (c_emb / (np.linalg.norm(c_emb, axis=1, keepdims=True) + 1e-9)).astype(np.float32)
c_emb_common = c_emb_n[mf_course_idx]  # (n_catalog, dim) normalise

# disciplines par cours (themes derives du train, jamais du test)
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
history_pos_by_user = {
    u: sorted(train_seen_pos.get(u, set())) for u in eval_users
}

# Popularite
pop_matrix = np.tile(pop_scores, (len(eval_users), 1)).astype(np.float32)

# TF-IDF (profil = moyenne des vecteurs de l'historique)
tfidf_rows = []
for u in eval_users:
    h = history_pos_by_user[u]
    if not h:
        tfidf_rows.append(np.zeros(n_catalog, dtype=np.float32))
        continue
    profile = tfidf_common[h].mean(axis=0)
    tfidf_rows.append(np.asarray(profile @ tfidf_common.T).ravel().astype(np.float32))
tfidf_matrix = np.vstack(tfidf_rows)

# MF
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

# Item-KNN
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


mf_norm = minmax_rows(mf_scores_matrix)
tfidf_norm = minmax_rows(tfidf_matrix)
fused = (ALPHA * mf_norm + (1 - ALPHA) * tfidf_norm).astype(np.float32)

# masque de themes par utilisateur (top-5 disciplines de l'historique train)
theme_mask = np.zeros((len(eval_users), n_catalog), dtype=bool)
for i, u in enumerate(eval_users):
    disc_count = {}
    for p in history_pos_by_user[u]:
        c = common_courses[p]
        for d in course_disciplines.get(c, ()):
            disc_count[d] = disc_count.get(d, 0) + 1
    themes = {d for d, _ in sorted(disc_count.items(), key=lambda kv: -kv[1])[:5]}
    if not themes:
        continue
    for j, c in enumerate(common_courses):
        if course_disciplines.get(c, set()) & themes:
            theme_mask[i, j] = True
log("Utilisateurs avec au moins un theme :", int(theme_mask.any(axis=1).sum()))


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
# 6. Metriques
# ------------------------------------------------------------------
def evaluate(rankings, k_values=KS):
    """rankings : (n_users, K_max) positions ; calcule les metriques."""
    n = len(eval_users)
    out = {}
    for k in k_values:
        rk = rankings[:, :k]
        hit = (rk == targets[:, None])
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


def ild_at_k(rankings, k=10, emb=c_emb_common):
    sims = emb @ emb.T
    vals = []
    for r in rankings[:, :k]:
        sub = sims[np.ix_(r, r)]
        iu = np.triu_indices(k, k=1)
        vals.append(float(np.mean(1 - sub[iu])))
    return round(float(np.mean(vals)), 6)


def coverage_at_k(rankings, k=10):
    used = np.unique(rankings[:, :k])
    return round(len(used) / n_catalog, 6)


def novelty_at_k(rankings, k=10):
    p = np.clip(pop_scores / total_train, 1e-12, None)
    self_info = -np.log2(p)
    vals = []
    for r in rankings[:, :k]:
        vals.append(float(np.mean(self_info[r])))
    return round(float(np.mean(vals)), 6)


def full_metrics(rankings, elapsed=None):
    m = evaluate(rankings)
    m["ILD@10"] = ild_at_k(rankings, 10)
    m["Coverage@10"] = coverage_at_k(rankings, 10)
    m["Novelty@10"] = novelty_at_k(rankings, 10)
    if elapsed is not None:
        m["Temps_inference_ms_par_user"] = round(elapsed * 1000.0 / len(eval_users), 4)
    return m


def rank_and_time(score_matrix):
    t0 = time.perf_counter()
    r = topk_positions(mask_seen_scores(score_matrix))
    return r, time.perf_counter() - t0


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
# 8. Table principale
# ------------------------------------------------------------------
log("\n=== Table principale ===")
results = {}

r, t = rank_and_time(pop_matrix)
results["Popularite"] = full_metrics(r, t)

r, t = rank_and_time(mf_scores_matrix)
results["MF (BPR/SVD)"] = full_metrics(r, t)

r, t = rank_and_time(tfidf_matrix)
results["TF-IDF"] = full_metrics(r, t)

r, t = rank_and_time(itemknn_matrix)
results["Item-KNN"] = full_metrics(r, t)

r, t = rank_and_time(fused)
results["Hybride MF+TFIDF (sans boost, sans MMR)"] = full_metrics(r, t)

boosted = fused * (1.0 + THEME_BOOST * theme_mask).astype(np.float32)
r, t = rank_and_time(boosted)
results["Hybride + theme_boost"] = full_metrics(r, t)

t0 = time.perf_counter()
r_mmr = mmr_rerank(fused, 0.5)
t_mmr = time.perf_counter() - t0
results["Hybride + MMR (lambda=0.5)"] = full_metrics(r_mmr, t_mmr)

t0 = time.perf_counter()
r_full = mmr_rerank(boosted, 0.5)
t_full = time.perf_counter() - t0
results["Hybride complet (boost + MMR)"] = full_metrics(r_full, t_full)

df = pd.DataFrame(results).T
cols_order = (
    [f"Precision@{k}" for k in KS] +
    [f"Recall@{k}" for k in KS] +
    [f"NDCG@{k}" for k in KS] +
    [f"HR@{k}" for k in KS] +
    [f"MRR@{k}" for k in KS] +
    ["ILD@10", "Coverage@10", "Novelty@10", "Temps_inference_ms_par_user"]
)
df = df[cols_order]
df.index.name = "Modele"
df.to_csv(OUT / "phase2_ablation_models.csv", encoding="utf-8-sig")
log(df.to_string())

# ------------------------------------------------------------------
# 9. Balayage alpha
# ------------------------------------------------------------------
log("\n=== Balayage alpha ===")
alpha_rows = []
for a in np.round(np.arange(0.0, 1.01, 0.1), 2):
    fm = (a * mf_norm + (1 - a) * tfidf_norm).astype(np.float32)
    r, t = rank_and_time(fm)
    m = evaluate(r)
    m["ILD@10"] = ild_at_k(r, 10)
    m["Coverage@10"] = coverage_at_k(r, 10)
    alpha_rows.append({"alpha": float(a), **m})
alpha_df = pd.DataFrame(alpha_rows)
alpha_df.to_csv(OUT / "phase2_alpha_sensitivity.csv", index=False, encoding="utf-8-sig")
log(alpha_df.to_string(index=False))
best_alpha = alpha_df.loc[alpha_df["NDCG@10"].idxmax(), "alpha"]
log("Meilleur alpha (NDCG@10) :", best_alpha)

# ------------------------------------------------------------------
# 10. Balayage lambda (MMR)
# ------------------------------------------------------------------
log("\n=== Balayage lambda ===")
lambda_rows = []
for lam in np.round(np.arange(0.0, 1.01, 0.2), 2):
    t0 = time.perf_counter()
    r = mmr_rerank(fused, float(lam))
    t = time.perf_counter() - t0
    m = evaluate(r)
    m["ILD@10"] = ild_at_k(r, 10)
    m["Coverage@10"] = coverage_at_k(r, 10)
    m["Temps_inference_ms_par_user"] = round(t * 1000.0 / len(eval_users), 4)
    lambda_rows.append({"lambda": float(lam), **m})
lambda_df = pd.DataFrame(lambda_rows)
lambda_df.to_csv(OUT / "phase2_lambda_sensitivity.csv", index=False, encoding="utf-8-sig")
log(lambda_df.to_string(index=False))

# ------------------------------------------------------------------
# 11. Figures
# ------------------------------------------------------------------
plt.figure(figsize=(10, 5))
sub = df["NDCG@10"].sort_values(ascending=True)
plt.barh(sub.index, sub.values, color="#2b6cb0")
plt.xlabel("NDCG@10")
plt.title("Phase 2 - Comparaison des modeles (NDCG@10)")
plt.tight_layout()
plt.savefig(OUT / "phase2_ndcg10_models.png", dpi=130)
plt.close()

plt.figure(figsize=(8, 5))
plt.plot(alpha_df["alpha"], alpha_df["NDCG@10"], marker="o", label="NDCG@10")
plt.plot(alpha_df["alpha"], alpha_df["ILD@10"], marker="s", label="ILD@10")
plt.xlabel("alpha (poids MF)")
plt.title("Phase 2 - Sensibilite a alpha")
plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()
plt.savefig(OUT / "phase2_alpha_sensitivity.png", dpi=130)
plt.close()

plt.figure(figsize=(8, 5))
plt.plot(lambda_df["lambda"], lambda_df["NDCG@10"], marker="o", label="NDCG@10")
plt.plot(lambda_df["lambda"], lambda_df["ILD@10"], marker="s", label="ILD@10")
plt.xlabel("lambda (1=pertinence, 0=diversite)")
plt.title("Phase 2 - Sensibilite a lambda (MMR)")
plt.legend()
plt.grid(alpha=0.3)
plt.tight_layout()
plt.savefig(OUT / "phase2_lambda_sensitivity.png", dpi=130)
plt.close()

meta_out = {
    "n_eval_users": len(eval_users),
    "n_catalog": n_catalog,
    "best_alpha_ndcg10": float(best_alpha),
    "alpha": ALPHA,
    "theme_boost": THEME_BOOST,
    "note": "Protocole commun ; theme_boost/MMR evalues hors ligne ; "
            "les themes sont derives de l'historique TRAIN (aucune fuite du test).",
}
(OUT / "phase2_ablation_meta.json").write_text(
    json.dumps(meta_out, ensure_ascii=False, indent=2), encoding="utf-8"
)
log("\nTermine.")
LOG.close()
print("OK ->", OUT)
