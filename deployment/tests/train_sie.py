"""Exercise offline training without writing to the live registry or connecting to Supabase."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import tempfile
import secrets
import shutil

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
os.environ.pop("MOOCCUBEX_DATABASE_URL",None)
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    os.environ.update(MOOCCUBEX_DB_PATH=str(folder/"test.db"),MOOCCUBEX_ADMIN_PASSWORD=secrets.token_urlsafe(18))
    from pipelines import retrain as job
    from app.database.db import init_db
    init_db()
    job.torch.set_num_threads(2)
    reg=job.registry
    reg.BASE_DIR=folder
    reg.VERSIONS_DIR=folder/"versions"
    reg.REGISTRY_PATH=reg.VERSIONS_DIR/"registry.json"
    reg.PRODUCTION_PATH=folder/"active.pth"
    job.TMP_CHECKPOINT=folder/"candidate.pth"
    (folder/"deployment").mkdir()
    shutil.copyfile(job.ROOT/"deployment/catalog.npz",folder/"deployment/catalog.npz")
    job.ROOT=folder
    job.cmd_bootstrap()
    job.cmd_retrain(SimpleNamespace(dry_run=False,sample=4096,epochs=1))
    assert reg.get_active_version()=="v1"
    entry=reg.list_versions()["versions"][-1]
    print(entry["metrics"])
    if (folder/entry["path"]).with_suffix(".npz").exists():
        reg.activate("v2")
        assert reg.rollback()["version"]=="v1"
    print("Training OK")
