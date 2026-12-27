import re
from pathlib import Path

import numpy as np
import pandas as pd
import os
from scipy.sparse import load_npz

from app.services import pedagogy
from app.themes import THEME_CATALOG, THEME_TITLE_KEYWORDS


# Chemins du projet
BASE_DIR = Path(__file__).resolve().parents[3]

MF_MODEL_PATH = BASE_DIR / "models" / "matrix_factorization.pth"
TRAIN_PATH = BASE_DIR / "data" / "processed" / "train.csv"
METADATA_PATH = BASE_DIR / "course_metadata_light(1).csv"

# Caracteristiques textuelles TF-IDF (notebook 15)
TFIDF_PATH = BASE_DIR / "data" / "processed" / "course_tfidf.npz"
TFIDF_MAPPING_PATH = BASE_DIR / "data" / "processed" / "course_mapping_hybrid.csv"

# Traductions francaises (fichiers de correspondance generes une seule fois
# hors ligne via scripts/generate_course_translations.py). En leur absence,
# l'affichage conserve la valeur d'origine (chinois).
#
# Le libelle du cahier des charges mentionne `course_translations_fr.csv` ;
# on accepte les deux noms de fichier (le premier trouve fait foi).
COURSE_NAME_FR_PATHS = [
    BASE_DIR / "data" / "processed" / "course_names_fr.csv",
    BASE_DIR / "data" / "processed" / "course_translations_fr.csv",
]
DISCIPLINE_FR_PATH = BASE_DIR / "data" / "processed" / "discipline_names_fr.csv"

# Titre affiche lorsqu'aucun nom (FR ni original) n'est disponible.
MISSING_COURSE_TITLE = "Titre non disponible"

# Ecritures Unicode utilisees pour distinguer la langue reelle du contenu
# (titre d'origine) de la langue de traduction du titre. Simple lecture du
# titre brut : aucune donnee n'est inventee.
_CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")


def _looks_chinese(text):
    """True si le texte contient des caracteres CJK (contenu chinois)."""

    return isinstance(text, str) and bool(_CJK_PATTERN.search(text))


# =====================================================
# MODELES DISPONIBLES POUR L'EXPERIENCE A/B
# =====================================================

MODEL_PERSONALIZED = "personalized"
MODEL_POPULARITY = "popularity"
MODEL_HYBRID = "hybrid"

MODEL_LABELS = {
    MODEL_HYBRID: "Hybride (MF + Contenu TF-IDF)",
    MODEL_PERSONALIZED: "Personnalisé (Matrix Factorization)",
    MODEL_POPULARITY: "Popularité (témoin)"
}

# Affectation des groupes A / B aux modeles.
# Convention OFFICIELLE du cahier des charges (RecSys_miniProjet.pdf) :
#   A = BASELINE (popularite, temoin)
#   B = HYBRIDE personnalise (MF + contenu TF-IDF, traitement)
# ATTENTION : cette convention remplace l'ancienne (A=hybride/B=popularite)
# utilisee par le protocole intermediaire `exp_tn_ta`, conserve pour
# tracabilite. Ne jamais modifier retroactivement les anciennes experiences.
GROUP_MODEL_MAP = {
    "A": MODEL_POPULARITY,
    "B": MODEL_HYBRID
}

# Poids du score collaboratif (MF) dans la fusion hybride.
# 0.5 = poids egal entre MF et contenu.
HYBRID_ALPHA = 0.5

# Bonus multiplicatif applique aux cours dont la discipline correspond
# a un theme choisi par l'etudiant lors de l'onboarding.
THEME_BOOST = 0.15

MODEL_NAMES = set(MODEL_LABELS.keys())


# =====================================================
# SERVICE DE RECOMMANDATION MULTI-MODELES
# =====================================================

