"""Isolated temporal experiments. Never imports the application or a database.

Inputs: historical CSV/NPZ files and existing checkpoints, opened read-only.
All outputs must live under experiments/. Production activation is not supported.
"""
import argparse
import ast
import gc
import hashlib
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import scipy.sparse as sp
import torch
from sklearn.decomposition import TruncatedSVD
from sklearn.preprocessing import normalize
from torch import nn
from torch.nn import functional as F

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
MODELS = ROOT / "models"
SEED = 42


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_files():
    return ([DATA / name for name in ["train.csv", "validation.csv", "test.csv",
                                     "course_tfidf.npz", "course_mapping_hybrid.csv"]]
            + [MODELS / name for name in ["matrix_factorization.pth", "ncf_model.pth",
                                         "two_tower_model.pth", "two_tower_hybrid.pth"]])


def fingerprint():
    return {str(p.relative_to(ROOT)): {"bytes": p.stat().st_size, "sha256": sha256(p)}
            for p in source_files()}


def legacy_classes():
    """Load class definitions only, never execute notebook data/export cells."""
    book = json.loads((ROOT / "notebooks/17_comparaison_modeles.ipynb").read_text(encoding="utf-8"))
    namespace = {"nn": nn, "torch": torch, "F": F}
    for cell in book["cells"]:
        if cell["cell_type"] != "code":
            continue
        try:
            tree = ast.parse("".join(cell["source"]))
        except SyntaxError:
            continue
        nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        if nodes:
            exec(compile(ast.Module(body=nodes, type_ignores=[]), "legacy_classes", "exec"), namespace)
    return namespace


class ResidualTwoTower(nn.Module):
    """Independent towers, residual IDs, optional catalogue text, scaled cosine."""
    def __init__(self, users, courses, features=None, dim=64):
        super().__init__()
        self.user = nn.Embedding(users, dim, sparse=True)
        self.course = nn.Embedding(courses, dim)
        self.user_tower = nn.Sequential(nn.Linear(dim, dim, bias=False), nn.Tanh(),
                                        nn.Linear(dim, dim, bias=False))
        self.course_tower = nn.Sequential(nn.Linear(dim, dim, bias=False), nn.Tanh(),
                                          nn.Linear(dim, dim, bias=False))
        nn.init.normal_(self.user.weight, std=0.1)
        nn.init.normal_(self.course.weight, std=0.1)
        for tower in [self.user_tower, self.course_tower]:
            for layer in tower:
                if isinstance(layer, nn.Linear):
                    nn.init.normal_(layer.weight, std=0.02)
        self.text_projection = None
        if features is not None:
            self.register_buffer("features", torch.as_tensor(features, dtype=torch.float32))
            self.text_projection = nn.Linear(features.shape[1], dim, bias=False)
            nn.init.normal_(self.text_projection.weight, std=0.02)

    def encode_users(self, ids):
        base = self.user(ids)
        return F.normalize(base + self.user_tower(base), dim=-1)

    def encode_courses(self, ids):
        base = self.course(ids)
        result = base + self.course_tower(base)
        if self.text_projection is not None:
            result = result + self.text_projection(self.features[ids])
        return F.normalize(result, dim=-1)


class TemporalNCF(nn.Module):
    def __init__(self, users, courses, dim=32):
        super().__init__()
        self.user_gmf = nn.Embedding(users, dim, sparse=True)
        self.course_gmf = nn.Embedding(courses, dim)
        self.user_mlp = nn.Embedding(users, dim, sparse=True)
        self.course_mlp = nn.Embedding(courses, dim)
        self.mlp = nn.Sequential(nn.Linear(dim * 2, 128), nn.ReLU(), nn.Dropout(0.2),
                                 nn.Linear(128, 64), nn.ReLU(), nn.Dropout(0.2),
                                 nn.Linear(64, 32), nn.ReLU())
        self.output = nn.Linear(dim + 32, 1)

    def forward(self, users, courses):
        gmf = self.user_gmf(users) * self.course_gmf(courses)
        mlp = self.mlp(torch.cat([self.user_mlp(users), self.course_mlp(courses)], dim=-1))
        return self.output(torch.cat([gmf, mlp], dim=-1)).squeeze(-1)


