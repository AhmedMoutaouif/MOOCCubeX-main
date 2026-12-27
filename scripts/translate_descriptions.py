"""Translate public catalogue descriptions offline, with resumable CSV output."""
import csv
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import pandas as pd
from generate_course_translations import _gtx_translate

root = Path(__file__).resolve().parents[1]
path = root / 'data/processed/course_descriptions_fr.csv'
existing = {}
if path.exists():
    existing = {r['course_id']: r['description_fr'] for r in csv.DictReader(path.open(encoding='utf-8'))}
metadata = pd.read_csv(root / 'course_metadata_light(1).csv').fillna('')
sys.path.insert(0, str(root / 'deployment'))
from app.services.pedagogy import evaluate_catalog
names = pd.read_csv(root / 'data/processed/course_names_fr.csv').set_index('course_id').name_fr.to_dict()
eligible, _ = evaluate_catalog(metadata.set_index('course_id').to_dict('index'), names)
pending = {r.course_id: r.about for r in metadata.itertuples() if r.course_id in eligible and r.about and r.course_id not in existing}
errors = []
with ThreadPoolExecutor(max_workers=4) as pool:
    tasks = {pool.submit(_gtx_translate, text): cid for cid,text in pending.items()}
    for task in as_completed(tasks):
        cid = tasks[task]
        try:
            translated = task.result().strip()
            if not translated:
                raise ValueError('Empty translation')
            existing[cid] = translated
            with path.open('w', encoding='utf-8', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(['course_id','description_fr'])
                writer.writerows(sorted(existing.items()))
        except Exception as err:
            errors.append(cid)
            print(cid, type(err).__name__)
print('Translated', len(existing), 'Failures', len(errors), flush=True)
if errors:
    sys.exit(1)
