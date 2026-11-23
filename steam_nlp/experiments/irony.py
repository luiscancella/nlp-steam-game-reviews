"""Experimento de ironia: discordância entre o texto e o voted_up.

O que faz:
    Parte A (só precisa da base):
      - um modelo de sentimento treinado fora do domínio (features.sentiment)
        classifica as reviews da parte `split` (teste); as probabilidades ficam em
        data/features e são reaproveitadas;
      - mede a discordância com o voted_up (texto negativo com voted_up verdadeiro e
        vice-versa) no total, por jogo e por votos de "engraçada", e compara com a
        do baseline de domínio (previsões mais recentes de sentiment_baseline);
      - F1 macro dos dois contra o voted_up: a diferença mede o problema de domínio.
    Parte B (quando há anotações do ouro importadas):
      - ironia marcada pelo anotador × discordância;
      - desempenho dos dois modelos nas reviews irônicas e não irônicas: a queda no
        subconjunto irônico é um dos resultados centrais do plano.
    A previsão binária do modelo fora do domínio compara só as probabilidades de
    positiva e negativa; a classe neutra é reportada à parte.

O que espera:
    O dicionário do configs/experiments.yaml e, opcionalmente, o nome do
    snapshot processado. Usa os resultados de sentiment_baseline do mesmo
    snapshot e, se existirem, as anotações importadas da etapa `ouro`.

O que produz:
    results/irony/<AAAAMMDD-HHMMSS>/ com metrics.json, predictions.parquet (uma
    linha por review do teste) e manifest.json.
"""

import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from steam_nlp.annotation import workflow as annotation_workflow
from steam_nlp.config import ANNOTATIONS_DATA_DIR, FEATURES_DATA_DIR, PROCESSED_DATA_DIR, RESULTS_DIR
from steam_nlp.evaluation import metrics
from steam_nlp.features import sentiment
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)

LABELS = ["negativa", "positiva"]
FUNNY_GROUPS = ([-1, 0, 1, 5, np.inf], ["0", "1", "2 a 5", "6 ou mais"])


def run(config: dict, processed_snapshot: str | None = None, processed_dir: Path = PROCESSED_DATA_DIR,
        features_dir: Path = FEATURES_DATA_DIR, annotations_dir: Path = ANNOTATIONS_DATA_DIR,
        results_dir: Path = RESULTS_DIR, now: datetime | None = None, scorer=sentiment.run) -> Path:
    settings = config["irony"]
    processed_snapshot_dir = snapshots.resolve_snapshot_dir(processed_dir, processed_snapshot)
    snapshots.verify_snapshot(processed_snapshot_dir)
    reviews = snapshots.read_table(processed_snapshot_dir, "reviews")
    part = reviews[reviews["split"] == settings["split"]].reset_index(drop=True)

    scores_dir = ensure_scores(settings, part, processed_snapshot_dir, features_dir, scorer)
    scores = snapshots.read_table(scores_dir, "scores")
    baseline_dir = latest_baseline(results_dir, processed_snapshot_dir.name)
    baseline = snapshots.read_table(baseline_dir, "predictions")[["recommendationid", "logistic_regression"]]

    table = part[["recommendationid", "game_name", "voted_up", "votes_funny", "word_count"]].merge(
        scores, on="recommendationid").merge(baseline, on="recommendationid", how="left")
    table["true"] = np.where(table["voted_up"].astype(bool), "positiva", "negativa")
    table["out_of_domain"] = np.where(table["score_positiva"] >= table["score_negativa"], "positiva", "negativa")
    table["in_domain"] = table["logistic_regression"]
    table["disagreement_out_of_domain"] = table["out_of_domain"] != table["true"]
    table["disagreement_in_domain"] = table["in_domain"] != table["true"]

    results = {"part_a": part_a(table)}
    gold_import = _gold_import(processed_snapshot, processed_dir, annotations_dir)
    if gold_import is not None:
        human = snapshots.read_table(gold_import, "annotations")[["recommendationid", "irony"]]
        results["part_b"] = part_b(table, human)
        results["part_b"]["gold_import"] = gold_import.relative_to(annotations_dir).as_posix()
    else:
        results["part_b"] = None

    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(results_dir / "irony", timestamp) as output_dir:
        snapshots.write_json(results, output_dir, "metrics")
        snapshots.write_table(table.drop(columns=["logistic_regression"]), output_dir, "predictions")
        snapshots.write_manifest(output_dir, {
            "experiment": "irony",
            "input": {
                "processed_snapshot": processed_snapshot_dir.name,
                "sentiment_scores": {"dir": scores_dir.relative_to(features_dir).as_posix(),
                                     "files": snapshots.read_manifest(scores_dir)["files"]},
                "sentiment_baseline": {"dir": baseline_dir.relative_to(results_dir).as_posix(),
                                       "files": snapshots.read_manifest(baseline_dir)["files"]},
                "gold_import": results["part_b"]["gold_import"] if gold_import is not None else None,
            },
            "irony_config": settings,
        })
    return results_dir / "irony" / timestamp