class Data:
    def __init__(self, out):
        self.out = out
        self.maps = json.loads((out / "mappings.json").read_text(encoding="utf-8"))
        self.users = self.maps["users"]
        self.courses = self.maps["courses"]
        self.nu, self.nc = len(self.users), len(self.courses)
        self.um = {u: i for i, u in enumerate(self.users)}
        self.cm = {c: i for i, c in enumerate(self.courses)}
        self.train_u = np.load(out / "train_u.npy", mmap_mode="r")
        self.train_c = np.load(out / "train_c.npy", mmap_mode="r")
        self.history = sp.load_npz(out / "train_history.npz").tocsr()
        self.features = np.load(out / "content_svd.npy")
        self.tfidf = sp.load_npz(out / "aligned_tfidf.npz").tocsr()
        self.val = pd.read_csv(out / "validation_cohort.csv")
        self.pop = np.bincount(self.train_c, minlength=self.nc).astype(np.float32)


def prepare(out):
    log("Recording immutable input fingerprints; no database access")
    write_json(out / "input_manifest.json", fingerprint())
    mapping = pd.read_csv(DATA / "course_mapping_hybrid.csv", dtype={"course_id": str})
    assert mapping.course_id.is_unique and mapping.idx.is_unique
    assert set(mapping.idx) == set(range(len(mapping)))
    courses = sorted(mapping.course_id.tolist())
    cm = {c: i for i, c in enumerate(courses)}
    user_ids = set()
    for chunk in pd.read_csv(DATA / "train.csv", usecols=["user_id"], chunksize=500000):
        user_ids.update(chunk.user_id)
    users = sorted(user_ids)
    um = {u: i for i, u in enumerate(users)}
    write_json(out / "mappings.json", {"users": users, "courses": courses})
    us, cs = [], []
    latest_train = np.full(len(users), np.iinfo(np.int64).min, dtype=np.int64)
    n_input, unknown = 0, 0
    for chunk in pd.read_csv(DATA / "train.csv", chunksize=500000):
        u = chunk.user_id.map(um).to_numpy(np.int32)
        c = chunk.course_id.map(cm)
        dates = pd.to_datetime(chunk.enroll_time, errors="raise").astype("int64").to_numpy()
        np.maximum.at(latest_train, u, dates)
        ok = c.notna().to_numpy()
        n_input += len(chunk)
        unknown += int((~ok).sum())
        us.append(u[ok])
        cs.append(c[ok].to_numpy(np.int32))
    u, c = np.concatenate(us), np.concatenate(cs)
    del us, cs
    hist = sp.csr_matrix((np.ones(len(u), dtype=np.uint8), (u, c)), shape=(len(users), len(courses)))
    assert hist.nnz == len(u), "Duplicate train interactions; stop instead of silently changing the data"
    assert hist.getnnz(axis=1).max() < len(courses), "Some users have no negative candidates"
    np.save(out / "train_u.npy", u)
    np.save(out / "train_c.npy", c)
    sp.save_npz(out / "train_history.npz", hist)
    val = pd.read_csv(DATA / "validation.csv")
    assert val.user_id.is_unique
    val["u"] = val.user_id.map(um)
    val["c"] = val.course_id.map(cm)
    known = val.u.notna() & val.c.notna()
    valid = val.loc[known].copy()
    vu, vc = valid.u.to_numpy(np.int64), valid.c.to_numpy(np.int64)
    assert not np.asarray(hist[vu, vc]).any(), "Validation overlaps train"
    val_dates = pd.to_datetime(valid.enroll_time).astype("int64").to_numpy()
    assert np.all(latest_train[vu] <= val_dates), "Chronological order violation"
    cohort = valid.sample(min(10000, len(valid)), random_state=SEED)
    cohort[["user_id", "course_id", "u", "c"]].astype({"u": int, "c": int}).to_csv(out / "validation_cohort.csv", index=False)
    np.save(out / "latest_train_timestamp.npy", latest_train)
    text = sp.load_npz(DATA / "course_tfidf.npz").tocsr().astype(np.float32)
    assert len(mapping) == text.shape[0] and np.isfinite(text.data).all()
    by_id = mapping.set_index("course_id").idx.to_dict()
    aligned = text[[by_id[cid] for cid in courses]]
    sp.save_npz(out / "aligned_tfidf.npz", aligned)
    svd = TruncatedSVD(n_components=128, random_state=SEED)
    reduced = normalize(svd.fit_transform(aligned)).astype(np.float32)
    np.save(out / "content_svd.npy", reduced)
    np.save(out / "svd_components.npy", svd.components_)
    audit = dict(train_rows=n_input, training_rows_used=len(u), unknown_train_courses=unknown,
                 users=len(users), courses=len(courses), validation_rows=len(val),
                 validation_unknown=int((~known).sum()), validation_cohort=len(cohort),
                 validation_target_already_seen=0, train_validation_order_verified=True,
                 svd_explained_variance=float(svd.explained_variance_ratio_.sum()),
                 limitations=["Original full-dataset k-core filtering is retained, not a strict cold-start evaluation.",
                              "Per-user temporal split, not a global time cutoff; equal timestamps are allowed.",
                              "Existing catalogue TF-IDF is reused (transductive content), with identical alignment for all baselines.",
                              "Only train interactions are used for training and negative rejection; test outcomes are not used for tuning."])
    write_json(out / "data_audit.json", audit)
    log(f"Prepared {len(u):,} train pairs, {len(users):,} users, {len(courses)} courses")


