from datetime import datetime, timezone

import pandas as pd
import pytest

from steam_nlp.experiments import aspects
from steam_nlp.storage import export as snapshots

ASPECTS_CONFIG = {"version": 2, "aspects": {
    "BUGS": {"name": "Defeitos", "covers": "-", "boundaries": "-", "keywords": ["bug", "crash"]},
    "PRECO": {"name": "Preço", "covers": "-", "boundaries": "-", "keywords": ["preco", "caro"]},
}}
CONFIG = {
    "seed": 42,
    "silver_stages": ["prata"],
    "feature_sets": {"sentiment_tfidf": {"representation": "tfidf", "lowercase": True, "strip_accents": False,
                                         "token_pattern": r"(?u)\b\w+\b", "ngram_range": [1, 1],
                                         "min_df": 1, "max_df": 1.0}},
    "aspect_classification": {"features": "sentiment_tfidf", "C": 10.0, "class_weight": "balanced",
                              "min_examples": 2},
}
TEXTS = {  # texto -> (rótulo de BUGS, rótulo de PRECO)
    "muito crash e bug": ("NEG", None),
    "caro demais o preço": (None, "NEG"),
    "jogo bonito": (None, None),
    "barato e bom preço": (None, "POS"),
}


def labels_table(ids, texts, irony=None):
    return pd.DataFrame({"recommendationid": ids, "annotator": "x", "annotated_at": None,
                         "irony": irony if irony is not None else [False] * len(ids), "uncovered_comment": None,
                         "aspect_BUGS": [TEXTS[t][0] for t in texts], "aspect_PRECO": [TEXTS[t][1] for t in texts]})


def stage(annotations_dir, name, ids):
    with snapshots.create_snapshot_dir(annotations_dir / "20261109-000000_v1", name) as output_dir:
        snapshots.write_table(pd.DataFrame({"recommendationid": ids}), output_dir, "sample")
        snapshots.write_manifest(output_dir, {"layer": "annotations"})
    return annotations_dir / "20261109-000000_v1" / name


def labels(stage_dir, kind, name, table):
    with snapshots.create_snapshot_dir(stage_dir / kind, name) as output_dir:
        snapshots.write_table(table, output_dir, "annotations")
        snapshots.write_manifest(output_dir, {"layer": "annotations"})


@pytest.fixture
def setup(tmp_path):
    rows, train_ids, train_texts, test_ids, test_texts = [], [], [], [], []
    for split, copies in (("train", 6), ("validation", 1), ("test", 2)):
        for copy in range(copies):
            for index, text in enumerate(TEXTS):
                rid = f"{split}-{copy}-{index}"
                rows.append({"recommendationid": rid, "review": text, "split": split, "voted_up": True})
                (train_ids if split == "train" else test_ids if split == "test" else []).append(rid)
                (train_texts if split == "train" else test_texts if split == "test" else []).append(text)
    processed_dir = tmp_path / "processed"
    with snapshots.create_snapshot_dir(processed_dir, "20261109-000000_v1") as output_dir:
        snapshots.write_table(pd.DataFrame(rows), output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    annotations_dir = tmp_path / "annotations"
    gold = stage(annotations_dir, "ouro", test_ids)
    irony = [index == 0 for index in range(len(test_ids))]
    labels(gold, "imports", "20261110-000000", labels_table(test_ids, test_texts, irony))
    llm_gold = labels_table(test_ids, test_texts)
    llm_gold.loc[0, "aspect_PRECO"] = "NEU"                         # um erro do LLM
    labels(gold, "llm", "modelo_20261110-000000", llm_gold)
    silver = stage(annotations_dir, "prata", train_ids)
    labels(silver, "llm", "modelo_20261110-000000", labels_table(train_ids, train_texts))
    return {"processed_dir": processed_dir, "features_dir": tmp_path / "features",
            "annotations_dir": annotations_dir, "results_dir": tmp_path / "results"}


def test_aspects_are_evaluated_for_each_approach(setup):
    output_dir = aspects.run(CONFIG, ASPECTS_CONFIG, now=datetime(2026, 11, 10, tzinfo=timezone.utc), **setup)

    results = snapshots.read_json(output_dir, "metrics")
    assert results["annotated_reviews"] == 8 and results["irony_reviews"] == 1 and results["silver_reviews"] == 24
    for approach in aspects.APPROACHES:
        assert results[approach]["all"]["aspects_with_human_mentions"] == 2
    # palavras-chave acertam a menção nestes textos; o modelo treinado na prata também
    assert results["keywords"]["all"]["mention_f1_macro"] == 1.0
    assert results["tfidf_silver"]["all"]["mention_f1_macro"] == 1.0
    preco_llm = next(row for row in results["llm"]["all"]["per_aspect"] if row["aspect"] == "PRECO")
    assert preco_llm["mention_precision"] < 1.0                     # o NEU inventado vira falso positivo
    assert "polarity_accuracy" not in results["keywords"]["all"]["per_aspect"][0]
    assert results["irony_reviews"] == results["tfidf_silver"]["irony_reviews"]["reviews"]
    predictions = snapshots.read_table(output_dir, "predictions")
    assert {"human_aspect_BUGS", "llm_aspect_BUGS", "keywords_aspect_BUGS", "tfidf_silver_aspect_BUGS"} \
        <= set(predictions.columns)


def test_bertimbau_predictions_are_evaluated_when_present(setup):
    test_ids = [f"test-{copy}-{index}" for copy in range(2) for index in range(len(TEXTS))]
    test_texts = [text for _ in range(2) for text in TEXTS]
    stored = labels_table(test_ids, test_texts)[["recommendationid", "aspect_BUGS", "aspect_PRECO"]]
    with snapshots.create_snapshot_dir(setup["results_dir"] / "bertimbau", "20261111-000000") as output_dir:
        snapshots.write_table(stored, output_dir, "predictions")
        snapshots.write_manifest(output_dir, {"input": {
            "processed_snapshot": "20261109-000000_v1",
            "silver": {"dir": "20261109-000000_v1/prata/llm/modelo_20261110-000000"}}})

    results = snapshots.read_json(aspects.run(CONFIG, ASPECTS_CONFIG, **setup), "metrics")

    assert results["approaches"] == [*aspects.APPROACHES, "bertimbau_silver"]
    assert results["bertimbau_silver"]["all"]["mention_f1_macro"] == 1.0


def test_bertimbau_from_other_silver_labels_is_ignored(setup):
    with snapshots.create_snapshot_dir(setup["results_dir"] / "bertimbau", "20261111-000000") as output_dir:
        snapshots.write_table(pd.DataFrame({"recommendationid": []}), output_dir, "predictions")
        snapshots.write_manifest(output_dir, {"input": {"processed_snapshot": "20261109-000000_v1",
                                                        "silver": {"dir": "outra/prata"}}})

    results = snapshots.read_json(aspects.run(CONFIG, ASPECTS_CONFIG, **setup), "metrics")

    assert results["approaches"] == list(aspects.APPROACHES)


def test_missing_gold_annotations_are_reported(setup, tmp_path):
    import shutil
    shutil.rmtree(setup["annotations_dir"] / "20261109-000000_v1" / "ouro" / "imports")

    with pytest.raises(FileNotFoundError, match="annotation-import"):
        aspects.run(CONFIG, ASPECTS_CONFIG, **setup)
