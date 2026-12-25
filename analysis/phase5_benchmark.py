"""Phase 5 — Mesures operationnelles reelles (cache, latence, erreurs).

Objectifs (cahier des charges) :
- Mesurer REELLEMENT les latences P50 / P95 / P99 de l'API COMPLETE
  (et non la seule latence FAISS) ;
- Distinguer les mesures AVEC cache et SANS cache ;
- Mesurer le taux d'erreurs HTTP (dont 5xx) ;
- Mesurer la consommation memoire du service de recommandation.

Protocole :
- La base de production est COPIEE dans une base isolee : aucun test
  n'ecrit dans la base reelle (Phase 0 : tests sur base isolee).
- Les requetes sont envoyees via le client de test ASGI officiel de
  FastAPI (TestClient) : le middleware, l'authentification, l'ecriture
  SQLite et le cache sont donc tous exerces comme en production.
- Mode AVEC cache  : requetes repetees a cle identique (regime etabli) ;
- Mode SANS cache  : cache neutralise (chaque requete recalcule tout).

Sorties : analysis/phase5_benchmark_results.json
          reports/final/phase5_latency_summary.csv
          reports/final/phase5_latency.png
"""

import json
import shutil
import statistics
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deployment"))

# --- Base isolee : on copie la base de production avant tout import ---
from app.database import db as db_module  # noqa: E402

PROD_DB = db_module.DATABASE_PATH
TMP_DIR = Path(tempfile.mkdtemp(prefix="phase5_"))
ISOLATED_DB = TMP_DIR / "recommendations_isolated.db"
shutil.copy2(PROD_DB, ISOLATED_DB)
db_module.DATABASE_PATH = ISOLATED_DB
print(f"Base isolee : {ISOLATED_DB}")

# --- Import de l'application APRÈS redirection de la base ---
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app, _CACHE, get_cache_stats  # noqa: E402
from app.database.db import (  # noqa: E402
    get_connection,
    save_assignment,
    set_student_themes,
    CURRENT_EXPERIMENT_VERSION,
)
from app.services.recommender import recommender, MODEL_HYBRID  # noqa: E402
from app.security import start_session  # noqa: E402
from app.themes import THEME_CATALOG  # noqa: E402

RNG = np.random.default_rng(42)
RESULTS = {}


def pct(values, p):
    return float(np.percentile(values, p)) if len(values) else None


def describe(latencies):
    if not latencies:
        return {}
    arr = np.asarray(latencies, dtype=float)
    return {
        "n": int(arr.size),
        "mean_ms": round(float(arr.mean()), 4),
        "min_ms": round(float(arr.min()), 4),
        "p50_ms": round(pct(arr, 50), 4),
        "p95_ms": round(pct(arr, 95), 4),
        "p99_ms": round(pct(arr, 99), 4),
        "max_ms": round(float(arr.max()), 4),
    }


# =====================================================
# SELECTION DES UTILISATEURS
# =====================================================
# Warm-start : identifiants du dataset presents dans le mapping MF.
# Cold-start : comptes STU_ sans embedding MF (onboarding par themes).

warm_candidates = sorted(recommender.known_users)[:500]
warm_users = list(RNG.choice(warm_candidates, size=min(20, len(warm_candidates)),
                             replace=False))

conn = get_connection()
cold_rows = conn.execute(
    "SELECT user_id FROM users WHERE role = 'student' ORDER BY user_id LIMIT 40"
).fetchall()
conn.close()
cold_users = [r["user_id"] for r in cold_rows if r["user_id"] not in recommender.known_users]

# On force le groupe A (Hybride = chemin le plus coûteux) pour mesurer le pire cas
theme_values = list(THEME_CATALOG.keys())
for i, uid in enumerate(warm_users + cold_users):
    save_assignment(uid, "A", MODEL_HYBRID,
                    experiment_version=CURRENT_EXPERIMENT_VERSION, cohort=None)
    if uid in cold_users:
        # Cold-start : 3 themes d'onboarding -> active le chemin TF-IDF/themes.
        start = i % len(theme_values)
        picked = [theme_values[(start + k) % len(theme_values)] for k in range(3)]
        set_student_themes(uid, picked)

all_users = warm_users + cold_users
print(f"Warm users (MF) : {len(warm_users)} | Cold users (STU_) : {len(cold_users)}")

RESULTS["users"] = {
    "warm_start": len(warm_users),
    "cold_start": len(cold_users),
    "model_served": MODEL_HYBRID,
}

# Sessions (jetons Bearer) pour chaque utilisateur
tokens = {uid: start_session(uid, "student") for uid in all_users}
headers = {uid: {"Authorization": f"Bearer {tok}"} for uid, tok in tokens.items()}


# =====================================================
# 1) LATENCE DE PRODUCTION DE RECOMMANDATION (SANS HTTP, SANS ECRITURE)
# =====================================================
# Mesure directe du service : isole le cout de calcul (hors middleware et
# hors ecriture SQLite). Sert de reference face a la latence API complete.

