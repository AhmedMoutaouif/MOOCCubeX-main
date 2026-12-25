"""Generation (une seule fois) du mapping de traduction FR des cours.

Le dataset MOOCCubeX est integralement en chinois (noms de cours et
disciplines). Ce script interroge un service de traduction en ligne
(Google) pour produire deux fichiers de correspondance reutilisables hors
ligne par l'application :

    - data/processed/course_names_fr.csv       (course_id -> name_fr)
    - data/processed/discipline_names_fr.csv   (field_zh -> field_fr)

On utilise directement l'endpoint JSON public `translate_a/single`
(client `gtx`) : contrairement a l'endpoint `/m` utilise par la librairie
deep-translator, il est nettement moins sujet aux erreurs HTTP 429.

Ce script est idempotent / reprenable : les traductions deja presentes dans
les fichiers de sortie ne sont pas recalculees, et le resultat est sauvegarde
apres chaque bloc. Il n'est PAS execute au lancement de l'application : la
traduction en ligne n'a lieu qu'une seule fois, en preparation des donnees.

Usage :
    python scripts/generate_course_translations.py

Prerequis : `requests` (deja present) + connexion Internet.
"""

import csv
import time
from pathlib import Path

import requests

# Racine du projet (scripts/generate_course_translations.py -> MOOCCubeX-main)
BASE_DIR = Path(__file__).resolve().parents[1]

METADATA_PATH = BASE_DIR / "course_metadata_light(1).csv"
COURSE_OUT = BASE_DIR / "data" / "processed" / "course_names_fr.csv"
FIELD_OUT = BASE_DIR / "data" / "processed" / "discipline_names_fr.csv"

# Langues source / cible.
SOURCE_LANG = "zh-CN"
TARGET_LANG = "fr"

# Separateur des disciplines dans la colonne `field`.
FIELD_SEPARATOR = "|"

# Nombre de titres envoyes en une seule requete (joints par saut de ligne).
BATCH_SIZE = 40

GOOGLE_ENDPOINT = "https://translate.googleapis.com/translate_a/single"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko)"
    )
}


class RateLimited(Exception):
    """Le service a repondu HTTP 429 (trop de requetes)."""


def _gtx_translate(text, timeout=25):
    """Traduit un texte via l'endpoint JSON public de Google."""

    params = {
        "client": "gtx",
        "sl": SOURCE_LANG,
        "tl": TARGET_LANG,
        "dt": "t",
        "q": text,
    }

    response = requests.get(
        GOOGLE_ENDPOINT,
        params=params,
        timeout=timeout,
        headers=HEADERS,
    )

    if response.status_code == 429:
        raise RateLimited("HTTP 429")

    response.raise_for_status()

    data = response.json()

    # Structure : [[[ "<traduit>", "<original>", ... ], ...], ...]
    segments = data[0] if data else []

    return "".join(
        seg[0] for seg in segments if seg and seg[0]
    )


def _load_existing(path, key_col, val_col):
    """Charge un mapping deja genere (reprise apres interruption)."""

    if not path.exists():
        return {}

    mapping = {}

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            key = row.get(key_col)
            value = row.get(val_col)
            if key and value:
                mapping[key] = value

    return mapping


def _write_mapping(path, rows, headers):
    """Ecrit un mapping de facon atomique, en UTF-8 (BOM inclus)."""

    path.parent.mkdir(parents=True, exist_ok=True)

    tmp_path = path.with_suffix(path.suffix + ".tmp")

    with tmp_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        writer.writerows(rows)

    tmp_path.replace(path)


def _collect_source_texts():
    """Retourne (titres de cours par id, disciplines distinctes)."""

    course_names = {}
    disciplines = set()

    with METADATA_PATH.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            course_id = (row.get("course_id") or "").strip()
            name = (row.get("name") or "").strip()
            field = (row.get("field") or "").strip()

            if course_id and name:
                course_names.setdefault(course_id, name)

            if field:
                for part in field.split(FIELD_SEPARATOR):
                    part = part.strip()
                    if part:
                        disciplines.add(part)

    return course_names, sorted(disciplines)


