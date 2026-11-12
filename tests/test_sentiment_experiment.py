from datetime import datetime, timezone

import pandas as pd

from steam_nlp.experiments import sentiment
from steam_nlp.storage import export as snapshots

POSITIVE = ["jogo bom demais recomendo", "excelente gráficos bom", "muito bom mesmo", "recomendo jogaço"]
NEGATIVE = ["ruim não recomendo", "lixo travando muito", "péssimo e ruim", "não vale a pena ruim"]


def test_sentiment_baseline_end_to_end(tmp_path):
    rows = []
    for split, games in (("train", ["A", "B"]), ("validation", ["C"]), ("test", ["D", "E"])):
        for game in games:
            for index, text in enumerate(POSITIVE + NEGATIVE):
                rows.append({"recommendationid": f"{split}-{game}-{index}", "game_name": game, "split": split,
                             "review": text, "voted_up": index < len(POSITIVE)})
    processed_dir = tmp_path / "processed"
    with snapshots.create_snapshot_dir(processed_dir, "20261109-000000_v1") as output_dir:
        snapshots.write_table(pd.DataFrame(rows), output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    config = {
        "seed": 42,
        "feature_sets": {"sentiment_tfidf": {"representation": "tfidf", "lowercase": True, "strip_accents": False,
                                             "token_pattern": r"(?u)\b\w+\b", "ngram_range": [1, 2],
                                             "min_df": 1, "max_df": 1.0}},
        "sentiment_classification": {"features": "sentiment_tfidf", "class_weight": "balanced", "top_terms": 3,
                                     "models": {"logistic_regression": {"C": [1.0, 10.0]},
                                                "naive_bayes": {"alpha": [0.5]}}},
    }

    output_dir = sentiment.run(config, processed_dir=processed_dir, features_dir=tmp_path / "features",
                               results_dir=tmp_path / "results", now=datetime(2026, 11, 10, tzinfo=timezone.utc))

    assert sorted(path.name for path in output_dir.iterdir()) == ["manifest.json", "metrics.json",
                                                                  "predictions.parquet", "top_terms.json"]
    results = snapshots.read_json(output_dir, "metrics")
    assert set(results) == {"logistic_regression", "naive_bayes"}
    assert results["logistic_regression"]["test"]["f1_macro"] == 1.0
    assert [row["group"] for row in results["logistic_regression"]["test_by_game"]] == ["D", "E"]
    top_terms = snapshots.read_json(output_dir, "top_terms")
    assert {"negativa", "positiva"} == set(top_terms) and len(top_terms["negativa"]) == 3
    predictions = snapshots.read_table(output_dir, "predictions")
    assert len(predictions) == 16 and set(predictions["game_name"]) == {"D", "E"}
    assert snapshots.read_manifest(output_dir)["examples"] == {"train": 16, "validation": 8, "test": 16}
