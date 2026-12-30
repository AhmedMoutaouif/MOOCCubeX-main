"""Course actions stay in a dialog; real browser, disposable local database."""
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    processes = []
    with tempfile.TemporaryDirectory() as directory:
        env = os.environ.copy()
        env.pop("MOOCCUBEX_DATABASE_URL", None)
        env.pop("RENDER", None)
        api, ui = [f"http://127.0.0.1:{free_port()}" for _ in range(2)]
        password = secrets.token_urlsafe(24)
        database = str(Path(directory) / "courses.db")
        env.update(MOOCCUBEX_DB_PATH=database, MOOCCUBEX_CATALOG_ONLY="1",
                   MOOCCUBEX_API_URL=api, MOOCCUBEX_ADMIN_PASSWORD=password,
                   STREAMLIT_BROWSER_GATHER_USAGE_STATS="false", PYTHONUTF8="1")

        def launch(module, args, health):
            log = open(Path(directory) / (module + ".log"), "w", encoding="utf-8")
            executable = env.get("TEST_UI_PYTHON", sys.executable) if module == "streamlit" else sys.executable
            proc = subprocess.Popen([executable, "-m", module, *args], cwd=ROOT,
                                    env=env, stdout=log, stderr=subprocess.STDOUT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            processes.append((proc, log))
            for _ in range(90):
                if proc.poll() is not None:
                    break
                try:
                    if requests.get(health, timeout=1).ok:
                        return
                except requests.RequestException:
                    pass
                time.sleep(0.5)
            raise RuntimeError(f"Could not start {module}")

        def rows(sql):
            with closing(sqlite3.connect(database)) as conn:
                return conn.execute(sql).fetchall()

        try:
            launch("uvicorn", ["app.main:app", "--host", "127.0.0.1", "--port", api.rsplit(":", 1)[1]], api + "/health")
            themes = requests.get(api + "/themes", timeout=10).json()["themes"]
            for width in (1440, 390):
                response = requests.post(api + "/auth/register", json=dict(
                    first_name="Test", last_name="Cours", email=f"course{width}@example.org",
                    password=password, consent=True, themes=[t["value"] for t in themes[:3]]), timeout=10)
                response.raise_for_status()
            launch("streamlit", ["run", "frontend/streamlit_app.py", "--server.headless=true",
                   "--server.address=127.0.0.1", "--server.port=" + ui.rsplit(":", 1)[1],
                   "--server.fileWatcherType=none"], ui + "/_stcore/health")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                try:
                    for width, height in [(1440, 1000), (390, 844)]:
                        context = browser.new_context(viewport=dict(width=width, height=height))
                        page = context.new_page()
                        page.set_default_timeout(25000)
                        page.goto(ui)
                        page.get_by_label("Identifiant ou email", exact=True).fill(f"course{width}@example.org")
                        page.get_by_label("Mot de passe", exact=True).fill(password)
                        page.get_by_role("button", name="Se connecter", exact=True).click()
                        opener = page.get_by_role("button", name="Ouvrir le cours", exact=True).first
                        opener.wait_for()
                        exposures = rows("SELECT COUNT(*) FROM events WHERE event_type='recommendation_exposure'")
                        opener.click()
                        dialog = page.get_by_role("dialog")
                        expect(dialog).to_be_visible()
                        title = dialog.get_by_role("heading").last.inner_text()

                        def action(button, confirmation):
                            started = time.perf_counter()
                            dialog.get_by_role("button", name=button, exact=True).click()
                            expect(dialog.get_by_text(confirmation, exact=False)).to_be_visible()
                            expect(dialog).to_be_visible()
                            expect(dialog.get_by_role("heading").last).to_have_text(title)
                            expect(page.get_by_role("radio", name="Accueil et recommandations", exact=True)).to_be_checked()
                            assert rows("SELECT COUNT(*) FROM events WHERE event_type='recommendation_exposure'") == exposures
                            print(f"PASS {width} {button}: {time.perf_counter()-started:.3f}s", flush=True)

                        # Invalid submissions neither navigate nor create feedback.
                        before = rows("SELECT COUNT(*) FROM feedback")
                        action("Enregistrer mon évaluation", "Sélectionnez une note")
                        assert rows("SELECT COUNT(*) FROM feedback") == before
                        action("Consulter ce cours", "Consultation enregistrée. Vous pouvez continuer ici.")
                        action("Je l'ai terminé", "Cours terminé !")
                        expect(dialog.get_by_role("button", name="Cours terminé", exact=True)).to_be_disabled()
                        dialog.get_by_test_id("stFeedback").locator("button").nth(3).click()
                        dialog.get_by_label("Commentaire (facultatif)").fill("Un cours utile")
                        action("Enregistrer mon évaluation", "Évaluation enregistrée.")
                        assert rows("SELECT rating,comment FROM feedback ORDER BY created_at DESC LIMIT 1") == [(4, "Un cours utile")]
                        dialog.get_by_test_id("stFeedback").locator("button").nth(4).click()
                        dialog.get_by_label("Commentaire (facultatif)").fill("Très utile")
                        action("Modifier mon évaluation", "Votre note : 5/5")
                        assert rows("SELECT COUNT(*) FROM feedback")[0][0] == before[0][0] + 1
                        if width == 1440:
                            dialog.get_by_text("Mesurer mon temps de consultation", exact=True).click()
                            dialog.get_by_role("button", name="Démarrer le chronomètre", exact=True).click()
                            page.wait_for_timeout(2200)
                            action("Arrêter et enregistrer", "Durée de consultation enregistrée.")
                            assert rows("SELECT SUM(score) FROM events WHERE event_type='view_time'")[0][0] >= 1
                        if os.getenv("TEST_SCREENSHOT_DIR"):
                            page.screenshot(path=str(Path(os.environ["TEST_SCREENSHOT_DIR"]) / f"course-dialog-{width}.png"))
                        dialog.get_by_role("button", name="Fermer", exact=True).click()
                        expect(dialog).not_to_be_visible()
                        assert rows("SELECT COUNT(*) FROM events WHERE event_type='recommendation_exposure'") == exposures
                        opener.click()
                        expect(dialog.get_by_role("button", name="Cours terminé", exact=True)).to_be_disabled()
                        expect(dialog.get_by_label("Commentaire (facultatif)")).to_have_value("Très utile")
                        dialog.get_by_role("button", name="Fermer", exact=True).click()
                        # Reload and reopen from history: saved state must survive.
                        page.reload()
                        opener.wait_for()
                        expand = page.get_by_test_id("stExpandSidebarButton")
                        if expand.is_visible():
                            expand.click()
                        page.get_by_test_id("stSidebar").get_by_text("Mon historique et mes évaluations", exact=True).click()
                        page.get_by_role("button", name="Ouvrir la fiche et noter").first.wait_for()
                        if width == 390:
                            page.get_by_role("button", name="Collapse sidebar", exact=True).click()
                        page.get_by_role("button", name="Ouvrir la fiche et noter").first.click()
                        expect(dialog.get_by_label("Commentaire (facultatif)")).to_have_value("Très utile")
                        expect(dialog.get_by_role("button", name="Cours terminé", exact=True)).to_be_disabled()
                        assert not page.get_by_test_id("stException").count()
                        print(f"PASS {width} persistence, history and no recommendation recomputation", flush=True)
                        context.close()
                finally:
                    browser.close()
        except Exception:
            for name in ("uvicorn", "streamlit"):
                path = Path(directory) / (name + ".log")
                if path.exists():
                    print(path.read_text(encoding="utf-8", errors="replace")[-4000:])
            raise
        finally:
            for proc, log in reversed(processes):
                if os.name == "nt" and proc.poll() is None:
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                log.close()


if __name__ == "__main__":
    main()
