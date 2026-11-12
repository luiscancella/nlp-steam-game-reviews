from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")
from transformers import BertConfig, BertForSequenceClassification, BertTokenizer  # noqa: E402

from steam_nlp.experiments import bertimbau as bertimbau_experiment  # noqa: E402
from steam_nlp.models import bertimbau  # noqa: E402
from steam_nlp.storage import export as snapshots  # noqa: E402

WORDS = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]", "muito", "bug", "crash", "caro", "jogo", "bom", "preço",
         "defeitos", "custo"]
SETTINGS = {"model": "bert/minusculo", "model_revision": "abc", "max_length": 16, "batch_size": 4,
            "learning_rate": 1e-3, "epochs": 2, "warmup_share": 0.1, "validation_share": 0.3,
            "mention_threshold": 0.5, "predict_split": "test"}
ASPECTS_CONFIG = {"version": 2, "aspects": {
    "BUGS": {"name": "defeitos", "covers": "-", "boundaries": "-", "keywords": ["bug"]},
    "PRECO": {"name": "custo", "covers": "-", "boundaries": "-", "keywords": ["caro"]},
}}
TEXTS = {"muito bug crash": ("NEG", None), "jogo caro": (None, "NEG"), "jogo bom": (None, None),
         "bom preço": (None, "POS")}


def tiny(settings, num_labels):
    torch.manual_seed(0)
    config = BertConfig(vocab_size=len(WORDS), hidden_size=16, num_hidden_layers=1, num_attention_heads=2,
                        intermediate_size=32, max_position_embeddings=32, num_labels=num_labels)
    return BertForSequenceClassification(config), BertTokenizer(vocab={w: i for i, w in enumerate(WORDS)})


def test_mention_and_polarity_models_train_and_predict():
    texts = list(TEXTS) * 3
    labels = np.array([[TEXTS[t][0] is not None, TEXTS[t][1] is not None] for t in texts])
    model, tokenizer = tiny(SETTINGS, 2)

    model, history, best_epoch = bertimbau.fit_mention(model, tokenizer, texts, labels, texts, labels,
                                                       SETTINGS, seed=1, device="cpu")
    predicted = bertimbau.predict_mention(model, tokenizer, ["jogo caro", "muito bug"], SETTINGS, "cpu")

    assert [row["epoch"] for row in history] == [1, 2] and best_epoch in (1, 2)
    assert predicted.shape == (2, 2) and predicted.dtype == bool

    model, tokenizer = tiny(SETTINGS, 3)
    names, reviews, polarities = ["custo", "defeitos", "custo"], ["jogo caro", "muito bug", "bom preço"], \
        ["NEG", "NEG", "POS"]
    model, history, _ = bertimbau.fit_polarity(model, tokenizer, names, reviews, polarities,
                                               (names, reviews, polarities), SETTINGS, seed=1, device="cpu")
    assert set(bertimbau.predict_polarity(model, tokenizer, names, reviews, SETTINGS, "cpu")) <= set(bertimbau.POLARITIES)


@pytest.fixture
def setup(tmp_path):
    rows, silver_rows = [], []
    for split, games in (("train", (1, 2, 3)), ("test", (9,))):
        for appid in games:
            for index, text in enumerate(TEXTS):
                rid = f"{split}-{appid}-{index}"
                rows.append({"recommendationid": rid, "review": text, "split": split, "appid": appid})
                if split == "train":
                    silver_rows.append({"recommendationid": rid, "irony": False,
                                        "aspect_BUGS": TEXTS[text][0], "aspect_PRECO": TEXTS[text][1]})
    silver_rows.append({"recommendationid": "train-1-9", "irony": None, "aspect_BUGS": None, "aspect_PRECO": None})
    processed_dir = tmp_path / "processed"
    with snapshots.create_snapshot_dir(processed_dir, "20261109-000000_v1") as output_dir:
        snapshots.write_table(pd.DataFrame(rows), output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    stage_dir = tmp_path / "annotations" / "20261109-000000_v1" / "prata"
    with snapshots.create_snapshot_dir(stage_dir.parent, "prata") as output_dir:
        snapshots.write_table(pd.DataFrame({"recommendationid": [r["recommendationid"] for r in silver_rows]}),
                              output_dir, "sample")
        snapshots.write_manifest(output_dir, {"layer": "annotations"})
    with snapshots.create_snapshot_dir(stage_dir / "llm", "modelo_20261110-000000") as output_dir:
        snapshots.write_table(pd.DataFrame(silver_rows), output_dir, "annotations")
        snapshots.write_manifest(output_dir, {"layer": "annotations"})
    return {"processed_dir": processed_dir, "annotations_dir": tmp_path / "annotations",
            "results_dir": tmp_path / "results"}


def test_experiment_writes_test_predictions_from_silver(setup):
    output_dir = bertimbau_experiment.run({"seed": 42, "bertimbau": SETTINGS}, ASPECTS_CONFIG, load=tiny,
                                          device="cpu", now=datetime(2026, 11, 12, tzinfo=timezone.utc), **setup)

    predictions = snapshots.read_table(output_dir, "predictions")
    assert sorted(predictions["recommendationid"]) == sorted(f"test-9-{i}" for i in range(len(TEXTS)))
    assert list(predictions.columns) == ["recommendationid", "aspect_BUGS", "aspect_PRECO"]
    assert set(predictions[["aspect_BUGS", "aspect_PRECO"]].stack().dropna()) <= set(bertimbau.POLARITIES)
    results = snapshots.read_json(output_dir, "metrics")
    assert results["silver_reviews"] == 12                          # a review em que o LLM falhou fica de fora
    assert results["fit_reviews"] + results["validation_reviews"] == 12
    assert len(results["validation_games"]) == 1                    # a validação é feita de jogos inteiros
    assert len(results["mention"]["history"]) == SETTINGS["epochs"]
    silver = "20261109-000000_v1/prata/llm/modelo_20261110-000000"
    assert bertimbau_experiment.latest_run(setup["results_dir"], "20261109-000000_v1", silver) == output_dir
    assert bertimbau_experiment.latest_run(setup["results_dir"], "20261109-000000_v1", "outra/prata") is None
