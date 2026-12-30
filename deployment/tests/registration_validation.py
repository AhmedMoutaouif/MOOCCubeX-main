"""Registration regression checks; exclusively uses a disposable SQLite file."""
import os
import secrets
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4

os.environ.pop("MOOCCUBEX_DATABASE_URL", None)
temp = tempfile.TemporaryDirectory()
os.environ["MOOCCUBEX_DB_PATH"] = temp.name + "/registration.db"
os.environ["MOOCCUBEX_CATALOG_ONLY"] = "1"
os.environ["MOOCCUBEX_ADMIN_PASSWORD"] = secrets.token_urlsafe(24)

from fastapi.testclient import TestClient
from app.main import app
from app.database import db
from app.schemas.auth import RegisterRequest
from app import main


class RegistrationTests(unittest.TestCase):
    def payload(self, **changes):
        data = dict(first_name="Élodie", last_name="O’Connor",
                    email=secrets.token_hex(8) + "@example.org",
                    password="password-test-123", consent=True)
        data.update(changes)
        return data

    def counts(self):
        with closing(sqlite3.connect(db.DATABASE_PATH)) as conn:
            return tuple(conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                         for t in ("users", "students", "student_themes"))

    def test_invalid_fields_do_not_write(self):
        client = TestClient(app)
        initial = self.counts()
        invalid = dict(first_name=[None, "", "  ", "123", "<script>", "A" * 101],
                       last_name=[None, "", "\t", "Name42"],
                       email=[None, "", "a..b@example.org", "a@-example.org", "a@b", "a b@example.org"],
                       password=["1234567", " " * 10, "a" * 129],
                       consent=[False, "false", 1],
                       user_id=["ab", "a b", "a@example.org", "U_123"],
                       cohort=["unknown"])
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    response = client.post("/auth/register", json=self.payload(**{field: value}))
                    self.assertEqual(response.status_code, 422, response.text)
                    self.assertEqual(self.counts(), initial)
        for field in ("first_name", "last_name", "email", "password", "consent"):
            data = self.payload()
            del data[field]
            self.assertEqual(client.post("/auth/register", json=data).status_code, 422)
        self.assertEqual(self.counts(), initial)

    def test_normalization_and_duplicate_email(self):
        client = TestClient(app)
        data = self.payload(first_name="  أمينة  ", last_name="  Ben   Ali  ",
                            email="  NORMALIZED@EXAMPLE.ORG  ", user_id="  ")
        response = client.post("/auth/register", json=data)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["first_name"], "أمينة")
        self.assertEqual(result["last_name"], "Ben Ali")
        self.assertEqual(result["email"], "normalized@example.org")
        self.assertTrue(result["user_id"].startswith("STU_"))
        before = self.counts()
        self.assertEqual(client.post("/auth/register", json=data).status_code, 409)
        self.assertEqual(self.counts(), before)

    def test_concurrent_email_collision_rolls_back_account(self):
        profile = RegisterRequest(**self.payload())
        before = self.counts()

        def create(i):
            try:
                db.create_registered_student(f"race_{i}", f"internal_{i}", "test-hash", profile)
                return True
            except db.RegistrationConflict:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(create, (1, 2))), [False, True])
        after = self.counts()
        self.assertEqual(after, (before[0] + 1, before[1] + 1, before[2]))

    def test_failure_after_profile_insert_rolls_back_everything(self):
        profile = RegisterRequest(**self.payload(themes=["test-theme"]))
        before = self.counts()
        original = db.get_connection

        class FailOnTheme:
            def __init__(self):
                self.conn = original()

            def execute(self, query, params):
                if "INSERT INTO student_themes" in query:
                    raise RuntimeError("Simulated write failure")
                return self.conn.execute(query, params)

            def __getattr__(self, name):
                return getattr(self.conn, name)

        with patch.object(db, "get_connection", FailOnTheme):
            with self.assertRaises(RuntimeError):
                db.create_registered_student("rollback_user", "rollback_internal", "test-hash", profile)
        self.assertEqual(self.counts(), before)

    def test_parallel_registration_retries_return_one_account(self):
        data = self.payload(request_id=str(uuid4()))
        before = self.counts()

        def submit(_):
            with TestClient(app) as client:
                return client.post("/auth/register", json=data)

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(submit, range(4)))
        self.assertEqual([r.status_code for r in responses], [200] * 4,
                         [r.text for r in responses])
        self.assertEqual(len({r.json()["user_id"] for r in responses}), 1)
        self.assertEqual(self.counts()[:2], (before[0] + 1, before[1] + 1))
        with TestClient(app) as client:
            changed = {**data, "email": "different@example.org"}
            self.assertEqual(client.post("/auth/register", json=changed).status_code, 409)
            changed = {**data, "password": "different-password"}
            self.assertEqual(client.post("/auth/register", json=changed).status_code, 409)

    def test_cache_skips_profile_reads_and_tracks_other_worker_changes(self):
        with TestClient(app) as client:
            account = client.post("/auth/register", json=self.payload()).json()
            uid = account["user_id"]
            client.headers["Authorization"] = "Bearer " + account["token"]
            main._cache_invalidate_all()
            with patch.object(main, "get_user_interaction_signals",
                              wraps=main.get_user_interaction_signals) as profile:
                first = client.get("/recommend/" + uid)
                second = client.get("/recommend/" + uid)
                self.assertEqual(first.status_code, 200, first.text)
                self.assertEqual(second.status_code, 200, second.text)
                self.assertFalse(first.json()["cache_hit"])
                self.assertTrue(second.json()["cache_hit"])
                self.assertEqual(profile.call_count, 1)
                self.assertEqual(first.json()["recommendations"], second.json()["recommendations"])
                course = first.json()["recommendations"][0]["course_id"]
                # Simulate a different worker: do not call the local invalidator.
                db.log_event(uid, "click", course_id=course)
                third = client.get("/recommend/" + uid)
                self.assertFalse(third.json()["cache_hit"])
                self.assertEqual(profile.call_count, 2)
                self.assertNotIn(course, [r["course_id"] for r in third.json()["recommendations"]])
            with closing(sqlite3.connect(db.DATABASE_PATH)) as conn:
                recommendations = conn.execute("SELECT count(*) FROM recommendations WHERE user_id=?", (uid,)).fetchone()[0]
                exposures = conn.execute("SELECT count(*) FROM events WHERE user_id=? AND event_type='recommendation_exposure'", (uid,)).fetchone()[0]
                self.assertEqual(recommendations, exposures)

    def test_simultaneous_recommendations_compute_once(self):
        with TestClient(app) as client:
            account = client.post("/auth/register", json=self.payload()).json()
        main._cache_invalidate_all()

        def request(_):
            with TestClient(app) as client:
                return client.get("/recommend/" + account["user_id"],
                                  headers={"Authorization": "Bearer " + account["token"]})

        with patch.object(main.recommender, "recommend_with_meta",
                          wraps=main.recommender.recommend_with_meta) as rank:
            with ThreadPoolExecutor(max_workers=4) as pool:
                responses = list(pool.map(request, range(4)))
            self.assertEqual([r.status_code for r in responses], [200] * 4)
            self.assertEqual(rank.call_count, 1)

    def test_restored_tokens_are_revalidated_and_revocable(self):
        with TestClient(app) as client:
            account = client.post("/auth/register", json=self.payload()).json()
            client.headers["Authorization"] = "Bearer " + account["token"]
            self.assertEqual(client.get("/auth/me").status_code, 200)
            with closing(sqlite3.connect(db.DATABASE_PATH)) as conn:
                conn.execute("UPDATE users SET role='admin' WHERE user_id=?", (account["user_id"],))
                conn.commit()
            self.assertEqual(client.get("/auth/me").status_code, 401)
            self.assertIsNone(db.get_session(account["token"]))


if __name__ == "__main__":
    unittest.main()
