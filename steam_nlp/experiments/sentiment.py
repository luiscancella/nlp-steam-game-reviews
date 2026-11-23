"""Baseline de sentimento: prever voted_up a partir do texto da review.

O que faz:
    Garante o conjunto de features de `sentiment_classification` (gera ou
    reaproveita, via feature_sets), e para cada modelo configurado escolhe o
    hiperparâmetro pelo F1 macro na validação, treina no treino e avalia uma vez
    no teste, no total e por jogo. Grava também os termos de maior peso de cada
    classe na Regressão Logística. Rótulos: "positiva" (voted_up verdadeiro) e
    "negativa". Não implementa modelos nem métricas: só os coordena.

O que espera:
    O dicionário do configs/experiments.yaml e, opcionalmente, o nome do
    snapshot processado.

O que produz:
    results/sentiment_baseline/<AAAAMMDD-HHMMSS>/ com:
        metrics.json        por modelo: hiperparâmetros, busca na validação, métricas na
                            validação e no teste, e no teste por jogo
        top_terms.json      termos de maior peso de cada classe (Regressão Logística)
        predictions.parquet previsões de cada modelo no teste, por review
        manifest.json       snapshot e features de origem (com hashes), config e commit
"""

import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from steam_nlp.config import FEATURES_DATA_DIR, PROCESSED_DATA_DIR, PROJECT_ROOT, RESULTS_DIR
from steam_nlp.evaluation import metrics
from steam_nlp.experiments import feature_sets
from steam_nlp.models import classifier
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)

LABELS = ["negativa", "positiva"]


def labels_for(reviews: pd.DataFrame, ids: list[str]) -> np.ndarray:
    voted_up = reviews.loc[ids, "voted_up"].astype(bool).to_numpy()
    return np.where(voted_up, "positiva", "negativa")


def run(config: dict, processed_snapshot: str | None = None, processed_dir: Path = PROCESSED_DATA_DIR,
        features_dir: Path = FEATURES_DATA_DIR, results_dir: Path = RESULTS_DIR,
        root: Path = PROJECT_ROOT, now: datetime | None = None) -> Path:
    settings = config["sentiment_classification"]
    processed_snapshot_dir = snapshots.resolve_snapshot_dir(processed_dir, processed_snapshot)
    snapshots.verify_snapshot(processed_snapshot_dir)
    feature_dir = feature_sets.ensure(config, settings["features"], processed_snapshot_dir, features_dir, root)
    reviews = snapshots.read_table(processed_snapshot_dir, "reviews").set_index("recommendationid")

    data = {}
    for split in ("train", "validation", "test"):
        matrix, ids, vocabulary = feature_sets.load(feature_dir, split)
        data[split] = (matrix, labels_for(reviews, ids), ids)
    test_games = reviews.loc[data["test"][2], "game_name"].to_numpy()

    results, predictions, top_terms = {}, {"recommendationid": data["test"][2], "game_name": test_games,
                                           "true": data["test"][1]}, {}
    for name, grid in settings["models"].items():
        logger.info("%s: buscando hiperparâmetros na validação", name)
        model, parameters, search = classifier.select_and_train(
            name, grid, data["train"][0], data["train"][1], data["validation"][0], data["validation"][1],
            config["seed"], settings["class_weight"])
        validation_predictions = model.predict(data["validation"][0])
        test_predictions = model.predict(data["test"][0])
        predictions[name] = test_predictions
        results[name] = {
            "parameters": parameters,
            "search": search,
            "validation": metrics.report(data["validation"][1], validation_predictions, LABELS),
            "test": metrics.report(data["test"][1], test_predictions, LABELS),
            "test_by_game": metrics.by_group(data["test"][1], test_predictions, test_games, LABELS),
        }
        if name == "logistic_regression":
            top_terms = strongest_terms(model, vocabulary, settings["top_terms"])

    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(results_dir / "sentiment_baseline", timestamp) as output_dir:
        snapshots.write_json(results, output_dir, "metrics")
        snapshots.write_json(top_terms, output_dir, "top_terms")
        snapshots.write_table(pd.DataFrame(predictions), output_dir, "predictions")
        snapshots.write_manifest(output_dir, {
            "experiment": "sentiment_baseline",
            "input": {"processed_snapshot": processed_snapshot_dir.name,
                      "features": {"dir": feature_dir.relative_to(features_dir).as_posix(),
                                   "files": snapshots.read_manifest(feature_dir)["files"]}},
            "seed": config["seed"],
            "sentiment_classification_config": settings,
            "feature_set_config": config["feature_sets"][settings["features"]],
            "examples": {split: int(values[0].shape[0]) for split, values in data.items()},
        })
    return results_dir / "sentiment_baseline" / timestamp


def strongest_terms(model, vocabulary: list[str], number_of_terms: int) -> dict:
    """Termos com maior peso para cada classe numa Regressão Logística binária."""
    weights = model.coef_[0]          # positivo puxa para model.classes_[1]
    order = np.argsort(weights)
    return {
        str(model.classes_[0]): [{"term": vocabulary[i], "weight": round(float(weights[i]), 3)}
                                 for i in order[:number_of_terms]],
        str(model.classes_[1]): [{"term": vocabulary[i], "weight": round(float(weights[i]), 3)}
                                 for i in order[::-1][:number_of_terms]],
    }