def _translate_block(block, max_attempts=6):
    """Traduit un bloc de titres en UN SEUL appel reseau.

    Les titres sont joints par un saut de ligne, traduits ensemble puis
    re-separes. On ne retient le resultat que si le nombre de lignes est
    conserve (sinon repli titre par titre).
    """

    joined = "\n".join(block)

    out = None

    for attempt in range(max_attempts):
        try:
            out = _gtx_translate(joined)
            break
        except RateLimited:
            # Temporisation longue : Google limite a ~5 requetes/seconde.
            time.sleep(5.0 * (attempt + 1))
        except Exception:
            # Erreur reseau / parsing : on patiente puis reessaie.
            time.sleep(2.0 * (attempt + 1))

    if not out:
        return {}

    parts = [p.strip() for p in out.split("\n")]
    parts = [p for p in parts if p]

    if len(parts) == len(block):
        return dict(zip(block, parts))

    # Repli : le bloc s'est desaligne (segmentation differente). On traduit
    # chaque titre individuellement pour garantir la correspondance exacte.
    result = {}

    for text in block:
        for attempt in range(3):
            try:
                translated = _gtx_translate(text)
                if translated:
                    result[text] = translated.strip()
                break
            except Exception:
                time.sleep(1.0 * (attempt + 1))
        time.sleep(0.2)

    return result


def _translate_in_batches(texts, on_progress=None):
    """Traduit une liste de textes par blocs, avec sauvegarde incrementale.

    `on_progress` est appele apres chaque bloc avec le dictionnaire cumule des
    traductions : permet une sauvegarde incrementale (reprise fiable meme si
    le reseau est intermittent).
    """

    results = {}

    total = len(texts)

    for start in range(0, total, BATCH_SIZE):

        block = texts[start:start + BATCH_SIZE]

        results.update(_translate_block(block))

        if on_progress is not None:
            on_progress(results)

        done = min(start + BATCH_SIZE, total)

        # Aucun caractere non-ASCII n'est affiche (console Windows cp1252).
        print(
            f"  traites : {done}/{total} (FR obtenus : {len(results)})",
            flush=True
        )

        time.sleep(1.0)

    return results


def main():

    print("== Generation du mapping de traduction FR ==")

    course_names, disciplines = _collect_source_texts()

    print(f"Cours distincts : {len(course_names)}")
    print(f"Disciplines distinctes : {len(disciplines)}")

    # --- Disciplines -------------------------------------------------
    existing_fields = _load_existing(FIELD_OUT, "field_zh", "field_fr")

    pending_fields = [d for d in disciplines if d not in existing_fields]

    print(f"Disciplines a traduire : {len(pending_fields)}")

    if pending_fields:
        existing_fields.update(
            _translate_in_batches(pending_fields)
        )

    _write_mapping(
        FIELD_OUT,
        sorted(existing_fields.items()),
        ["field_zh", "field_fr"]
    )

    print(f"-> {FIELD_OUT.name} : {len(existing_fields)} entrees")

    # --- Titres de cours ---------------------------------------------
    existing_courses = _load_existing(COURSE_OUT, "course_id", "name_fr")

    # Plusieurs identifiants peuvent partager le meme titre : on traduit le
    # titre une seule fois puis on propage a tous les cours concernes.
    name_to_ids = {}
    for course_id, name in course_names.items():
        name_to_ids.setdefault(name, []).append(course_id)

    covered_names = {
        name for name, ids in name_to_ids.items()
        if all(cid in existing_courses for cid in ids)
    }

    pending_names = sorted(set(name_to_ids) - covered_names)

    print(f"Titres de cours a traduire : {len(pending_names)}")

    def persist_titles(translations):
        """Ecrit course_id -> name_fr apres chaque bloc (reprise fiable)."""

        for name, name_fr in translations.items():
            for cid in name_to_ids.get(name, ()):
                existing_courses[cid] = name_fr

        _write_mapping(
            COURSE_OUT,
            sorted(existing_courses.items()),
            ["course_id", "name_fr"]
        )

    if pending_names:
        _translate_in_batches(pending_names, on_progress=persist_titles)

    # Ecriture finale (aussi si aucun bloc n'a ete traite dans cette passe).
    persist_titles({})

    print(f"-> {COURSE_OUT.name} : {len(existing_courses)} entrees")

    print("Termine.")


if __name__ == "__main__":
    main()