def part_a(table: pd.DataFrame) -> dict:
    positives = table["true"] == "positiva"
    funny = pd.cut(table["votes_funny"].astype(float), FUNNY_GROUPS[0], labels=FUNNY_GROUPS[1])
    return {
        "reviews": len(table),
        "out_of_domain_three_classes": {label: int(count) for label, count in table["sentiment_label"].value_counts().items()},
        "out_of_domain_vs_voted_up": pd.crosstab(table["sentiment_label"], table["true"]).to_dict(),
        "out_of_domain": metrics.report(table["true"], table["out_of_domain"], LABELS),
        "in_domain": metrics.report(table["true"], table["in_domain"], LABELS),
        "disagreement": {
            "out_of_domain": _share(table["disagreement_out_of_domain"]),
            "in_domain": _share(table["disagreement_in_domain"]),
            "out_of_domain_positive_reviews_read_as_negative": _share(table.loc[positives, "disagreement_out_of_domain"]),
            "out_of_domain_negative_reviews_read_as_positive": _share(table.loc[~positives, "disagreement_out_of_domain"]),
        },
        "disagreement_by_funny_votes": [
            {"funny_votes": str(group), "reviews": int(len(rows)),
             "out_of_domain": _share(rows["disagreement_out_of_domain"]),
             "in_domain": _share(rows["disagreement_in_domain"])}
            for group, rows in table.groupby(funny, observed=True)],
        "disagreement_by_game": [
            {"game": game, "reviews": int(len(rows)), "out_of_domain": _share(rows["disagreement_out_of_domain"]),
             "in_domain": _share(rows["disagreement_in_domain"])}
            for game, rows in table.groupby("game_name")],
        "truncated_reviews_estimate": _share(table["word_count"] * 1.5 > 128),
    }


def part_b(table: pd.DataFrame, human: pd.DataFrame) -> dict:
    annotated = table.merge(human.dropna(subset=["irony"]), on="recommendationid")
    annotated["irony"] = annotated["irony"].astype(bool)
    result = {"annotated_reviews": len(annotated), "irony_reviews": int(annotated["irony"].sum())}
    for model in ("out_of_domain", "in_domain"):
        disagreement = annotated[f"disagreement_{model}"]
        result[model] = {
            "irony_share_when_disagreeing": _share(annotated.loc[disagreement, "irony"]),
            "irony_share_when_agreeing": _share(annotated.loc[~disagreement, "irony"]),
            "irony_reviews": metrics.report(annotated.loc[annotated["irony"], "true"],
                                            annotated.loc[annotated["irony"], model], LABELS),
            "non_irony_reviews": metrics.report(annotated.loc[~annotated["irony"], "true"],
                                                annotated.loc[~annotated["irony"], model], LABELS),
        }
    return result


def ensure_scores(settings: dict, part: pd.DataFrame, processed_snapshot_dir: Path, features_dir: Path, scorer) -> Path:
    """Probabilidades do modelo fora do domínio, geradas uma vez por snapshot, modelo e parte."""
    model_slug = re.sub(r"[^\w.-]", "-", settings["sentiment_model"])
    name = f"sentiment_{model_slug}_{settings['split']}"
    scores_dir = features_dir / processed_snapshot_dir.name / name
    parameters = {key: settings[key] for key in ("sentiment_model", "model_revision", "max_length", "split")}
    if scores_dir.exists():
        snapshots.verify_snapshot(scores_dir)
        if snapshots.read_manifest(scores_dir)["parameters"] != parameters:
            raise ValueError(f"{scores_dir} foi gerado com outros parâmetros; apague-o ou mude o modelo")
        return scores_dir
    logger.info("classificando %d reviews com %s", len(part), settings["sentiment_model"])
    scores = scorer(part["review"].tolist(), settings["sentiment_model"], settings["model_revision"],
                    settings["max_length"], settings["batch_size"])
    scores.insert(0, "recommendationid", part["recommendationid"].to_numpy())
    with snapshots.create_snapshot_dir(features_dir / processed_snapshot_dir.name, name) as output_dir:
        snapshots.write_table(scores, output_dir, "scores")
        snapshots.write_manifest(output_dir, {
            "layer": "features", "feature_set": name, "parameters": parameters,
            "input": {"layer": "processed", "snapshot": processed_snapshot_dir.name,
                      "files": snapshots.read_manifest(processed_snapshot_dir)["files"]}})
    return scores_dir


def latest_baseline(results_dir: Path, processed_snapshot: str) -> Path:
    runs = [run for run in snapshots.list_snapshots(results_dir / "sentiment_baseline")
            if snapshots.read_manifest(results_dir / "sentiment_baseline" / run)["input"]["processed_snapshot"]
            == processed_snapshot]
    if not runs:
        raise FileNotFoundError(f"nenhum sentiment-baseline do snapshot {processed_snapshot}; rode-o antes")
    return results_dir / "sentiment_baseline" / runs[-1]


def _gold_import(processed_snapshot, processed_dir: Path, annotations_dir: Path) -> Path | None:
    try:
        stage_dir = annotation_workflow.find_stage_dir("ouro", processed_snapshot, processed_dir, annotations_dir)
        return annotation_workflow.latest_import(stage_dir)
    except FileNotFoundError:
        return None


def _share(mask: pd.Series) -> float | None:
    return round(float(mask.mean()), 4) if len(mask) else None