direct_latencies = []
for uid in all_users:
    for _ in range(3):
        t0 = time.perf_counter()
        recommender.recommend_with_meta(
            user_id=uid, model_name=MODEL_HYBRID, top_k=10, lambda_param=1.0
        )
        direct_latencies.append((time.perf_counter() - t0) * 1000)

RESULTS["recommender_only_ms"] = describe(direct_latencies)


# =====================================================
# 2) MESURE EXPLICITE (chronometrage client) POUR LES DEUX MODES
# =====================================================
# Le client de test ASGI execute la pile complete (middleware + auth +
# SQLite + cache). On chronometre cote client la latence percue :
# - cache neutralise (chaque requete recalcule tout) ;
# - cache actif (regime etabli : hits).

import app.main as main_module  # noqa: E402

_real_cache_get = main_module._cache_get

client = TestClient(app, raise_server_exceptions=False)
client.__enter__()
client.get("/health")  # warm-up connexion

# Reference : cout fixe du client de test sur une route triviale (/health).
health_lat = []
for _ in range(50):
    t0 = time.perf_counter()
    client.get("/health")
    health_lat.append((time.perf_counter() - t0) * 1000)
RESULTS["client_overhead_health_ms"] = describe(health_lat)


def timed_mode(use_cache, repeats=15):
    main_module._cache_get = _real_cache_get if use_cache else (lambda key: None)
    lat, codes = [], []
    # nettoie le cache pour un etat reproductible
    with main_module._CACHE_LOCK:
        main_module._CACHE.clear()
    for _ in range(2):  # warm-up
        for uid in all_users:
            client.get(f"/recommend/{uid}?top_k=10&lambda_param=1.0",
                       headers=headers[uid])
    rowid_lo = max_event_rowid()
    for _ in range(repeats):
        for uid in all_users:
            t0 = time.perf_counter()
            r = client.get(f"/recommend/{uid}?top_k=10&lambda_param=1.0",
                           headers=headers[uid])
            lat.append((time.perf_counter() - t0) * 1000)
            codes.append(r.status_code)
    rowid_hi = max_event_rowid()
    return lat, codes, (rowid_lo, rowid_hi)


def max_event_rowid():
    conn = get_connection()
    try:
        return conn.execute(
            "SELECT COALESCE(MAX(rowid), 0) FROM events"
        ).fetchone()[0]
    finally:
        conn.close()


def server_latencies(rowid_lo, rowid_hi, pattern="/recommend/%"):
    """Latences SERVEUR (middleware) : events `api_request` de la plage."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT latency_ms FROM events
            WHERE event_type = 'api_request'
              AND endpoint LIKE ?
              AND rowid > ? AND rowid <= ?
              AND latency_ms IS NOT NULL
            """,
            (pattern, rowid_lo, rowid_hi),
        ).fetchall()
        return [r["latency_ms"] for r in rows]
    finally:
        conn.close()


no_cache_latencies, no_cache_status, ncc_bounds = timed_mode(use_cache=False)
with_cache_latencies, with_cache_status, wc_bounds = timed_mode(use_cache=True)
main_module._cache_get = _real_cache_get

RESULTS["api_client_no_cache_ms"] = describe(no_cache_latencies)
RESULTS["api_client_with_cache_ms"] = describe(with_cache_latencies)
# Latence SERVEUR (mesure du middleware, sans surcout du client de test)
RESULTS["api_no_cache_ms"] = describe(server_latencies(*ncc_bounds))
RESULTS["api_with_cache_ms"] = describe(server_latencies(*wc_bounds))


# =====================================================
# 5) TAUX D'ERREURS HTTP (dont 5xx)
# =====================================================

def error_stats(codes):
    total = len(codes)
    s5 = sum(1 for c in codes if c >= 500)
    s4 = sum(1 for c in codes if 400 <= c < 500)
    return {
        "requests": total,
        "server_errors_5xx": s5,
        "client_errors_4xx": s4,
        "server_error_rate": round(s5 / total, 6) if total else None,
    }


RESULTS["errors_no_cache"] = error_stats(no_cache_status)
RESULTS["errors_with_cache"] = error_stats(with_cache_status)


# =====================================================
# 6) CONSOMMATION MEMOIRE (service de recommandation)
# =====================================================
tracemalloc.start()
for uid in all_users:
    recommender.recommend_with_meta(
        user_id=uid, model_name=MODEL_HYBRID, top_k=10, lambda_param=1.0
    )
current, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
RESULTS["memory"] = {
    "peak_mb": round(peak / 1024 / 1024, 3),
    "current_mb": round(current / 1024 / 1024, 3),
    "note": "tracemalloc sur un lot de recommandations hybrides (mesure Python).",
}


# =====================================================
# 7) CACHE : EFFICACITE ET CORRECTION
# =====================================================
with main_module._CACHE_LOCK:
    main_module._CACHE.clear()
    main_module._CACHE_STATS.update({"hits": 0, "misses": 0, "invalidations": 0})

# Premiers appels : miss. Seconds : hits.
for uid in all_users:
    client.get(f"/recommend/{uid}?top_k=10&lambda_param=1.0", headers=headers[uid])
