"""Exercice local isolé. Chrome système, Playwright et dépendances de démo."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import secrets
from pathlib import Path
import requests
from playwright.sync_api import sync_playwright

root=Path(__file__).resolve().parents[1]
out=root.parent/"reports/final"
out.mkdir(parents=True, exist_ok=True)
def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]

def launch(mod,args,env,url):
    proc=subprocess.Popen([sys.executable,"-B","-m",mod,*args],cwd=root,env=env)
    procs.append(proc)
    for _ in range(90):
        if proc.poll() is not None:
            break
        try:
            if requests.get(url,timeout=1).ok:
                return
        except requests.RequestException:
            pass
        time.sleep(1)
    raise RuntimeError("Démarrage interrompu")

def login(page,user,password):
    page.goto(ui)
    page.locator('input[type=password]').first.wait_for()
    page.locator('input[type=text]').first.fill(user)
    page.locator('input[type=password]').first.fill(password)
    page.get_by_role("button",name="Se connecter",exact=True).click()

procs=[]
with tempfile.TemporaryDirectory() as directory:
    env=os.environ.copy()
    env.pop("MOOCCUBEX_DATABASE_URL",None)
    env.pop("RENDER",None)
    api="http://127.0.0.1:"+str(port())
    ui="http://127.0.0.1:"+str(port())
    password=secrets.token_urlsafe(20)
    env.update(MOOCCUBEX_ADMIN_PASSWORD=password,MOOCCUBEX_ADMIN_ID="admin",
               MOOCCUBEX_DB_PATH=directory+"/test.db",MOOCCUBEX_CATALOG_ONLY="1",
               MOOCCUBEX_API_URL=api,STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")
    try:
        launch("uvicorn",["app.main:app","--port",api.split(":")[-1],"--log-level","warning"],env,api+"/health")
        themes=requests.get(api+"/themes").json()["themes"]

        res=requests.post(api+"/auth/register",json=dict(user_id="demo_sie",password=password,first_name="Test",
            last_name="Parcours",email="test@example.org",consent=True,cohort="TN",
            themes=[t.get("value",t.get("id",t.get("key"))) for t in themes[:3]]))
        assert res.ok,res.status_code
        launch("streamlit",["run","frontend/streamlit_app.py","--server.headless=true","--server.address=127.0.0.1",
            "--server.port="+ui.split(":")[-1],"--server.fileWatcherType=none"],env,ui+"/_stcore/health")
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel="chrome",headless=True)
            page=b.new_page(viewport=dict(width=1440,height=1000))
            page.set_default_timeout(18000)
            try:
                login(page,"demo_sie",password)
                page.get_by_role("button",name="Ouvrir le cours").first.click()
                page.get_by_role("button",name="Consulter ce cours").click()
                page.get_by_text("Fiche du catalogue",exact=False).first.wait_for()
                page.get_by_role("button",name="Je l'ai terminé").first.click()
                page.get_by_text("Cours terminé !",exact=False).first.wait_for()
                page.get_by_text("Mesurer mon temps de consultation", exact=True).click()
                time.sleep(1)
                page.get_by_text("Démarrer le chronomètre", exact=True).first.click()
                page.wait_for_timeout(2400)
                page.get_by_text("Arrêter et enregistrer", exact=True).first.click()
                page.get_by_text("Durée de consultation enregistrée",exact=False).first.wait_for()
                page.wait_for_timeout(1200)
                page.get_by_text("Votre évaluation",exact=True).first.evaluate("el=>el.scrollIntoView({block:'center'})")
                page.screenshot(path=out/"fiche_test.png")
                buttons=page.locator('[data-testid="stFeedback"] button')
                print("stars",buttons.count())
                if buttons.count()>=5:
                    buttons.nth(4).click()
                    page.get_by_role("button",name="Enregistrer mon évaluation").first.click()
                    page.get_by_role("button",name="Modifier mon évaluation").first.wait_for()
                page.get_by_role("button", name="Fermer", exact=True).click()
                page.get_by_text("Mini-quiz thématique",exact=False).first.click()
                page.get_by_text("1/6",exact=True).first.wait_for()
                for label in ["1/6","7","1/4"]:
                    page.get_by_text(label,exact=True).first.click()
                page.get_by_role("button",name="Corriger ma tentative").click()
                page.get_by_text("Résultat : 67/100",exact=False).first.wait_for()
                admin=b.new_page(viewport=dict(width=1440,height=1000))
                login(admin,"admin",password)
                admin.get_by_text("Participants réels",exact=False).first.wait_for()
                time.sleep(2)
                admin.screenshot(path=out/"admin_test.png")
                assert not admin.locator('[data-testid="stException"]').count()
                print("Browser OK")
            except Exception:
                print(page.locator("body").inner_text()[:650])
                raise
            finally:
                b.close()
    finally:
        for proc in reversed(procs):
            proc.terminate()
            proc.wait(timeout=15)
