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
        for rating in [3, 5]:
            response = client.post("/feedback", json=dict(user_id=student,
                course_id="C_123", rating=rating, comment="100% ?"))
            assert response.status_code == 200, response.text
        init_db()
        response = client.get("/feedback/" + student)
        assert response.status_code == 200 and "100% ?" in response.text
for endpoint in ("metrics", "students", "quality-metrics", "drift", "ab-test",
                 "experiment-progress", "monitoring", "feedback", "final-dashboard"):
    print(endpoint)
    response = client.get("/admin/" + endpoint)
    assert response.status_code == 200, response.text[:300]
print("OK")
