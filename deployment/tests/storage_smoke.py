"""Run only against a disposable test database."""
import os
import secrets
from fastapi.testclient import TestClient

os.environ.pop("MOOCCUBEX_DATABASE_URL", None)
url = os.environ.get("MOOCCUBEX_TEST_DATABASE_URL")
if url:
    from urllib.parse import urlsplit
    if urlsplit(url).hostname != "127.0.0.1" or urlsplit(url).query:
        raise RuntimeError("Use an isolated local server")
    os.environ["MOOCCUBEX_DATABASE_URL"] = url
if not url:
    import tempfile
    temp = tempfile.TemporaryDirectory()
    os.environ["MOOCCUBEX_DB_PATH"] = temp.name + "/smoke.db"
os.environ["MOOCCUBEX_CATALOG_ONLY"] = "1"
os.environ["MOOCCUBEX_ADMIN_PASSWORD"] = secrets.token_urlsafe(24)
from app.main import app
from app.database.db import init_db

client = TestClient(app)
student = "test" + secrets.token_hex(5)
password = secrets.token_urlsafe(16)
response = client.post("/auth/register", json=dict(
    user_id=student, password=password, email=student+"@example.org",
    first_name="Test", last_name="Example", consent=True))
assert response.status_code == 200, response.text
init_db()
for user, pwd in [(student, password), ("admin", os.environ["MOOCCUBEX_ADMIN_PASSWORD"])]:
    response = client.post("/auth/login", json=dict(user_id=user, password=pwd))
    assert response.status_code == 200, response.text
    client.headers["Authorization"] = "Bearer " + response.json()["token"]
    if user == student:
        response = client.get("/recommend/" + student)
        assert response.status_code == 200, response.text
        import time
        import numpy as np
        from app.main import _cache_invalidate_user
        for mode in ("miss","hit"):
            latency=[]
            for _ in range(25):
                if mode=="miss":
                    _cache_invalidate_user(student)
                start=time.perf_counter()
                res=client.get("/recommend/"+student)
                latency.append(1000*(time.perf_counter()-start))
                assert res.status_code==200
            print(mode,"mean/p50/p95/p99",np.round([np.mean(latency),*np.percentile(latency,[50,95,99])],2))
        from uuid import uuid4
        for action in ["click","completion","completion","view_time"]:
            res=client.post("/events",json=dict(user_id=student,course_id="C_123",event_type=action,value=35 if action=="view_time" else 1))
            assert res.status_code==200,res.text
        assert client.get("/admin/learning").status_code==403
        assert client.post("/events",json=dict(user_id="other",course_id="C_123",event_type="click")).status_code==403
        assert client.get("/learning/quiz").status_code==200
        for answers in ([0,0,0],[1,0,2]):
            payload=dict(request_id=str(uuid4()),answers=answers)
            res=client.post("/learning/quiz",json=payload)
            assert res.status_code==200,res.text
            assert client.post("/learning/quiz",json=payload).status_code==409
        assert res.json()["score"]==100
        for rating in [3,5,5]:
            response = client.post("/feedback", json=dict(user_id=student,
                course_id="C_123", rating=rating, comment="100% ?"))
            assert response.status_code == 200, response.text
        init_db()
        response = client.get("/feedback/" + student)
        assert response.status_code == 200 and "100% ?" in response.text
        item=client.get("/students/"+student+"/history").json()["consulted"][0]
        assert item["completed"] and item["rating"]==5 and item["view_seconds"]==35
        assert len(client.get("/learning/quiz").json()["history"])==2
for endpoint in ("learning","metrics", "students", "quality-metrics", "drift", "ab-test",
                 "experiment-progress", "monitoring", "feedback", "final-dashboard"):
    print(endpoint)
    response = client.get("/admin/" + endpoint)
    assert response.status_code == 200, response.text[:300]
from app.services.recommender import recommender, MODEL_HYBRID
from app.services import feature_store
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from pipelines.etl_interactions import run
from app.database.db import get_connection
from contextlib import closing
cid=sorted(recommender.eligible_rankable_ids)[0]
results,meta=recommender.recommend_with_meta(student,model_name=MODEL_HYBRID,exclude_course_ids={cid},
    interaction_profile={"positive_items":{cid:3}},lambda_param=0.8)
assert len(results)==10 and all(c["course_id"]!=cid for c in results)
assert meta["strategy"].endswith("_hnsw"),meta
print("ANN",meta["strategy"])
feature_store.refresh_all()
report=run()
print("ETL",report["duration_seconds"],report["inserted_now"])
assert report["inserted_now"]>0 and run()["inserted_now"]==0
with closing(get_connection()) as conn:
    assert conn.execute("SELECT COUNT(*) FROM recent_sequence WHERE user_id=?",(student,)).fetchone()[0]>0
    assert conn.execute("SELECT COUNT(*) FROM events WHERE user_id=? AND event_type='completion'",(student,)).fetchone()[0]==1
assert client.post("/admin/models/rollback").status_code==409
assert client.delete("/students/"+student+"/history").status_code==200
with closing(get_connection()) as conn:
    for table in ("quiz_attempts","recent_sequence","course_completions","interactions_clean"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id=?",(student,)).fetchone()[0]==0
print("OK")