miss_snapshot = get_cache_stats()["misses"]
for uid in all_users:
    client.get(f"/recommend/{uid}?top_k=10&lambda_param=1.0", headers=headers[uid])
stats = get_cache_stats()
RESULTS["cache"] = {
    "entries": stats["entries"],
    "hits": stats["hits"],
    "misses": stats["misses"],
    "hit_rate": stats["hit_rate"],
    "ttl_seconds": stats["ttl_seconds"],
    "max_entries": stats["max_entries"],
    "note": "hit_rate du scenario de stress (miss initiaux puis hits).",
}

# Verification de correction : le contenu servi avec cache == sans cache
sample_uid = all_users[0]
with main_module._CACHE_LOCK:
    main_module._CACHE.clear()
r_cold = client.get(f"/recommend/{sample_uid}?top_k=10&lambda_param=1.0",
                    headers=headers[sample_uid]).json()
r_warm = client.get(f"/recommend/{sample_uid}?top_k=10&lambda_param=1.0",
                    headers=headers[sample_uid]).json()
ids_cold = [c["course_id"] for c in r_cold["recommendations"]]
ids_warm = [c["course_id"] for c in r_warm["recommendations"]]
RESULTS["cache_correctness"] = {
    "same_topk": ids_cold == ids_warm,
    "cache_hit_second_call": bool(r_warm.get("cache_hit")),
}

# Verification de l'invalidation : apres feedback, le cache user est purge
before = get_cache_stats()["entries"]
from app.main import _cache_invalidate_user  # noqa: E402
_cache_invalidate_user(sample_uid)
RESULTS["cache_invalidation"] = {
    "entries_before": before,
    "entries_after_user_invalidation": get_cache_stats()["entries"],
}


# =====================================================
# 8) FAISS (experimentation SEPAREE, non utilisee par le modele servi)
# =====================================================
faiss_bench = ROOT / "models" / "faiss" / "benchmark_flat_vs_hnsw.csv"
extras = {
    "faiss_used_by_served_model": False,
    "faiss_note": (
        "FAISS n'est PAS utilise par le modele servi (recommender.py utilise "
        "des produits matriciels NumPy). FAISS fait l'objet d'une "
        "experimentation separee (notebooks 10-12, artefacts models/faiss/)."
    ),
}
if faiss_bench.exists():
    import csv as _csv
    with faiss_bench.open(encoding="utf-8") as f:
        extras["faiss_benchmark"] = list(_csv.DictReader(f))

results = {**RESULTS, **extras}
client.__exit__(None, None, None)


# =====================================================
# SORTIES
# =====================================================
out_json = ROOT / "analysis" / "phase5_benchmark_results.json"
out_json.write_text(json.dumps(results, indent=2, ensure_ascii=False),
                    encoding="utf-8")

# CSV recapitulatif + figure
reports = ROOT / "reports" / "final"
reports.mkdir(parents=True, exist_ok=True)

import csv

rows = [
    ["mode", "n", "mean_ms", "p50_ms", "p95_ms", "p99_ms", "max_ms"],
]
for label, key in [
    ("Recommender (calcul seul, sans HTTP)", "recommender_only_ms"),
    ("Client de test /health (plancher transport)", "client_overhead_health_ms"),
    ("API serveur SANS cache (middleware)", "api_no_cache_ms"),
    ("API serveur AVEC cache (middleware)", "api_with_cache_ms"),
    ("API client SANS cache (transport inclus)", "api_client_no_cache_ms"),
    ("API client AVEC cache (transport inclus)", "api_client_with_cache_ms"),
]:
    d = results.get(key, {})
    if d:
        rows.append([
            label, d["n"], d["mean_ms"], d["p50_ms"],
            d["p95_ms"], d["p99_ms"], d["max_ms"],
        ])

csv_path = reports / "phase5_latency_summary.csv"
with csv_path.open("w", newline="", encoding="utf-8") as f:
    csv.writer(f).writerows(rows)

# Figure
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = ["Recommender\n(calcul seul)", "API SANS cache", "API AVEC cache"]
    keys = ["recommender_only_ms", "api_no_cache_ms", "api_with_cache_ms"]
    p50 = [results[k]["p50_ms"] for k in keys]
    p95 = [results[k]["p95_ms"] for k in keys]
    p99 = [results[k]["p99_ms"] for k in keys]
    x = np.arange(len(labels))
    w = 0.25
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.bar(x - w, p50, w, label="P50")
    ax.bar(x, p95, w, label="P95")
    ax.bar(x + w, p99, w, label="P99")
    ax.set_ylabel("Latence (ms)")
    ax.set_title("Phase 5 — Latence de recommandation (base isolee)")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(reports / "phase5_latency.png", dpi=140)
    print("Figure :", reports / "phase5_latency.png")
except Exception as exc:  # pragma: no cover
    print("Figure non generee :", exc)

shutil.rmtree(TMP_DIR, ignore_errors=True)

print(json.dumps(results, indent=2, ensure_ascii=False))
print("\nJSON :", out_json)
print("CSV  :", csv_path)
