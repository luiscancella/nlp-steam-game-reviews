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
            "learning_rate": 1e-3, "epochs": 2, "warmup_share": 0.1, "loss_weight_power": 0.5, "mixed_precision": False,
            "validation_share": 0.3,
            "mention_threshold": 0.5, "tune_mention_threshold": True,
            "mention_threshold_candidates": [0.1, 0.3, 0.5, 0.7, 0.9], "predict_split": "test"}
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
    probabilities = bertimbau.mention_probabilities(model, tokenizer, ["jogo caro", "muito bug"], SETTINGS, "cpu")

    assert [row["epoch"] for row in history] == [1, 2] and best_epoch in (1, 2)
    assert probabilities.shape == (2, 2) and ((probabilities >= 0) & (probabilities <= 1)).all()

    model, tokenizer = tiny(SETTINGS, 3)
    names, reviews, polarities = ["custo", "defeitos", "custo"], ["jogo caro", "muito bug", "bom preço"], \
        ["NEG", "NEG", "POS"]
    model, history, _ = bertimbau.fit_polarity(model, tokenizer, names, reviews, polarities,
                                               (names, reviews, polarities), SETTINGS, seed=1, device="cpu")
    assert set(bertimbau.predict_polarity(model, tokenizer, names, reviews, SETTINGS, "cpu")) <= set(bertimbau.POLARITIES)


def test_thresholds_are_chosen_per_aspect_on_validation():
    # aspecto 0: menções com probabilidade alta, ruído até 0,6 -> o limiar sobe para 0,7
    # aspecto 1: menções com probabilidade baixa (0,2 a 0,3) -> o limiar desce para 0,1
    # aspecto 2: nenhuma menção nos rótulos -> fica o padrão
    probabilities = np.array([[0.9, 0.3, 0.8], [0.8, 0.2, 0.1], [0.6, 0.05, 0.9], [0.55, 0.0, 0.2]])
    labels = np.array([[1, 1, 0], [1, 1, 0], [0, 0, 0], [0, 0, 0]])

    thresholds = bertimbau.choose_thresholds(probabilities, labels, [0.1, 0.3, 0.5, 0.7, 0.9], default=0.5)

    assert thresholds.tolist() == [0.7, 0.1, 0.5]


def test_threshold_ties_stay_closest_to_default():
    probabilities = np.array([[0.95], [0.05]])
    labels = np.array([[1], [0]])

    assert bertimbau.choose_thresholds(probabilities, labels, [0.1, 0.3, 0.5, 0.7, 0.9], 0.5).tolist() == [0.5]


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
    output_dir = bertimbau_experiment.run({"seed": 42, "silver_stages": ["prata"], "bertimbau": SETTINGS}, ASPECTS_CONFIG, load=tiny,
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
    assert set(results["mention"]["thresholds"]) == {"BUGS", "PRECO"}
    probabilities = snapshots.read_table(output_dir, "mention_probabilities")
    assert list(probabilities.columns) == ["recommendationid", "probability_BUGS", "probability_PRECO"]
    silver = "20261109-000000_v1/prata/llm/modelo_20261110-000000"
    assert bertimbau_experiment.latest_run(setup["results_dir"], "20261109-000000_v1", [silver]) == output_dir
    assert bertimbau_experiment.latest_run(setup["results_dir"], "20261109-000000_v1", [silver, "outra/prata"]) is None


def test_device_prefers_cuda_then_mps_then_cpu(monkeypatch):
    import torch
    for cuda, mps, expected in [(True, True, "cuda"), (False, True, "mps"), (False, False, "cpu")]:
        monkeypatch.setattr(torch.cuda, "is_available", lambda cuda=cuda: cuda)
        monkeypatch.setattr(torch.backends.mps, "is_available", lambda mps=mps: mps)
        assert bertimbau.device_for() == expected


def test_mixed_precision_only_on_cuda():
    on = {**SETTINGS, "mixed_precision": True}
    assert bertimbau.uses_mixed_precision(on, "cuda")
    assert not bertimbau.uses_mixed_precision(on, "mps")
    assert not bertimbau.uses_mixed_precision(on, "cpu")
    assert not bertimbau.uses_mixed_precision(SETTINGS, "cuda")