def geometry(vectors):
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1)
    assert np.isfinite(vectors).all() and (norms > 0).all()
    z = vectors / norms[:, None]
    rng = np.random.default_rng(SEED)
    a = rng.integers(len(z), size=20000)
    b = (a + rng.integers(1, len(z), size=len(a))) % len(z)
    cos = np.sum(z[a] * z[b], axis=1)
    singular = np.linalg.svd(z - z.mean(axis=0), compute_uv=False)
    energy = singular ** 2
    energy /= max(energy.sum(), 1e-12)
    return dict(pair_cosine_median=float(np.median(cos)), pair_cosine_p95=float(np.quantile(cos, .95)),
                mean_dimension_std=float(z.std(axis=0).mean()),
                effective_rank=float(np.exp(-np.sum(energy * np.log(energy + 1e-12)))))


@torch.no_grad()
def rank_metrics(score_fn, cohort, history, tfidf, device, batch=128):
    rankings = []
    durations = []
    for start in range(0, len(cohort), batch):
        us = cohort.u.to_numpy(np.int64)[start:start + batch]
        t0 = time.perf_counter()
        scores = score_fn(us)
        if not isinstance(scores, torch.Tensor):
            scores = torch.as_tensor(np.asarray(scores), device=device)
        assert torch.isfinite(scores).all(), "Nonfinite model scores"
        seen = history[us].tocoo()
        scores[torch.as_tensor(seen.row, device=scores.device), torch.as_tensor(seen.col, device=scores.device)] = -torch.inf
        top = scores.topk(10, dim=1).indices.cpu().numpy()
        durations.append((time.perf_counter() - t0) / len(us) * 1000)
        rankings.append(top)
    recs = np.vstack(rankings)
    hits = recs == cohort.c.to_numpy(np.int64)[:, None]
    found = hits.any(axis=1)
    ndcg = found / np.log2(hits.argmax(axis=1) + 2)
    # ILD uses the same lexical representation for every model, not each model's own space.
    text = normalize(tfidf).tocsr()
    diversity = []
    for row in recs:
        similarity = (text[row] @ text[row].T).toarray()
        diversity.append(float(1 - similarity[np.triu_indices(10, 1)].mean()))
    result = {"users": len(recs), "precision@10": float(found.mean() / 10),
              "recall@10": float(found.mean()), "ndcg@10": float(ndcg.mean()),
              "coverage": float(len(np.unique(recs)) / history.shape[1]),
              "ild_tfidf": float(np.mean(diversity)),
              "batch_amortized_ms_median": float(np.median(durations))}
    return result, recs, ndcg


