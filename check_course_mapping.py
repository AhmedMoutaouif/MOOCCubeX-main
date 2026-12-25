
import pandas as pd
import torch

# 1. Charger les métadonnées
df = pd.read_csv("course_metadata_light(1).csv")
metadata_ids = set(df["course_id"].dropna().astype(str))

# 2. Charger le checkpoint
checkpoint = torch.load(
    "models/two_tower_model.pth",
    map_location="cpu",
    weights_only=False
)

print("=== CHECKPOINT ===")
print("Clés disponibles :", list(checkpoint.keys()))

# 3. Rechercher le mapping des cours
for key, value in checkpoint.items():
    if isinstance(value, dict) and value:
        sample_keys = list(value.keys())[:5]

        if any(str(k).startswith("C_") for k in sample_keys):
            model_ids = set(str(k) for k in value.keys())
            common = metadata_ids & model_ids

            print(f"\nMapping trouvé : {key}")
            print("Cours dans le modèle :", len(model_ids))
            print("Cours dans les métadonnées :", len(metadata_ids))
            print("Cours communs :", len(common))
            print("Cours absents des métadonnées :", len(model_ids - metadata_ids))
            print("Exemples :", list(common)[:5])
