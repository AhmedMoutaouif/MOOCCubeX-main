"""Persistence precedes acknowledgement; feature refresh is deferred and bounded."""
import asyncio
import os
import secrets
import tempfile
import unittest
from unittest.mock import patch

temporary = tempfile.TemporaryDirectory()
os.environ.pop("MOOCCUBEX_DATABASE_URL", None)
os.environ.pop("RENDER", None)
os.environ.update(MOOCCUBEX_DB_PATH=temporary.name + "/actions.db",
                  MOOCCUBEX_CATALOG_ONLY="1",
                  MOOCCUBEX_ADMIN_PASSWORD=secrets.token_urlsafe(24))

from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient
from app import main
from app.schemas.feedback import FeedbackCreate
from app.schemas.events import EventCreate


class CourseActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TestClient(main.app) as client:
            themes = client.get("/themes").json()["themes"]
            response = client.post("/auth/register", json=dict(
                first_name="Test", last_name="Actions", email="actions@example.org",
                password=secrets.token_urlsafe(24), consent=True,
                themes=[theme["value"] for theme in themes[:3]]))
            assert response.status_code == 200, response.text
            cls.uid = response.json()["user_id"]

    def test_feedback_saved_before_refresh_and_unchanged_is_idempotent(self):
        tasks = BackgroundTasks()
        payload = FeedbackCreate(user_id=self.uid, course_id="test-course", rating=4, comment="Utile")
        with patch.object(main.feature_store_service, "maybe_refresh") as refresh:
            main.submit_feedback(payload, tasks, {"user_id": self.uid})
            refresh.assert_not_called()
            conn = main.get_connection()
            try:
                row = conn.execute("SELECT rating,comment FROM feedback WHERE user_id=?", (self.uid,)).fetchone()
                self.assertEqual((row["rating"], row["comment"]), (4, "Utile"))
            finally:
                conn.close()
            self.assertEqual(len(tasks.tasks), 1)
            asyncio.run(tasks())
            refresh.assert_called_once()
            unchanged = BackgroundTasks()
            main.submit_feedback(payload, unchanged, {"user_id": self.uid})
            self.assertFalse(unchanged.tasks)

    def test_completion_saved_before_background_work(self):
        tasks = BackgroundTasks()
        with patch.object(main.feature_store_service, "maybe_refresh") as refresh:
            main.log_user_event(EventCreate(user_id=self.uid, course_id="test-course",
                                            event_type="completion", value=1),
                                tasks, {"user_id": self.uid})
            refresh.assert_not_called()
            conn = main.get_connection()
            try:
                count = conn.execute("SELECT COUNT(*) AS n FROM events WHERE user_id=? AND event_type='completion'",
                                     (self.uid,)).fetchone()["n"]
                self.assertEqual(count, 1)
            finally:
                conn.close()
            self.assertEqual(len(tasks.tasks), 1)

    def test_other_student_cannot_write(self):
        tasks = BackgroundTasks()
        with self.assertRaises(HTTPException) as error:
            main.submit_feedback(FeedbackCreate(user_id=self.uid, course_id="private", rating=1),
                                 tasks, {"user_id": "someone-else"})
        self.assertEqual(error.exception.status_code, 403)
        self.assertFalse(tasks.tasks)

    def test_refresh_does_not_overlap_and_releases_lock_on_failure(self):
        with patch.object(main.feature_store_service, "maybe_refresh", side_effect=RuntimeError("test failure")) as refresh:
            with main._feature_refresh_lock:
                self.assertTrue(main._maybe_auto_refresh_feature_store()["busy"])
                refresh.assert_not_called()
            self.assertFalse(main._maybe_auto_refresh_feature_store()["refreshed"])
            self.assertFalse(main._feature_refresh_lock.locked())


if __name__ == "__main__":
    try:
        unittest.main()
    finally:
        temporary.cleanup()
