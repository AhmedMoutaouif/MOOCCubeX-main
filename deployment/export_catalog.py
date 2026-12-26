"""Export only course features and aggregate popularity for the hosted demo."""
from pathlib import Path

import numpy as np
import pandas as pd
import torch

root = Path(__file__).resolve().parents[1]
model = torch.load(root / "models/matrix_factorization.pth", map_location="cpu", weights_only=False)
weights = model["model_state_dict"]
courses = sorted(model["course_to_idx"], key=model["course_to_idx"].get)
counts = pd.read_csv(root / "data/processed/train.csv", usecols=["course_id"])["course_id"].value_counts()
np.savez_compressed(
    root / "deployment/catalog.npz",
    courses=np.asarray(courses, dtype=str),
    embeddings=weights["course_embedding.weight"].numpy(),
    bias=weights["course_bias.weight"].numpy(),
    ranking=np.asarray(counts.index, dtype=str),
    popularity=(counts / counts.max()).to_numpy(dtype=float),
)
