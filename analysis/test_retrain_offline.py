"""Protocol checks on synthetic arrays only; no database or historical writes."""
import unittest

import numpy as np
import pandas as pd
import scipy.sparse as sp
import torch

from retrain_offline import ResidualTwoTower, TemporalNCF, rank_metrics, sample_negatives


class OfflineProtocolTests(unittest.TestCase):
    def test_negatives_never_contain_training_positives(self):
        history = sp.csr_matrix(([1, 1, 1], ([0, 0, 1], [0, 1, 2])), shape=(2, 4))
        users = np.tile([0, 1], 100)
        negatives = sample_negatives(history, users, 4, np.random.default_rng(42))
        self.assertFalse(np.asarray(history[np.repeat(users, 4), negatives.ravel()]).any())

    def test_seen_mask_and_single_target_metrics(self):
        scores = np.zeros((2, 12), dtype=np.float32)
        scores[:, 0] = 100  # Seen items must not occupy any recommendation slot.
        scores[0, 3], scores[1, 7] = 10, 10
        cohort = pd.DataFrame({"u": [0, 1], "c": [3, 7]})
        history = sp.csr_matrix(([1, 1], ([0, 1], [0, 0])), shape=(2, 12))
        metrics, recs, ndcg = rank_metrics(lambda users: scores[users].copy(), cohort,
                                          history, sp.eye(12, format="csr"), torch.device("cpu"))
        self.assertFalse((recs == 0).any())
        self.assertEqual(metrics["recall@10"], 1)
        self.assertEqual(metrics["precision@10"], .1)
        self.assertEqual(metrics["ndcg@10"], 1)
        self.assertTrue((ndcg == 1).all())

    def test_independent_towers_gradients_and_export(self):
        torch.manual_seed(42)
        model = ResidualTwoTower(8, 12, np.random.default_rng(42).normal(size=(12, 5)).astype(np.float32))
        users, ids = torch.arange(4), torch.arange(4)
        uv, cv = model.encode_users(users), model.encode_courses(ids)
        loss = -torch.diag(uv @ cv.T).mean()
        loss.backward()
        for name, param in model.named_parameters():
            self.assertIsNotNone(param.grad, name)
            grad = param.grad.coalesce().values() if param.grad.is_sparse else param.grad
            self.assertGreater(float(grad.norm()), 0, name)
        torch.testing.assert_close(uv.norm(dim=1), torch.ones(4))
        model.eval()
        # Item embeddings are independent of the querying user / item batch.
        torch.testing.assert_close(model.encode_courses(ids)[2], model.encode_courses(ids[2:3])[0])

    def test_ncf_scores_are_finite(self):
        model = TemporalNCF(8, 12)
        scores = model(torch.arange(4), torch.arange(4))
        self.assertEqual(tuple(scores.shape), (4,))
        self.assertTrue(torch.isfinite(scores).all())


if __name__ == "__main__":
    unittest.main()
