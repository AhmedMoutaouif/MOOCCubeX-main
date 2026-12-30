"""Real-browser checks against temporary data; never connects to Supabase."""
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
from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    procs = []
    with tempfile.TemporaryDirectory() as directory:
        env = os.environ.copy()
        env.pop("MOOCCUBEX_DATABASE_URL", None)
        env.pop("RENDER", None)
        api_port, ui_port = free_port(), free_port()
        api, ui = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{ui_port}"
        password = secrets.token_urlsafe(24)
        database = str(Path(directory) / "browser.db")
        env.update(MOOCCUBEX_DB_PATH=database, MOOCCUBEX_CATALOG_ONLY="1",
                   MOOCCUBEX_API_URL=api, MOOCCUBEX_ADMIN_PASSWORD=password,
                   STREAMLIT_BROWSER_GATHER_USAGE_STATS="false", PYTHONUTF8="1")

        def launch(module, args, health):
            log = open(Path(directory) / (module + ".log"), "w", encoding="utf-8")
            proc = subprocess.Popen(
                [sys.executable, "-m", module, *args], cwd=ROOT, env=env,
                stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            procs.append((proc, log))
            for _ in range(45):
                if proc.poll() is not None:
                    break
                try:
                    if requests.get(health, timeout=1).ok:
                        return
                except requests.RequestException:
                    pass
                time.sleep(0.5)
            raise RuntimeError(f"{module} did not start")

        try:
            launch("uvicorn", ["app.main:app", "--port", str(api_port), "--log-level", "warning"], api + "/health")
            themes = requests.get(api + "/themes", timeout=10).json()["themes"]
            registration = requests.post(api + "/auth/register", json=dict(
                first_name="Test", last_name="Actualisation", email="reload@example.org",
                password=password, consent=True, themes=[t["value"] for t in themes[:3]],
            ), timeout=10)
            registration.raise_for_status()
            launch("streamlit", ["run", "frontend/streamlit_app.py", "--server.headless=true",
                   "--server.address=127.0.0.1", "--server.port=" + str(ui_port),
                   "--server.fileWatcherType=none"], ui + "/_stcore/health")
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel="chrome", headless=True)
                context = browser.new_context()
                page = context.new_page()
                page.on("pageerror", lambda error: print("Browser error:", error, flush=True))
                page.set_default_timeout(20000)
                page.goto(ui)
                page.get_by_label("Identifiant ou email", exact=True).fill("reload@example.org")
                page.get_by_label("Mot de passe", exact=True).fill(password)
                started = time.perf_counter()
                page.get_by_role("button", name="Se connecter", exact=True).click()
                page.get_by_role("button", name="Consulter ce cours").first.wait_for()
                print("Login to recommendations (local seconds):", round(time.perf_counter() - started, 3))
                assert "token=" not in page.url
                token = page.evaluate("sessionStorage.getItem('mooccubex:/:token')")
                assert token
                started = time.perf_counter()
                page.reload()
                page.get_by_role("button", name="Consulter ce cours").first.wait_for()
                print("Reload to recommendations (local seconds):", round(time.perf_counter() - started, 3))
                assert not page.get_by_role("button", name="Se connecter", exact=True).count()
                # A separate tab must not inherit another student's session.
                other = context.new_page()
                other.goto(ui)
                other.get_by_role("button", name="Se connecter", exact=True).wait_for()
                other.close()
                page.get_by_role("button", name="Se déconnecter", exact=True).click()
                page.get_by_role("button", name="Se connecter", exact=True).wait_for()
                assert page.evaluate("sessionStorage.getItem('mooccubex:/:token')") is None
                assert requests.get(api + "/auth/me", headers={"Authorization": "Bearer " + token}, timeout=10).status_code == 401
                page.reload()
                page.get_by_role("button", name="Se connecter", exact=True).wait_for()

                page.get_by_role("tab", name="Créer un compte", exact=True).click()
                page.get_by_label("Prénom *", exact=True).fill("Test")
                page.get_by_label("Nom *", exact=True).fill("Inscription")
                page.get_by_label("Adresse email *", exact=True).fill("doubleclick@example.org")
                page.get_by_label("Mot de passe *", exact=True).fill(password)
                page.get_by_label("Confirmer le mot de passe *", exact=True).fill(password)
                page.get_by_text("J'accepte que mes données d'usage", exact=False).click()
                button = page.get_by_role("button", name="Créer mon compte", exact=True)
                # Two events before the first rerender reproduce a repeated click.
                button.evaluate("el => { el.click(); el.click(); }")
                page.get_by_text("Vos centres d'intérêt", exact=True).wait_for()
                with closing(sqlite3.connect(database)) as conn:
                    assert conn.execute("SELECT count(*) FROM students WHERE email='doubleclick@example.org'").fetchone()[0] == 1
                    assert conn.execute("SELECT count(*) FROM students WHERE email IS NULL AND account_type='real'").fetchone()[0] == 0
                page.reload()
                page.get_by_text("Vos centres d'intérêt", exact=True).wait_for()
                assert not page.locator('[data-testid="stException"]').count()
                # Revocation is checked on restoration; browser contents are not trusted.
                page.evaluate("sessionStorage.setItem('mooccubex:/:token', 'invalid-session-token')")
                page.reload()
                page.get_by_role("button", name="Se connecter", exact=True).wait_for()
                assert page.evaluate("sessionStorage.getItem('mooccubex:/:token')") is None
                browser.close()
                print("Browser refresh, logout, tab isolation and double-click checks: OK")
        except Exception:
            for name in ("streamlit", "uvicorn"):
                path = Path(directory) / (name + ".log")
                if path.exists():
                    print(path.read_text(encoding="utf-8", errors="replace")[-3500:])
            raise
        finally:
            for proc, log in reversed(procs):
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