def get_scorer(model, data, device, kind):
    model.eval()
    if kind == "ncf":
        @torch.no_grad()
        def score(users):
            u = torch.tensor(users, device=device)
            c = torch.arange(data.nc, device=device)
            # Limit memory while scoring the complete, identical candidate catalogue.
            return torch.stack([model(one.expand(data.nc), c) for one in u])
        return score
    with torch.no_grad():
        vectors = model.encode_courses(torch.arange(data.nc, device=device))
    def score(users):
        return model.encode_users(torch.tensor(users, device=device)) @ vectors.T
    return score


def diagnostics(out, data, device):
    classes = legacy_classes()
    report = {}
    for name, file, cls in [("legacy_two_tower", "two_tower_model.pth", "TwoTower"),
                            ("legacy_hybrid", "two_tower_hybrid.pth", "HybridTwoTower")]:
        ck = torch.load(MODELS / file, map_location="cpu", weights_only=False)
        args = [len(ck["user_to_idx"]), len(ck["course_to_idx"])]
        if cls == "HybridTwoTower":
            args.append(ck["num_features"])
        model = classes[cls](*args).to(device)
        model.load_state_dict(ck["model_state_dict"])
        model.eval()
        course_ids = torch.tensor([ck["course_to_idx"][c] for c in data.courses], device=device)
        with torch.no_grad():
            if cls == "HybridTwoTower":
                x = torch.as_tensor(data.tfidf.toarray(), device=device)
                vectors = model.encode_courses(course_ids, x)
            else:
                vectors = model.encode_course(course_ids)
            report[name] = geometry(vectors.cpu().numpy())
            def score(users):
                indices = torch.tensor([ck["user_to_idx"][data.users[u]] for u in users], device=device)
                user_v = model.encode_users(indices) if cls == "HybridTwoTower" else model.encode_user(indices)
                return user_v @ vectors.T
            metrics, recs, ndcg = rank_metrics(score, data.val, data.history, data.tfidf, device)
            report[name]["validation"] = metrics
        log(f"{name}: {report[name]}")
        del model, ck, vectors
        gc.collect()
    report["ncf_protocol"] = "Legacy NCF checkpoint excluded from fair comparison: trained on filtered full dataset with random split. Retraining starts from scratch on train.csv."
    write_json(out / "legacy_diagnostics.json", report)


def sample_negatives(history, users, count, rng):
    repeated = np.repeat(users, count)
    negatives = rng.integers(history.shape[1], size=len(repeated), dtype=np.int32)
    for _ in range(1000):
        seen = np.asarray(history[repeated, negatives]).ravel().astype(bool)
        if not seen.any():
            return negatives.reshape(len(users), count)
        negatives[seen] = rng.integers(history.shape[1], size=int(seen.sum()), dtype=np.int32)
    raise RuntimeError("No unseen negative sampled")


