import numpy as np
import pandas as pd
import pytest
import torch

from steam_nlp.experiments import feature_sets
from steam_nlp.features import embeddings, word_vectors
from steam_nlp.storage import export as snapshots

PARAMETERS = {"representation": "embeddings", "model": "modelo", "model_revision": "abc", "max_length": 16,
              "batch_size": 2, "pooling": "mean"}
CONFIG = {"feature_sets": {"vetores": PARAMETERS}}


def fake_embed(texts, parameters):
    return np.array([[len(text), text.count("a"), -1.0] for text in texts], dtype=np.float32)


@pytest.fixture
def processed(tmp_path):
    reviews = pd.DataFrame({"recommendationid": ["1", "2", "3", "4", "5"],
                            "review": ["jogo bom", "ruim", "arara", "travando muito", "ok"],
                            "split": ["train", "test", "train", "validation", "train"]})
    with snapshots.create_snapshot_dir(tmp_path / "processed", "20261109-000000_v1") as output_dir:
        snapshots.write_table(reviews, output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    return tmp_path / "processed" / "20261109-000000_v1"


def test_embeddings_are_written_per_split_and_reused(processed, tmp_path):
    calls = []

    def embed(texts, parameters):
        calls.append(len(texts))
        return fake_embed(texts, parameters)

    feature_dir = feature_sets.ensure(CONFIG, "vetores", processed, tmp_path / "features", embed=embed)
    again = feature_sets.ensure(CONFIG, "vetores", processed, tmp_path / "features", embed=embed)

    assert again == feature_dir and calls == [5]                    # calculado uma vez só
    matrix, ids, vocabulary = feature_sets.load(feature_dir, "train")
    assert ids == ["1", "3", "5"] and vocabulary is None
    assert matrix.dtype == np.float32 and matrix.tolist() == [[8.0, 0.0, -1.0], [5.0, 3.0, -1.0], [2.0, 0.0, -1.0]]
    assert feature_sets.load(feature_dir, "test")[0].tolist() == [[4.0, 0.0, -1.0]]
    manifest = snapshots.read_manifest(feature_dir)
    assert manifest["shapes"] == {"test": [1, 3], "train": [3, 3], "validation": [1, 3]}
    assert manifest["parameters"] == PARAMETERS


def test_changed_parameters_require_another_name(processed, tmp_path):
    feature_sets.ensure(CONFIG, "vetores", processed, tmp_path / "features", embed=fake_embed)
    changed = {"feature_sets": {"vetores": {**PARAMETERS, "pooling": "cls"}}}

    with pytest.raises(ValueError, match="outro nome"):
        feature_sets.ensure(changed, "vetores", processed, tmp_path / "features", embed=fake_embed)


def test_word2vec_is_trained_on_train_only_and_averaged(tmp_path):
    texts = ["jogo bom demais", "jogo ruim demais", "bom jogo", "ruim jogo"] * 10
    reviews = pd.DataFrame({"recommendationid": [str(index) for index in range(42)],
                            "review": texts + ["palavra inédita", "Jogo BOM"],
                            "split": ["train"] * 40 + ["test", "test"]})
    with snapshots.create_snapshot_dir(tmp_path / "processed", "20261109-000000_v1") as output_dir:
        snapshots.write_table(reviews, output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    parameters = {"representation": "word2vec", "vector_size": 8, "window": 2, "min_count": 1, "skip_gram": True,
                  "epochs": 5, "token_pattern": r"(?u)\b\w+\b"}
    config = {"seed": 42, "feature_sets": {"palavras": parameters}}

    feature_dir = feature_sets.ensure(config, "palavras", tmp_path / "processed" / "20261109-000000_v1",
                                      tmp_path / "features")

    train, train_ids, vocabulary = feature_sets.load(feature_dir, "train")
    test, _, _ = feature_sets.load(feature_dir, "test")
    assert train.shape == (40, 8) and train.dtype == np.float32 and vocabulary is None and train_ids[0] == "0"
    assert snapshots.read_manifest(feature_dir)["vocabulary_size"] == 4      # jogo, bom, ruim, demais
    assert not test[0].any()                                        # nenhuma palavra do treino: vetor zero
    assert np.allclose(test[1], train[2])                           # "Jogo BOM" = "bom jogo": minúsculas e média
    again, _ = word_vectors.run(reviews, parameters, seed=42)
    assert np.array_equal(again[:40], train)                        # mesma seed, mesmos vetores


def test_pooling_ignores_padding():
    hidden = torch.tensor([[[1.0, 1.0], [3.0, 5.0], [100.0, 100.0]]])
    mask = torch.tensor([[1, 1, 0]])

    assert embeddings.pool(hidden, mask, "mean").tolist() == [[2.0, 3.0]]
    assert embeddings.pool(hidden, mask, "cls").tolist() == [[1.0, 1.0]]