class RecommenderService:
    """
    Sert automatiquement un modele de recommandation.

    Deux modeles sont disponibles :
    - 'personalized' : Matrix Factorization (collaboratif, personnalise)
    - 'popularity'   : classement par popularite (temoin, non personnalise)
    """

    def __init__(self):

        if os.getenv("MOOCCUBEX_CATALOG_ONLY") == "1":
            self.catalog_path = Path(os.environ.get("MOOCCUBEX_CATALOG_PATH",BASE_DIR / "deployment/catalog.npz"))
            with np.load(self.catalog_path) as catalog:
                self.idx_to_course = dict(enumerate(catalog["courses"].tolist()))
                self.course_to_idx = {c: i for i, c in self.idx_to_course.items()}
                vectors = catalog["embeddings"]
                self.course_embeddings = vectors / (np.linalg.norm(vectors, axis=1, keepdims=True) + 1e-9)
                self.course_bias = catalog["bias"].reshape(-1)
                self.popular_ranking = catalog["ranking"].tolist()
                self.popularity_scores = dict(zip(self.popular_ranking, catalog["popularity"].tolist()))
            self.user_to_idx = {}
            self.known_users = set()
            self.user_history = {}
        else:
            self._load_training_data()
        self._load_catalog()

    def _load_training_data(self):
        import torch

        self.device = torch.device("cpu")

        print("Loading Matrix Factorization model...")

        checkpoint = torch.load(
            MF_MODEL_PATH,
            map_location=self.device,
            weights_only=False
        )

        self.user_to_idx = checkpoint["user_to_idx"]
        self.course_to_idx = checkpoint["course_to_idx"]

        self.idx_to_course = {
            idx: course_id
            for course_id, idx in self.course_to_idx.items()
        }

        state_dict = checkpoint["model_state_dict"]

        user_emb = state_dict["user_embedding.weight"].detach().numpy()
        course_emb = state_dict["course_embedding.weight"].detach().numpy()
        course_bias = state_dict["course_bias.weight"].detach().numpy()

        # Normalisation pour un score de similarite stable
        self.user_embeddings = (
            user_emb
            / (np.linalg.norm(user_emb, axis=1, keepdims=True) + 1e-9)
        ).astype(np.float32)

        self.course_embeddings = (
            course_emb
            / (np.linalg.norm(course_emb, axis=1, keepdims=True) + 1e-9)
        ).astype(np.float32)

        self.course_bias = course_bias.reshape(-1).astype(np.float32)

        self.known_users = set(self.user_to_idx.keys())

        print("Loading user history...")

        train_df = pd.read_csv(
            TRAIN_PATH,
            usecols=["user_id", "course_id"]
        )

        self.user_history = (
            train_df.groupby("user_id")["course_id"]
            .apply(set)
            .to_dict()
        )

        print("Computing popularity baseline...")

        popularity = (
            train_df["course_id"]
            .value_counts()
        )

        max_count = float(popularity.max()) if len(popularity) else 1.0

        self.popularity_scores = {
            course_id: count / max_count
            for course_id, count in popularity.items()
        }

        self.popular_ranking = list(popularity.index)

    def _load_catalog(self):
        print("Loading course metadata...")

        metadata = pd.read_csv(METADATA_PATH)

        self.metadata = metadata.set_index(
            "course_id"
        ).to_dict("index")

        print("Loading French translations...")

        # Tables de correspondance Zh -> Fr (affichage uniquement : la logique
        # interne TF-IDF / themes continue d'utiliser les valeurs chinoises).
        # Plusieurs noms de fichier sont acceptes (cumul, sans ecrasement).
        self.course_descriptions_fr = self._load_translation_map(
            BASE_DIR / "data/processed/course_descriptions_fr.csv", "course_id", "description_fr")
        self.course_names_fr = {}

        for path in COURSE_NAME_FR_PATHS:

            for course_id, name_fr in self._load_translation_map(
                path, "course_id", "name_fr"
            ).items():

                self.course_names_fr.setdefault(course_id, name_fr)

        self.disciplines_fr = self._load_translation_map(
            DISCIPLINE_FR_PATH, "field_zh", "field_fr"
        )

        print(
            f"Translations: {len(self.course_names_fr)} titres FR, "
            f"{len(self.disciplines_fr)} disciplines FR"
        )

        # Perimetre pedagogique et linguistique M2 SIE (Phase 7). Construit
        # uniquement a partir des metadonnees reelles et des traductions
        # existantes ; filtre partage par tous les modeles (groupes A et B).
        print("Evaluating M2 SIE pedagogical and linguistic eligibility...")

        self.eligible_courses, self.eligibility_stats = (
            pedagogy.evaluate_catalog(self.metadata, self.course_names_fr)
        )
        self.eligible_course_ids = set(self.eligible_courses.keys())

        print(
            f"M2 SIE eligible catalog: {len(self.eligible_course_ids)}"
            f"/{len(self.metadata)} cours"
        )

        print("Loading TF-IDF content features...")

        # Matrice TF-IDF (cours x termes), alignee sur l'ordre des cours MF
        tfidf = load_npz(TFIDF_PATH).tocsr().astype(np.float32)

        mapping = pd.read_csv(
            TFIDF_MAPPING_PATH,
            dtype={"course_id": str}
        )

        mapping_by_id = dict(
            zip(mapping["course_id"], mapping["idx"].astype(int))
        )

        n_courses = len(self.course_to_idx)

        aligned_rows = [
            mapping_by_id.get(self.idx_to_course[i])
            for i in range(n_courses)
        ]

        # On conserve uniquement les cours presents dans le mapping TF-IDF
        valid_rows = [
            (i, r) for i, r in enumerate(aligned_rows)
            if r is not None
        ]

        self.content_matrix = tfidf[[r for _, r in valid_rows]].tocsr()

        # Table de correspondance position MF -> ligne de la matrice contenu
        self.content_row_of = {
            i: pos for pos, (i, _) in enumerate(valid_rows)
        }

        print(
            f"Content matrix: {self.content_matrix.shape} "
            f"({len(self.content_row_of)}/{n_courses} cours alignes)"
        )

        # Precalcul (cold-start) : lignes de contenu par discipline, pour
        # construire un profil TF-IDF a partir des themes d'onboarding.
        # Seuls les cours eligibles M2 SIE alimentent ces profils.
        self.discipline_content_rows = {}
        self.course_themes = {}

        for course_id, idx in self.course_to_idx.items():

            if course_id not in self.eligible_course_ids:
                continue

            themes = self._detect_course_themes(course_id)

            if not themes:
                continue

            self.course_themes[course_id] = themes

            row = self.content_row_of.get(idx)

            if row is None:
                continue

            for discipline in themes:

                self.discipline_content_rows.setdefault(
                    discipline, []
                ).append(row)

        # Seuls les themes rattaches a au moins un cours eligible classable
        # sont proposes a l'onboarding (les autres resteraient sans effet).
        self.available_themes = [
            theme for theme in THEME_CATALOG
            if self.discipline_content_rows.get(theme)
        ]

        # Cours eligibles effectivement classables par les modeles (espace MF).
        self.eligible_rankable_ids = {
            course_id
            for course_id in self.eligible_course_ids
            if course_id in self.course_to_idx
        }

        print(
            f"M2 SIE eligible rankable: {len(self.eligible_rankable_ids)}"
            f"/{n_courses} cours de l'espace des modeles"
        )

        self.ann = None
        if os.getenv("MOOCCUBEX_ANN","1") == "1":
            self._prepare_ann()
        print("Recommender service ready!")

    def _prepare_ann(self):
        """Tour cours exportée hors ligne. Aucun vecteur étudiant distribué."""
        try:
            import faiss
            with np.load(BASE_DIR / "deployment/tower.npz") as data:
                courses = data["courses"].tolist()
                vectors = np.ascontiguousarray(data["vectors"], dtype="float32")
            if len(set(courses)) != len(courses) or set(courses) != set(self.course_to_idx):
                raise ValueError("Mapping incompatible")
            if vectors.shape != (len(courses),64) or not np.isfinite(vectors).all():
                raise ValueError("Vecteurs incompatibles")
            self.tower_ids = {course:i for i,course in enumerate(courses)}
            self.tower_vectors = vectors
            self.ann_ids = [c for c in courses if c in self.eligible_course_ids]
            index = faiss.IndexHNSWFlat(64,24,faiss.METRIC_INNER_PRODUCT)
            index.hnsw.efSearch = 80
            index.add(vectors[[self.tower_ids[c] for c in self.ann_ids]])
            self.ann = index
        except (ImportError, OSError, KeyError, ValueError, RuntimeError) as err:
            print("Repli MF + contenu :",type(err).__name__)

    def _retrieve_ann(self, weights, excluded, size):
        if self.ann is None:
            return []
        recent = [(self.tower_ids[c],w) for c,w in weights.items()
                  if c in self.tower_ids and w>0]
        if not recent:
            return []
        vector = sum(self.tower_vectors[i]*w for i,w in recent)
        norm = np.linalg.norm(vector)
        if norm < 1e-8:
            return []
        excluded = set(excluded or ())
        count = min(len(self.ann_ids),size+len(excluded))
        if count == 0:
            return []
        _, ids = self.ann.search(np.asarray([vector/norm],dtype="float32"),count)
        return [self.ann_ids[i] for i in ids[0] if i>=0 and self.ann_ids[i] not in excluded][:size]

    # -------------------------------------------------
    # UTILITAIRE : TRADUCTIONS (AFFICHAGE)
    # -------------------------------------------------

    @staticmethod
    def _load_translation_map(path, key_col, value_col):
        """Charge un fichier de correspondance Zh -> Fr (vide si absent)."""

        if not path.exists():
            return {}

        table = pd.read_csv(path, dtype=str, encoding="utf-8-sig")

        table = table.dropna(subset=[key_col, value_col])

        return dict(zip(table[key_col], table[value_col]))

    def _detect_course_themes(self, course_id):
        """Themes d'un cours eligible : metadonnee `field` + mots-cles du titre.

        La colonne `field` est absente pour une grande partie des cours
        eligibles ; les mots-cles du titre original et de sa traduction
        permettent de rattacher le cours a un theme sans inventer de donnee.
        """

        info = self.metadata.get(course_id, {})
        themes = set()

        field = info.get("field")

        if isinstance(field, str) and field:
            themes |= {
                token.strip()
                for token in field.split("|")
                if token.strip() in THEME_CATALOG
            }

        text = " ".join(
            part
            for part in (info.get("name"), self.course_names_fr.get(course_id))
            if isinstance(part, str)
        ).lower()

        if text:
            for theme, keywords in THEME_TITLE_KEYWORDS.items():
                if any(keyword.lower() in text for keyword in keywords):
                    themes.add(theme)

        return themes

    def _translate_field(self, field):
        """Traduit en francais une liste de disciplines (separee par '|')."""

        if not isinstance(field, str) or not field:
            return field

        parts = [p.strip() for p in field.split("|") if p.strip()]

        return " | ".join(
            self.disciplines_fr.get(p, p) for p in parts
        )

    # -------------------------------------------------
    # UTILITAIRE : CONSTRUIRE UNE RECOMMANDATION
    # -------------------------------------------------

    def _build_recommendation(self, course_id, score):

        info = self.metadata.get(course_id, {})

        field = info.get("field")

        if field is None or (
            isinstance(field, float) and field != field
        ):
            inferred = self.course_themes.get(course_id) or set()
            field = " | ".join(
                THEME_CATALOG[theme]
                for theme in THEME_CATALOG
                if theme in inferred
            ) or "Non renseigné"
        else:
            # Affichage en francais (repli automatique : valeur d'origine).
            field = self._translate_field(field)

        # Titre en francais si la traduction est disponible, sinon original,
        # sinon « Titre non disponible » (regle d'affichage imposee).
        original_name = info.get("name")

        if not isinstance(original_name, str) or not original_name.strip():
            original_name = None

        translated_name = self.course_names_fr.get(course_id)

        name = translated_name or original_name

        if not isinstance(name, str) or not name.strip():
            name = MISSING_COURSE_TITLE

        eligibility = self.eligible_courses.get(course_id) or {}

        domains_fr = [
            pedagogy.DOMAIN_LABELS.get(key, key)
            for key in eligibility.get("domains", [])
        ]

        about = self.course_descriptions_fr.get(course_id) or info.get("about")

        if isinstance(about, str):
            about = " ".join(about.split())
            if not about:
                about = None
            elif len(about) > 240:
                about = about[:237].rstrip() + "..."
        else:
            about = None

        return {
            "course_id": course_id,
            "name": name,
            # Titre d'origine conserve : la traduction ne remplace jamais
            # l'identifiant ni le titre source (regle du cahier des charges).
            "name_original": original_name,
            "title_translated": bool(translated_name),
            # Langue REELLE du contenu (deduite de l'ecriture du titre
            # d'origine) : "zh" pour le chinois, "und" si indeterminee.
            "content_language": "zh" if _looks_chinese(original_name) else "und",
            "field": field,
            # Description courte d'origine si la metadonnee en fournit une
            # (jamais inventee ni traduite automatiquement).
            "description": about,
            "description_translated": course_id in self.course_descriptions_fr,
            # Domaines M2 SIE attestes par les metadonnees reelles du cours.
            "m2_sie_domains": domains_fr,
            "score": round(float(score), 4)
        }

    # -------------------------------------------------
    # PROFIL DYNAMIQUE (FOLD-IN + RECENCE + THEMES)
    # -------------------------------------------------

    @staticmethod
    def _normalize_vector(vector):
        """Normalisation L2 d'un vecteur latent (None si nul)."""

        if vector is None:
            return None

        array = np.asarray(vector, dtype=np.float32)
        norm = float(np.linalg.norm(array))

        if norm <= 0:
            return None

        return (array / norm).astype(np.float32)

    @staticmethod
    def _recent_blend_weight(total_weight, cap=0.75):
        """Poids des interactions recentes, croissant avec leur volume.

        Un simple clic (0.3) modifie legerement le profil ; une completion
        ou une bonne evaluation (3.0) compte environ pour moitie ; plusieurs
        signaux convergent sans jamais effacer completement le profil appris.
        """

        total_weight = max(0.0, float(total_weight or 0.0))

        if total_weight <= 0:
            return 0.0

        return min(cap, total_weight / (total_weight + 3.0))

    def _blend_user_vectors(self, base_vector, folded_vector, total_weight):
        """Combine embedding appris et fold-in recent (sans reentrainement)."""

        if folded_vector is None:
            return base_vector

        if base_vector is None:
            return self._normalize_vector(folded_vector)

        beta = self._recent_blend_weight(total_weight)
        blended = (
            (1.0 - beta) * np.asarray(base_vector, dtype=np.float32)
            + beta * np.asarray(folded_vector, dtype=np.float32)
        )

        return self._normalize_vector(blended)

    @staticmethod
    def _blend_normalized_scores(base_scores, extra_scores, extra_weight):
        """Melange pondere de deux vecteurs de scores normalises min-max."""

        base_norm = RecommenderService._minmax(base_scores)
        extra_norm = RecommenderService._minmax(extra_scores)
        return (
            (1.0 - extra_weight) * base_norm
            + extra_weight * extra_norm
        ).astype(np.float32)

    def _theme_content_profile(self, themes):
        """Profil TF-IDF moyen des cours rattaches aux themes choisis."""

        rows = []

        for theme in set(themes or ()):
            rows.extend(self.discipline_content_rows.get(theme, []))

        return self._content_profile_from_rows(rows)

    def _theme_prior_weight(self, total_positive_weight):
        """Poids du profil thematique face aux interactions recentes.

        Les themes choisis restent une preference active ; leur influence
        diminue progressivement a mesure que les interactions recentes
        deviennent nombreuses (sans jamais disparaitre).
        """

        total = max(0.0, float(total_positive_weight or 0.0))
        return max(0.15, min(0.80, 1.0 / (1.0 + total / 2.5)))

    # -------------------------------------------------
    # MODELE PERSONNALISE (MATRIX FACTORIZATION)
    # -------------------------------------------------

    def _recommend_personalized(
        self,
        user_id,
        top_k,
        exclude=None,
        interaction_profile=None,
        themes=None
    ):

        user_idx = self.user_to_idx[user_id]

        base_vector = self.user_embeddings[user_idx]

        positive_weights = dict(
            (interaction_profile or {}).get("positive_items") or {}
        )
        negative_items = set(
            (interaction_profile or {}).get("negative_items") or ()
        )

        folded = self._fold_in_user_vector(positive_weights)
        user_vector = self._blend_user_vectors(
            base_vector,
            folded,
            sum(positive_weights.values()),
        )

        scores = (
            self.course_embeddings @ user_vector + self.course_bias
        ).astype(np.float32)

        # Centres d'interet actuels : profil de contenu thematique melange
        # au score MF (sans reentrainement). L'historique appris reste
        # majoritaire ; les themes choisis restent actifs.
        theme_scores = self._theme_content_scores(themes)

        if theme_scores is not None:
            scores = (
                0.65 * self._minmax(scores)
                + 0.35 * self._minmax(theme_scores)
            ).astype(np.float32)

        scores = self._apply_negative_penalty(scores, negative_items)

        order = np.argsort(-scores)

        seen_courses = set(self.user_history.get(user_id, set()))

        if exclude:
            seen_courses |= set(exclude)

        recommendations = []

        for idx in order:

            course_id = self.idx_to_course.get(int(idx))

            if (
                course_id is None
                or course_id in seen_courses
                or course_id not in self.eligible_course_ids
            ):
                continue

            recommendations.append(
                self._build_recommendation(
                    course_id,
                    scores[int(idx)]
                )
            )

            if len(recommendations) >= top_k:
                break

        return recommendations

    # -------------------------------------------------
    # MODELE TEMOIN (POPULARITE)
    # -------------------------------------------------

    def _recommend_popularity(self, user_id, top_k, exclude=None):

        seen_courses = set(self.user_history.get(user_id, set()))

        if exclude:
            seen_courses |= set(exclude)

        recommendations = []

        for course_id in self.popular_ranking:

            if (
                course_id in seen_courses
                or course_id not in self.eligible_course_ids
            ):
                continue

            recommendations.append(
                self._build_recommendation(
                    course_id,
                    self.popularity_scores.get(course_id, 0.0)
                )
            )

            if len(recommendations) >= top_k:
                break

        return recommendations

    # -------------------------------------------------
    # MODELE HYBRIDE (FUSION MF + CONTENU TF-IDF)
    # -------------------------------------------------

    @staticmethod
    def _minmax(values):
        """Normalisation min-max d'un vecteur de scores."""

        vmin = float(values.min())
        vmax = float(values.max())

        if vmax > vmin:
            return (values - vmin) / (vmax - vmin)

        return np.zeros_like(values)

    def _content_profile_from_rows(self, rows, weights=None):
        """Profil TF-IDF : moyenne (ponderee) de lignes de contenu."""

        if not rows:
            return None

        block = np.asarray(
            self.content_matrix[rows].todense(), dtype=np.float32
        )

        if weights is None:
            profile = block.mean(axis=0)
        else:
            weights = np.asarray(weights, dtype=np.float32)
            total = float(weights.sum())
            if total <= 0:
                return None
            profile = (block * weights[:, None]).sum(axis=0) / total

        if not np.any(profile):
            return None

        return profile.astype(np.float32)

    def _content_profile_history(self, user_id):
        """Profil TF-IDF construit sur l'historique d'ENTRAINEMENT."""

        history_rows = [
            self.content_row_of[self.course_to_idx[c]]
            for c in self.user_history.get(user_id, set())
            if c in self.course_to_idx
            and self.course_to_idx[c] in self.content_row_of
        ]

        return self._content_profile_from_rows(history_rows)

    def _content_scores(self, user_id):
        """Score de contenu : similarite cosinus au profil TF-IDF (historique).

        Le profil est construit a partir de l'historique d'ENTRAINEMENT (train),
        et non du test : aucune fuite temporelle.
        """

        profile = self._content_profile_history(user_id)

        if profile is None:
            return None

        return np.asarray(
            self.content_matrix @ profile
        ).ravel().astype(np.float32)

    def _hybrid_content_scores(
        self,
        user_id,
        positive_weights,
        themes
    ):
        """Score de contenu hybride : historique + interactions + themes.

        - historique d'entrainement : profil de base (U_ connus) ;
        - interactions recentes positives : profil fold-in pondere ;
        - themes actuellement choisis : prior thematique dont le poids
          decroit a mesure que les interactions recentes s'accumulent.

        Retourne ``(scores, profil_pour_explication)``.
        """

        total_weight = float(sum((positive_weights or {}).values()))
        history_profile = self._content_profile_history(user_id)
        dynamic_profile = self._fold_in_content_profile(positive_weights)
        theme_profile = self._theme_content_profile(themes)

        history_scores = (
            np.asarray(self.content_matrix @ history_profile)
            .ravel().astype(np.float32)
            if history_profile is not None else None
        )
        dynamic_scores = (
            np.asarray(self.content_matrix @ dynamic_profile)
            .ravel().astype(np.float32)
            if dynamic_profile is not None else None
        )
        theme_scores = (
            np.asarray(self.content_matrix @ theme_profile)
            .ravel().astype(np.float32)
            if theme_profile is not None else None
        )

        scores = history_scores
        explanation_profile = history_profile

        if dynamic_scores is not None and scores is not None:
            dynamic_weight = self._recent_blend_weight(total_weight)
            scores = self._blend_normalized_scores(
                scores, dynamic_scores, dynamic_weight
            )
        elif dynamic_scores is not None:
            scores = dynamic_scores

        if dynamic_profile is not None:
            explanation_profile = dynamic_profile

        if theme_scores is not None:
            theme_weight = self._theme_prior_weight(total_weight)
            if scores is not None:
                scores = self._blend_normalized_scores(
                    scores, theme_scores, theme_weight
                )
            else:
                scores = theme_scores
            if explanation_profile is None:
                explanation_profile = theme_profile

        return scores, explanation_profile

    def _recommend_hybrid(
        self,
        user_id,
        top_k,
        alpha=None,
        exclude=None,
        interaction_profile=None,
        themes=None
    ):
        """
        Fusionne le score collaboratif (Matrix Factorization) et le
        score de contenu (similarite TF-IDF au profil de l'utilisateur).

        Profil dynamique sans reentrainement : embedding appris + fold-in des
        interactions recentes (positif), contenu historique + interactions +
        themes, et penalite des cours mal notes.

        score = alpha * MF_normalise + (1 - alpha) * contenu_normalise
        """

        if alpha is None:
            alpha = HYBRID_ALPHA

        user_idx = self.user_to_idx[user_id]
        base_vector = self.user_embeddings[user_idx]

        positive_weights = dict(
            (interaction_profile or {}).get("positive_items") or {}
        )
        negative_items = set(
            (interaction_profile or {}).get("negative_items") or ()
        )

        folded = self._fold_in_user_vector(positive_weights)
        user_vector = self._blend_user_vectors(
            base_vector,
            folded,
            sum(positive_weights.values()),
        )

        mf_scores = (
            self.course_embeddings @ user_vector
            + self.course_bias
        ).astype(np.float32)

        mf_norm = self._minmax(mf_scores)

        content, _profile = self._hybrid_content_scores(
            user_id, positive_weights, themes
        )

        if content is None:
            combined = mf_norm
        else:
            combined = (
                alpha * mf_norm
                + (1 - alpha) * self._minmax(content)
            ).astype(np.float32)

        combined = self._apply_negative_penalty(combined, negative_items)

        seen_courses = set(self.user_history.get(user_id, set()))

        if exclude:
            seen_courses |= set(exclude)

        order = np.argsort(-combined)

        recommendations = []

        for idx in order:

            course_id = self.idx_to_course.get(int(idx))

            if (
                course_id is None
                or course_id in seen_courses
                or course_id not in self.eligible_course_ids
            ):
                continue

            recommendations.append(
                self._build_recommendation(course_id, combined[int(idx)])
            )

            if len(recommendations) >= top_k:
                break

        return recommendations

    # -------------------------------------------------
    # FOLD-IN UTILISATEUR (PERSONNALISATION PROGRESSIVE)
    # -------------------------------------------------

    def _fold_in_user_vector(self, positive_weights):
        """Vector latent d'un nouvel utilisateur par *fold-in*.

        L'utilisateur est place dans l'espace latent MF existant comme moyenne
        ponderee des embeddings des cours avec lesquels il a interagi
        POSITIVEMENT. Les embeddings items sont FIGES : aucun reentrainement,
        aucune modification des mappings historiques. Retourne None si aucun
        cours n'est represente dans l'espace MF.
        """

        accumulator = None
        total_weight = 0.0

        for course_id, weight in (positive_weights or {}).items():

            idx = self.course_to_idx.get(course_id)

            if idx is None or weight <= 0:
                continue

            contribution = (
                self.course_embeddings[idx].astype(np.float64) * float(weight)
            )

            accumulator = (
                contribution if accumulator is None
                else accumulator + contribution
            )

            total_weight += float(weight)

        if accumulator is None or total_weight <= 0:
            return None

        vector = accumulator / total_weight
        norm = float(np.linalg.norm(vector))

        if norm <= 0:
            return None

        return (vector / norm).astype(np.float32)

    def _fold_in_content_profile(self, positive_weights):
        """Profil TF-IDF pondere construit sur les interactions reelles."""

        rows, weights = [], []

        for course_id, weight in (positive_weights or {}).items():

            idx = self.course_to_idx.get(course_id)

            if idx is None or weight <= 0:
                continue

            row = self.content_row_of.get(idx)

            if row is None:
                continue

            rows.append(row)
            weights.append(float(weight))

        return self._content_profile_from_rows(rows, weights or None)

    def _apply_negative_penalty(self, combined, negative_items, penalty=0.2):
        """Penalise les cours proches des cours explicitement mal notes."""

        if not negative_items:
            return combined

        negative_vector = self._fold_in_user_vector(
            {course_id: 1.0 for course_id in negative_items}
        )

        if negative_vector is None:
            return combined

        similarity = self.course_embeddings @ negative_vector

        return combined - penalty * self._minmax(similarity)

    def _topk_from_scores(self, scores, top_k, exclude=None):
        """Selectionne les top_k cours a partir d'un vecteur de scores."""

        seen_courses = set()

        if exclude:
            seen_courses |= set(exclude)

        recommendations = []

        for idx in np.argsort(-scores):

            course_id = self.idx_to_course.get(int(idx))

            if (
                course_id is None
                or course_id in seen_courses
                or course_id not in self.eligible_course_ids
            ):
                continue

            recommendations.append(
                self._build_recommendation(course_id, scores[int(idx)])
            )

            if len(recommendations) >= top_k:
                break

        return recommendations

    # -------------------------------------------------
    # EXPLICABILITE (XAI) FONDEE SUR LES SIGNAUX REELS
    # -------------------------------------------------

    def _explain_course(self, course, context):
        """Justifications simples, fidees aux signaux reellement utilises.

        Les libelles sont destines aux etudiants : aucune mention de score,
        d'embedding, de lambda ni de nom technique de strategie. Chaque raison
        n'est ajoutee que si le signal correspondant a effectivement servi :
        - theme : cours rattache a un centre d'interet choisi (hors temoin) ;
        - similarite : proximite de contenu avec des cours apprecies/consultes
          (uniquement pour le modele hybride) ;
        - popularite : uniquement pour le groupe temoin / repli popularite ;
        - decouverte : cours reellement introduit par la diversification MMR
          hors des centres d'interet.
        """

        reasons = []

        course_id = course["course_id"]

        disciplines = set(self.course_themes.get(course_id) or ())

        strategy = context.get("strategy")
        is_popularity = bool(
            context.get("is_popularity_model")
            or strategy == "popularity"
        )

        themes = set(context.get("themes") or ())
        matched = set() if is_popularity else (disciplines & themes)
        interest_match = bool(matched)

        if interest_match:
            reasons.append(
                {
                    "type": "theme",
                    "detail": "Ce cours correspond à vos centres d'intérêt."
                }
            )

        similar_added = False
        profile = context.get("content_profile")

        if (
            not is_popularity
            and profile is not None
            and strategy in ("mf_tfidf", "mf_foldin_tfidf", "mf_foldin_tfidf_hnsw")
        ):

            row = self.content_row_of.get(self.course_to_idx.get(course_id))

            if row is not None:

                best_similarity = 0.0
                best_liked = None

                candidate_vector = np.asarray(
                    self.content_matrix[row].todense()
                ).ravel()

                for liked_id in context.get("liked_courses") or ():

                    liked_idx = self.course_to_idx.get(liked_id)

                    if liked_idx is None:
                        continue

                    liked_row = self.content_row_of.get(liked_idx)

                    if liked_row is None:
                        continue

                    liked_vector = np.asarray(
                        self.content_matrix[liked_row].todense()
                    ).ravel()

                    denominator = (
                        np.linalg.norm(candidate_vector)
                        * np.linalg.norm(liked_vector)
                    )

                    if denominator <= 0:
                        continue

                    similarity = float(
                        np.dot(candidate_vector, liked_vector) / denominator
                    )

                    if similarity > best_similarity:
                        best_similarity = similarity
                        best_liked = liked_id

                if best_liked is not None and best_similarity >= 0.15:

                    if context.get("recent_liked"):
                        detail = (
                            "Similaire aux cours que vous avez appréciés."
                        )
                    else:
                        detail = (
                            "Similaire aux cours que vous avez consultés."
                        )

                    reasons.append({"type": "similar", "detail": detail})
                    similar_added = True

        if is_popularity and not similar_added:
            reasons.append(
                {
                    "type": "popularity",
                    "detail": "Un cours populaire auprès des apprenants."
                }
            )

        diversified = course_id in (
            context.get("mmr_diversified_ids") or set()
        )

        if diversified and not interest_match and not similar_added:
            reasons.append(
                {
                    "type": "discovery",
                    "detail": "Pour découvrir un nouveau domaine."
                }
            )

        if not reasons:

            if strategy == "tfidf_themes":
                reasons.append(
                    {
                        "type": "theme",
                        "detail": "Ce cours correspond à vos centres d'intérêt."
                    }
                )
            elif context.get("has_activity") and not is_popularity:
                reasons.append(
                    {
                        "type": "profile",
                        "detail": (
                            "Recommandé à partir de votre activité sur la "
                            "plateforme."
                        )
                    }
                )
            else:
                reasons.append(
                    {"type": "generic", "detail": "Sélectionné pour vous."}
                )

        return reasons

    # -------------------------------------------------
    # COLD-START : PROFIL TF-IDF A PARTIR DES THEMES
    # -------------------------------------------------

    def _theme_content_scores(self, themes):
        """Score de contenu (cold-start) fonde sur les themes d'onboarding.

        Un nouvel etudiant ne possede pas d'historique de consultation : on
        construit son profil TF-IDF a partir de la moyenne des vecteurs de
        contenu des cours rattaches aux disciplines (themes) qu'il a choisies.
        """

        themes = set(themes or ())

        if not themes:
            return None

        rows = []

        for theme in themes:
            rows.extend(self.discipline_content_rows.get(theme, []))

        if not rows:
            return None

        profile = np.asarray(
            self.content_matrix[rows].mean(axis=0)
        ).ravel()

        if not np.any(profile):
            return None

        return np.asarray(
            self.content_matrix @ profile
        ).ravel().astype(np.float32)

    def _recommend_by_themes(self, user_id, top_k, themes, exclude=None):
        """Recommandation cold-start pour un profil sans embedding MF.

        Retourne `(recommandations, strategie)`. Si aucun theme exploitable
        n'est disponible, repli sur la popularite (toujours exclue des cours
        deja consultes).
        """

        content = self._theme_content_scores(themes)

        if content is None:
            return (
                self._recommend_popularity(user_id, top_k, exclude=exclude),
                "popularity"
            )

        seen_courses = set(self.user_history.get(user_id, set()))

        if exclude:
            seen_courses |= set(exclude)

        order = np.argsort(-content)

        recommendations = []

        for idx in order:

            course_id = self.idx_to_course.get(int(idx))

            if (
                course_id is None
                or course_id in seen_courses
                or course_id not in self.eligible_course_ids
            ):
                continue

            recommendations.append(
                self._build_recommendation(course_id, content[int(idx)])
            )

            if len(recommendations) >= top_k:
                break

        return recommendations, "tfidf_themes"

    # -------------------------------------------------
    # DIVERSIFICATION MMR (MAXIMAL MARGINAL RELEVANCE)
    # -------------------------------------------------

    def _mmr_rerank(self, candidates, top_k, lambda_param):
        """
        Re-classe les candidats selon le compromis
        pertinence / diversite (MMR).

        MMR = argmax [ lambda * pertinence - (1 - lambda) * similarite_max ]
        lambda = 1 -> classement par pertinence seule (pas de diversite)
        lambda = 0 -> diversite maximale
        """

        if lambda_param >= 1.0 or len(candidates) <= 1:
            return candidates[:top_k]

        # Pertinence normalisee (min-max) sur le vivier de candidats
        scores = np.array(
            [c["score"] for c in candidates],
            dtype=np.float32
        )

        score_min = float(scores.min())
        score_max = float(scores.max())

        if score_max > score_min:
            relevance = (scores - score_min) / (score_max - score_min)
        else:
            relevance = np.ones_like(scores)

        # Embeddings normalises des candidats (None si cours inconnu)
        embeddings = []

        for candidate in candidates:
            idx = self.course_to_idx.get(candidate["course_id"])
            embeddings.append(
                self.course_embeddings[idx]
                if idx is not None else None
            )

        selected = []
        selected_positions = []
        remaining = list(range(len(candidates)))

        while remaining and len(selected) < top_k:

            best_position = None
            best_value = None

            for position in remaining:

                relevance_value = float(relevance[position])

                embedding = embeddings[position]

                if selected_positions and embedding is not None:

                    similarities = [
                        float(np.dot(embedding, embeddings[pos]))
                        for pos in selected_positions
                        if embeddings[pos] is not None
                    ]

                    diversity_value = max(similarities) if similarities else 0.0

                else:
                    diversity_value = 0.0

                mmr_value = (
                    lambda_param * relevance_value
                    - (1 - lambda_param) * diversity_value
                )

                if best_value is None or mmr_value > best_value:
                    best_value = mmr_value
                    best_position = position

            selected.append(candidates[best_position])
            selected_positions.append(best_position)
            remaining.remove(best_position)

        return selected

    # -------------------------------------------------
    # BOOST PAR THEME (ONBOARDING)
    # -------------------------------------------------

    def _apply_theme_boost(self, candidates, themes):

        if not themes:
            return candidates

        themes = set(themes)

        for candidate in candidates:

            disciplines = set(
                self.course_themes.get(candidate["course_id"]) or ()
            )

            if disciplines & themes:

                candidate["score"] = round(
                    float(candidate["score"]) * (1 + THEME_BOOST), 4
                )

        candidates.sort(key=lambda c: c["score"], reverse=True)

        return candidates

    # -------------------------------------------------
    # DIVERSITE INTRA-LISTE (ILD)
    # -------------------------------------------------

    def intra_list_diversity(self, course_ids):
        """Diversite intra-liste : 1 - similarite cosinus moyenne."""

        vectors = [
            self.course_embeddings[self.course_to_idx[cid]]
            for cid in course_ids
            if cid in self.course_to_idx
        ]

        if len(vectors) < 2:
            return 0.0

        matrix = np.array(vectors, dtype=np.float32)

        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        matrix = matrix / norms

        similarities = matrix @ matrix.T

        n = len(vectors)
        upper = np.triu_indices(n, k=1)

        return round(float(np.mean(1 - similarities[upper])), 4)

    # -------------------------------------------------
    # POINT D'ENTREE PUBLIC
    # -------------------------------------------------

    def recommend(self, *args, **kwargs):
        """Compatibilite : renvoie uniquement la liste des recommandations."""

        results, _meta = self.recommend_with_meta(*args, **kwargs)

        return results

    def _cold_start_hybrid(
        self,
        user_id,
        pool_size,
        themes,
        positive_weights,
        negative_items,
        exclude_course_ids
    ):
        """Cold-start du modele hybride (Phase 4).

        Priorite :
        1. fold-in MF sur les interactions REELLES positives ;
        2. sinon TF-IDF thematique fonde sur les themes d'onboarding.

        Retourne ``(candidats, strategie, profil_contenu, used_fold_in)``.
        """

        folded = self._fold_in_user_vector(positive_weights)

        if folded is not None:

            total_weight = float(sum((positive_weights or {}).values()))
            dynamic_profile = self._fold_in_content_profile(positive_weights)
            theme_profile = self._theme_content_profile(themes)

            mf_scores = (
                self.course_embeddings @ folded + self.course_bias
            ).astype(np.float32)
            mf_norm = self._minmax(mf_scores)

            content_scores = None
            content_profile = None

            if dynamic_profile is not None:

                content_profile = dynamic_profile
                dynamic_scores = np.asarray(
                    self.content_matrix @ dynamic_profile
                ).ravel().astype(np.float32)

                if theme_profile is not None:
                    theme_scores = np.asarray(
                        self.content_matrix @ theme_profile
                    ).ravel().astype(np.float32)
                    content_scores = self._blend_normalized_scores(
                        dynamic_scores,
                        theme_scores,
                        self._theme_prior_weight(total_weight),
                    )
                else:
                    content_scores = dynamic_scores

            elif theme_profile is not None:

                content_profile = theme_profile
                content_scores = np.asarray(
                    self.content_matrix @ theme_profile
                ).ravel().astype(np.float32)

            if content_scores is not None:

                combined = (
                    HYBRID_ALPHA * mf_norm
                    + (1 - HYBRID_ALPHA) * self._minmax(content_scores)
                ).astype(np.float32)
                strategy = "mf_foldin_tfidf"

            else:
                combined = mf_norm
                strategy = "mf_foldin"

            combined = self._apply_negative_penalty(combined, negative_items)

            try:
                ann_pool = self._retrieve_ann(positive_weights, exclude_course_ids, 2*pool_size)
            except RuntimeError:
                ann_pool = []
            if len(ann_pool) >= pool_size:
                ranked = sorted(ann_pool, key=lambda c: -combined[self.course_to_idx[c]])
                candidates = [self._build_recommendation(c, combined[self.course_to_idx[c]])
                              for c in ranked[:pool_size]]
                strategy += "_hnsw"
            else:
                candidates = self._topk_from_scores(combined, pool_size, exclude_course_ids)

            return candidates, strategy, content_profile, True

        # Aucune interaction exploitable : repli sur le contenu thematique.
        candidates, strategy = self._recommend_by_themes(
            user_id, pool_size, themes, exclude=exclude_course_ids
        )

        theme_profile = None

        if strategy == "tfidf_themes":

            rows = []

            for theme in set(themes or ()):
                rows.extend(self.discipline_content_rows.get(theme, []))

            theme_profile = self._content_profile_from_rows(rows)

        return candidates, strategy, theme_profile, False

    def recommend_with_meta(
        self,
        user_id,
        model_name=MODEL_PERSONALIZED,
        top_k=10,
        lambda_param=1.0,
        candidate_pool=50,
        themes=None,
        exclude_course_ids=None,
        interaction_profile=None
    ):
        """Recommandations + metadonnees (cold-start, strategie reellement usee).

        Personnalisation progressive (Phase 4) pour les utilisateurs sans
        embedding MF individuel (comptes `STU_`) :

        1. interactions reelles positives -> FOLD-IN dans l'espace latent MF
           (moyenne ponderee des embeddings items FIGES), strategie
           `mf_foldin` / `mf_foldin_tfidf` ;
        2. sinon themes d'onboarding -> TF-IDF thematique (`tfidf_themes`) ;
        3. sinon -> popularite (`popularity`).

        Une strategie TF-IDF n'est JAMAIS presentee comme une personnalisation
        MF : le champ `strategy` reflete la methode reellement appliquee.
        """

        # Un utilisateur sans embedding MF individuel est en cold-start.
        has_mf = user_id in self.user_to_idx

        cold_start = not has_mf

        # lambda borne dans [0, 1]
        lambda_param = float(min(1.0, max(0.0, lambda_param)))

        # Profil dynamique (interactions reelles) — Phase 4.
        positive_weights = dict(
            (interaction_profile or {}).get("positive_items") or {}
        )
        negative_items = set(
            (interaction_profile or {}).get("negative_items") or ()
        )
        positive_weight_total = float(sum(positive_weights.values()))

        # Le temoin popularite n'utilise NI themes, NI interactions : le vivier
        # reste la liste de popularite (simple elargissement si MMR actif).
        # Les modeles personnalises elargissent toujours le vivier pour que
        # themes / interactions puissent faire entrer de nouveaux cours.
        if model_name == MODEL_POPULARITY:
            pool_size = (
                max(top_k, candidate_pool)
                if lambda_param < 1.0 else top_k
            )
        else:
            pool_size = max(top_k, candidate_pool)

        content_profile = None
        used_fold_in = False
        profile_mode = "popularity_control"

        if model_name == MODEL_POPULARITY:

            candidates = self._recommend_popularity(
                user_id, pool_size, exclude=exclude_course_ids
            )
            strategy = MODEL_POPULARITY

        elif model_name == MODEL_HYBRID:

            if has_mf:
                candidates = self._recommend_hybrid(
                    user_id,
                    pool_size,
                    exclude=exclude_course_ids,
                    interaction_profile=interaction_profile,
                    themes=themes,
                )
                folded = self._fold_in_user_vector(positive_weights)
                used_fold_in = folded is not None
                dynamic_profile = self._fold_in_content_profile(
                    positive_weights
                )
                history_profile = self._content_profile_history(user_id)
                theme_profile = self._theme_content_profile(themes)
                content_profile = (
                    dynamic_profile or history_profile or theme_profile
                )
                strategy = (
                    "mf_tfidf"
                    if content_profile is not None
                    else "mf"
                )
                profile_mode = (
                    "foldin_recent" if used_fold_in else "mf_history"
                )
            else:
                (
                    candidates, strategy, content_profile, used_fold_in
                ) = self._cold_start_hybrid(
                    user_id, pool_size, themes, positive_weights,
                    negative_items, exclude_course_ids
                )
                profile_mode = (
                    "foldin_recent" if used_fold_in else strategy
                )

        else:  # MODEL_PERSONALIZED

            if has_mf:
                candidates = self._recommend_personalized(
                    user_id,
                    pool_size,
                    exclude=exclude_course_ids,
                    interaction_profile=interaction_profile,
                    themes=themes,
                )
                folded = self._fold_in_user_vector(positive_weights)
                used_fold_in = folded is not None
                strategy = "mf"
                profile_mode = (
                    "foldin_recent" if used_fold_in else "mf_history"
                )

            elif positive_weights:

                folded = self._fold_in_user_vector(positive_weights)

                if folded is not None:

                    scores = (
                        self.course_embeddings @ folded + self.course_bias
                    ).astype(np.float32)
                    scores = self._apply_negative_penalty(
                        scores, negative_items
                    )
                    candidates = self._topk_from_scores(
                        scores, pool_size, exclude_course_ids
                    )
                    strategy = "mf_foldin"
                    used_fold_in = True
                    profile_mode = "foldin_recent"

                else:
                    candidates, strategy = self._recommend_by_themes(
                        user_id, pool_size, themes, exclude=exclude_course_ids
                    )
                    content_profile = self._theme_content_profile(themes)
                    profile_mode = strategy

            else:
                candidates, strategy = self._recommend_by_themes(
                    user_id, pool_size, themes, exclude=exclude_course_ids
                )
                content_profile = self._theme_content_profile(themes)
                profile_mode = strategy

        if strategy == "tfidf_themes" and content_profile is None:
            content_profile = self._theme_content_profile(themes)

        # Priorisation des themes uniquement pour les modeles personnalises :
        # le groupe temoin (popularite) ne doit recevoir aucune personnalisation
        # accidentelle.
        if model_name != MODEL_POPULARITY:
            candidates = self._apply_theme_boost(candidates, themes)

        # Identifiants "naturels" (avant MMR), pour marquer la diversification.
        natural_top_ids = {c["course_id"] for c in candidates[:top_k]}

        if lambda_param < 1.0:
            results = self._mmr_rerank(candidates, top_k, lambda_param)
        else:
            results = candidates[:top_k]

        mmr_diversified_ids = {
            course["course_id"] for course in results
            if course["course_id"] not in natural_top_ids
        }

        # Contexte d'explicabilite (signaux reellement utilises).
        if model_name == MODEL_POPULARITY:
            liked_courses = []
        elif positive_weights:
            liked_courses = list(positive_weights.keys())
        else:
            liked_courses = list(self.user_history.get(user_id, ()))

        has_activity = bool(
            positive_weights
            or negative_items
            or self.user_history.get(user_id)
        )

        explanation_context = {
            "themes": themes,
            "liked_courses": liked_courses,
            "content_profile": content_profile,
            "recent_liked": bool(positive_weights),
            "has_activity": has_activity,
            "strategy": strategy,
            "is_popularity_model": model_name == MODEL_POPULARITY,
            "mmr_diversified_ids": mmr_diversified_ids,
        }

        for course in results:
            course["explanations"] = self._explain_course(
                course, explanation_context
            )

        meta = {
            "cold_start": cold_start,
            "has_mf_embedding": has_mf,
            "strategy": strategy,
            "model": model_name,
            "profile_mode": profile_mode,
            "recent_interactions_used": bool(
                used_fold_in or negative_items
            ) and model_name != MODEL_POPULARITY,
            "theme_boost_applied": bool(
                themes and model_name != MODEL_POPULARITY
            ),
            "n_positive_interactions": len(positive_weights),
            "n_negative_interactions": len(negative_items),
            "positive_interaction_weight": round(positive_weight_total, 4),
            # Filtre pedagogique/linguistique identique pour A (popularite)
            # et B (hybride) : tracabilite du perimetre reellement applique.
            "pedagogical_filter": self.get_pedagogy_summary(),
        }

        return results, meta

    # -------------------------------------------------
    # PERIMETRE PEDAGOGIQUE ET LINGUISTIQUE M2 SIE
    # -------------------------------------------------

    def get_pedagogy_summary(self):
        """Resume du filtre pedagogique/linguistique applique aux groupes A/B."""

        return {
            "applied": True,
            "policy": "m2_sie_pedagogical_and_linguistic_eligibility",
            "applies_to_groups": ["A", "B"],
            "target_domains": [
                domain["label"] for domain in pedagogy.TARGET_DOMAINS
            ],
            "catalog_size": len(self.metadata),
            "eligible_catalog_size": len(self.eligible_course_ids),
            "rankable_catalog_size": len(self.course_to_idx),
            "eligible_rankable_size": len(self.eligible_rankable_ids),
            "linguistic_rule": pedagogy.LINGUISTIC_RULE_LABEL,
        }

    def get_pedagogy_audit(self):
        """Audit detaille de l'eligibilite du catalogue reel (admin / preuve)."""

        stats = self.eligibility_stats

        return {
            "policy": "m2_sie_pedagogical_and_linguistic_eligibility",
            "applies_to_groups": ["A", "B"],
            "catalog_size": int(stats["catalog_size"]),
            "n_eligible_courses": len(self.eligible_course_ids),
            "n_eligible_rankable_courses": len(self.eligible_rankable_ids),
            "n_excluded_courses": int(stats["n_excluded"]),
            "excluded": dict(stats["excluded"]),
            "exclusion_labels": dict(pedagogy.EXCLUSION_LABELS),
            "linguistic_rule": stats["linguistic_rule"],
            "domains": pedagogy.domain_report(
                self.eligible_courses,
                stats["catalog_domain_counts"],
                self.course_to_idx,
            ),
            "source_metadata": "course_metadata_light(1).csv",
            "source_translations": "data/processed/course_names_fr.csv",
            "eligibility_basis": (
                "titre original (name) uniquement ; descriptions (about) "
                "non utilisees (texte generique/duplique dans le catalogue reel)"
            ),
            "no_invented_metadata": True,
        }


    # -------------------------------------------------
    # NOM D'AFFICHAGE D'UN COURS (ADMIN, TABLEAUX, DETAILS)
    # -------------------------------------------------

    def course_display_name(self, course_id):
        """Nom d'affichage d'un cours, sans modifier son identifiant.

        Ordre de priorite :
        1. traduction francaise (course_names_fr.csv) ;
        2. titre original (chinois) issu des metadonnees du cours ;
        3. « Titre non disponible » si aucune valeur exploitable.

        L'identifiant `course_id` (utilise par les modeles) n'est jamais
        modifie : seule l'etiquette affichee change.
        """

        if not course_id:
            return MISSING_COURSE_TITLE

        name = self.course_names_fr.get(course_id)

        if not name:

            name = self.metadata.get(course_id, {}).get("name")

        if not isinstance(name, str) or not name.strip():

            return MISSING_COURSE_TITLE

        return name

    def course_original_name(self, course_id):
        """Titre ORIGINAL (chinois) d'un cours, ou None s'il est absent.

        Permet d'afficher, a cote du titre francais, le titre source non
        traduit (le cahier des charges exige de conserver le titre original).
        """

        if not course_id:

            return None

        name = self.metadata.get(course_id, {}).get("name")

        if not isinstance(name, str) or not name.strip():

            return None

        return name


# Instance chargee au premier import du module
recommender = RecommenderService()


def course_display_name(course_id):
    """Raccourci module-level vers le nom d'affichage d'un cours."""

    return recommender.course_display_name(course_id)


def course_original_name(course_id):
    """Raccourci module-level vers le titre d'origine (chinois) d'un cours."""

    return recommender.course_original_name(course_id)