def train(out, data, device, kind, epochs, batch_size):
    path = out / f"{kind}_best.pt"
    if path.exists():
        log(f"{kind}: existing frozen candidate retained")
        return
    torch.manual_seed(SEED)
    rng = np.random.default_rng(SEED)
    if kind == "ncf":
        model = TemporalNCF(data.nu, data.nc).to(device)
        sparse = [model.user_gmf.weight, model.user_mlp.weight]
    else:
        model = ResidualTwoTower(data.nu, data.nc, data.features if kind == "hybrid" else None).to(device)
        sparse = [model.user.weight]
    sparse_ids = {id(p) for p in sparse}
    dense = [p for p in model.parameters() if id(p) not in sparse_ids]
    optimizers = [torch.optim.SparseAdam(sparse, lr=.003), torch.optim.Adam(dense, lr=.001)]
    tune = data.val.iloc[:2000]
    history, best, stale = [], -1., 0
    temperature = .1
    for epoch in range(1, epochs + 1):
        model.train()
        t0, losses, batches = time.perf_counter(), 0., 0
        permutation = rng.permutation(len(data.train_u))
        for start in range(0, len(permutation), batch_size):
            indices = permutation[start:start + batch_size]
            us = np.asarray(data.train_u[indices])
            positive = np.asarray(data.train_c[indices])
            negative = sample_negatives(data.history, us, 1 if kind == "ncf" else 4, rng)
            u = torch.tensor(us, dtype=torch.long, device=device)
            pos = torch.tensor(positive, dtype=torch.long, device=device)
            neg = torch.tensor(negative, dtype=torch.long, device=device)
            for opt in optimizers:
                opt.zero_grad(set_to_none=True)
            if kind == "ncf":
                p = model(u, pos)
                n = model(u, neg[:, 0])
                loss = (F.softplus(-p).mean() + F.softplus(n).mean()) / 2
            else:
                uv = model.encode_users(u)
                candidates = torch.cat([pos[:, None], neg], dim=1)
                cv = model.encode_courses(candidates)
                scores = torch.einsum("bd,bkd->bk", uv, cv) / temperature
                loss = F.cross_entropy(scores, torch.zeros(len(u), dtype=torch.long, device=device))
            assert torch.isfinite(loss)
            loss.backward()
            if batches == 0 and epoch == 1:
                gradients = {}
                for name, parameter in model.named_parameters():
                    grad = parameter.grad
                    assert grad is not None, f"No gradient: {name}"
                    values = grad.coalesce().values() if grad.is_sparse else grad
                    assert torch.isfinite(values).all(), name
                    gradients[name] = float(values.norm())
                    assert gradients[name] > 0, f"Zero gradient: {name}"
                write_json(out / f"{kind}_gradients.json", gradients)
            torch.nn.utils.clip_grad_norm_(dense, 5.)
            for opt in optimizers:
                opt.step()
            losses += float(loss.detach())
            batches += 1
            if batches % 200 == 0:
                log(f"{kind} epoch {epoch}/{epochs}, batch {batches}, loss {losses/batches:.4f}, elapsed {(time.perf_counter()-t0)/60:.1f} min")
        metrics, _, _ = rank_metrics(get_scorer(model, data, device, kind), tune, data.history, data.tfidf, device)
        row = dict(epoch=epoch, loss=losses / batches, seconds=time.perf_counter()-t0, **metrics)
        if kind != "ncf":
            with torch.no_grad():
                row["geometry"] = geometry(model.encode_courses(torch.arange(data.nc, device=device)).cpu().numpy())
        history.append(row)
        write_json(out / f"{kind}_training.json", history)
        log(f"{kind} epoch {epoch}: {row}")
        if metrics["ndcg@10"] > best:
            best, stale = metrics["ndcg@10"], 0
            torch.save(dict(kind=kind, epoch=epoch, state_dict={k: v.detach().cpu() for k, v in model.state_dict().items()},
                            validation=metrics, temperature=temperature if kind != "ncf" else None,
                            train_only=True, seed=SEED), out / f"{kind}_candidate.pt")
        else:
            stale += 1
        if stale >= 2:
            break
    (out / f"{kind}_candidate.pt").replace(path)
    del model, optimizers
    gc.collect()
    if device.type == "cuda":
        torch.cuda.empty_cache()


def load_candidate(out, data, device, kind):
    ck = torch.load(out / f"{kind}_best.pt", map_location="cpu", weights_only=False)
    model = (TemporalNCF(data.nu, data.nc) if kind == "ncf" else
             ResidualTwoTower(data.nu, data.nc, data.features if kind == "hybrid" else None)).to(device)
    model.load_state_dict(ck["state_dict"])
    return model.eval(), ck


def evaluate(out, data, device):
    # Freeze model choices BEFORE opening test targets for evaluation.
    choices = {k: sha256(out / f"{k}_best.pt") for k in ["two_tower", "hybrid", "ncf"]}
    write_json(out / "frozen_selection.json", dict(checkpoints=choices, selection="Best validation nDCG@10 on 2000 fixed users; no test tuning"))
    test = pd.read_csv(DATA / "test.csv")
    val = pd.read_csv(DATA / "validation.csv")
    test["u"], test["c"] = test.user_id.map(data.um), test.course_id.map(data.cm)
    eligible = test.u.notna() & test.c.notna()
    selected = test.loc[eligible].sample(min(10000, int(eligible.sum())), random_state=SEED)
    selected = selected.astype({"u": int, "c": int})
    assert test.user_id.is_unique and val.user_id.is_unique
    vu, vc = val.user_id.map(data.um), val.course_id.map(data.cm)
    known = vu.notna() & vc.notna()
    val_history = sp.csr_matrix((np.ones(int(known.sum()), dtype=np.uint8),
                                (vu[known].astype(int), vc[known].astype(int))), shape=data.history.shape)
    test_seen = (data.history + val_history).tocsr()
    assert not np.asarray(test_seen[selected.u.to_numpy(), selected.c.to_numpy()]).any()
    val_dates = val.set_index("user_id").enroll_time
    assert (pd.to_datetime(selected.enroll_time).to_numpy() >=
            pd.to_datetime(selected.user_id.map(val_dates)).to_numpy()).all()
    selected[["user_id", "course_id", "u", "c"]].to_csv(out / "test_cohort.csv", index=False)
    write_json(out / "test_protocol.json", dict(rows=len(test), unknown_targets=int((~eligible).sum()),
               evaluated=len(selected), seen_exclusions="train + validation", profile="frozen train-only profiles/weights",
               test_not_used_for_selection=True))
    reports = []
    distributions = {}
    classes = legacy_classes()
    ck = torch.load(MODELS / "matrix_factorization.pth", map_location="cpu", weights_only=False)
    mf = classes["MatrixFactorization"](len(ck["user_to_idx"]), len(ck["course_to_idx"])).to(device)
    mf.load_state_dict(ck["model_state_dict"])
    mf.eval()
    ci = torch.tensor([ck["course_to_idx"][c] for c in data.courses], device=device)
    ui = np.array([ck["user_to_idx"][u] for u in data.users])

    def mf_score(users):
        idx = torch.as_tensor(ui[users], device=device)
        return mf.user_embedding(idx) @ mf.course_embedding(ci).T + mf.course_bias(ci).reshape(1, -1)

    text = normalize(data.tfidf).tocsr()
    def text_score(users):
        profiles = normalize(data.history[users] @ text)
        return (profiles @ text.T).toarray()

    def fusion_score(users):
        a = mf_score(users)
        b = torch.as_tensor(text_score(users), device=device)
        def scale(x):
            return (x - x.min(1, keepdim=True).values) / (x.max(1, keepdim=True).values - x.min(1, keepdim=True).values).clamp_min(1e-12)
        return .5 * scale(a) + .5 * scale(b)

    scorers = {"popularity": lambda us: np.broadcast_to(data.pop, (len(us), data.nc)).copy(),
               "tfidf": text_score, "mf": mf_score, "mf_tfidf_0.5": fusion_score}
    for split, cohort, seen in [("validation", data.val, data.history), ("test", selected, test_seen)]:
        for name, score in scorers.items():
            metrics, recs, ndcg = rank_metrics(score, cohort, seen, text, device)
            reports.append(dict(split=split, model=name, **metrics))
            distributions[(split, name)] = ndcg
            np.save(out / f"{split}_{name}_rankings.npy", recs)
            log(f"{split} {name}: {metrics}")
        for kind in ["two_tower", "hybrid", "ncf"]:
            model, candidate = load_candidate(out, data, device, kind)
            metrics, recs, ndcg = rank_metrics(get_scorer(model, data, device, kind), cohort, seen, text, device)
            reports.append(dict(split=split, model=kind, epoch=candidate["epoch"], **metrics))
            distributions[(split, kind)] = ndcg
            np.save(out / f"{split}_{kind}_rankings.npy", recs)
            if split == "validation" and kind != "ncf":
                with torch.no_grad():
                    vectors = model.encode_courses(torch.arange(data.nc, device=device)).cpu().numpy()
                np.save(out / f"{kind}_course_embeddings.npy", vectors)
                write_json(out / f"{kind}_geometry.json", geometry(vectors))
                import faiss
                index = faiss.IndexFlatIP(vectors.shape[1])
                index.add(vectors)
                faiss.write_index(index, str(out / f"{kind}.faiss"))
            log(f"{split} {kind}: {metrics}")
            pd.DataFrame(reports).to_csv(out / "comparison.csv", index=False)
            del model
            gc.collect()
    # Paired uncertainty, not a second model-selection round on the test set.
    rng = np.random.default_rng(SEED)
    intervals = {}
    baseline = max([r for r in reports if r["split"] == "validation" and r["model"] in scorers], key=lambda r: r["ndcg@10"])["model"]
    for kind in ["two_tower", "hybrid", "ncf"]:
        delta = distributions[("test", kind)] - distributions[("test", baseline)]
        bootstrap = np.array([delta[rng.integers(len(delta), size=len(delta))].mean() for _ in range(1000)])
        intervals[kind] = dict(baseline=baseline, ndcg_delta=float(delta.mean()),
                               ci95=np.quantile(bootstrap, [.025, .975]).tolist())
    write_json(out / "paired_test_intervals.json", intervals)
    assert fingerprint() == json.loads((out / "input_manifest.json").read_text(encoding="utf-8")), "An input changed during the experiment"
    write_json(out / "completion.json", dict(status="complete", inputs_unchanged=True,
               database_accessed=False, production_models_replaced=False,
               integration="Not activated: new application users absent from historical ID mappings require a validated fallback."))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="experiments/temporal_20261231")
    parser.add_argument("--stage", choices=["prepare", "diagnose", "train", "evaluate", "all"], default="all")
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=4096)
    parser.add_argument("--models", nargs="+", default=["two_tower", "hybrid", "ncf"], choices=["two_tower", "hybrid", "ncf"])
    args = parser.parse_args()
    out = (ROOT / args.output).resolve()
    assert out.is_relative_to(ROOT / "experiments") and out != ROOT / "experiments", "Output must be an isolated experiments subdirectory"
    out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(4)
    torch.manual_seed(SEED)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    log(f"Device {device}: {torch.cuda.get_device_name(0) if device.type == 'cuda' else 'CPU'}")
    if args.stage in ["all", "prepare"]:
        if not (out / "data_audit.json").exists():
            prepare(out)
    if args.stage == "prepare":
        return
    assert fingerprint() == json.loads((out / "input_manifest.json").read_text(encoding="utf-8")), "Inputs changed since preparation"
    data = Data(out)
    if args.stage in ["all", "diagnose"]:
        diagnostics(out, data, device)
    if args.stage in ["all", "train"]:
        write_json(out / "run_config.json", dict(epochs=args.epochs, batch_size=args.batch_size, seed=SEED,
                   device=str(device), gpu=torch.cuda.get_device_name(0) if device.type == "cuda" else None,
                   torch=torch.__version__, tuning_users=2000, evaluation_users=10000,
                   selection="validation nDCG@10, patience 2", test_used_for_tuning=False))
        for kind in args.models:
            train(out, data, device, kind, args.epochs, args.batch_size)
    if args.stage in ["all", "evaluate"]:
        evaluate(out, data, device)


if __name__ == "__main__":
    main()
