"""Classificação de aspectos e polaridade, avaliada no ouro anotado.

O que faz:
    Compara três abordagens nas reviews do ouro já anotadas pelo humano (a
    importação mais recente da etapa `ouro`):
      - palavras-chave: um aspecto é previsto se a review tem alguma palavra-chave
        dele (configs/aspects.yaml); não prevê polaridade;
      - LLM: os rótulos do LLM local direto no ouro (os mais recentes de llm-label
        na etapa `ouro`), sem treino;
      - TF-IDF + Regressão Logística treinada nos rótulos prata (llm-label nas etapas
        de `silver_stages`, do treino): por aspecto, um classificador de menção e, nas reviews
        com o aspecto, um de polaridade. Aspecto com menos de `min_examples` reviews
        na prata fica sem previsão; polaridade com classes raras usa a mais comum;
      - BERTimbau treinado na mesma prata (experimento `bertimbau`), quando há uma
        execução feita com o mesmo snapshot e os mesmos rótulos prata: só lê as
        previsões já gravadas, sem treinar;
      - outros modelos treinados na mesma prata (`silver_models` do
        `aspect_classification`), cada um com um conjunto de features (TF-IDF ou
        embeddings congelados) e um classificador de steam_nlp.models.classifier, no
        mesmo esquema do TF-IDF + Regressão Logística (um classificador de menção e
        um de polaridade por aspecto). O hiperparâmetro de cada modelo é o de maior
        F1 médio de menção nos jogos da prata separados para validação (a mesma
        divisão por jogo do BERTimbau); o modelo final é treinado na prata inteira.
    Métricas por aspecto contra o humano: precisão, revocação e F1 da menção, e
    acurácia e F1 macro da polaridade nas reviews em que os dois marcaram o aspecto;
    F1 macro de menção entre os aspectos; e o mesmo nas reviews irônicas e não
    irônicas (ironia marcada pelo humano). Também a concordância (Kappa) LLM × humano.

O que espera:
    O dicionário do configs/experiments.yaml e o do configs/aspects.yaml.

O que produz:
    results/aspects/<AAAAMMDD-HHMMSS>/ com metrics.json, predictions.parquet (uma
    linha por review anotada, com os rótulos do humano e de cada abordagem) e
    manifest.json.
"""

import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score, precision_recall_fscore_support

from steam_nlp.annotation import sampling, taxonomy
from steam_nlp.annotation import workflow as annotation_workflow
from steam_nlp.annotation.label_studio import MISSING_POLARITY
from steam_nlp.config import (ANNOTATIONS_DATA_DIR, FEATURES_DATA_DIR, PROCESSED_DATA_DIR, PROJECT_ROOT,
                              RESULTS_DIR)
from steam_nlp.evaluation import agreement
from steam_nlp.experiments import bertimbau as bertimbau_experiment
from steam_nlp.experiments import feature_sets
from steam_nlp.models import classifier
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)

APPROACHES = ("keywords", "llm", "tfidf_silver")   # sempre avaliadas
OPTIONAL_APPROACHES = ("bertimbau_silver",)         # avaliada se houver previsões gravadas


def run(config: dict, aspects_config: dict, processed_snapshot: str | None = None,
        processed_dir: Path = PROCESSED_DATA_DIR, features_dir: Path = FEATURES_DATA_DIR,
        annotations_dir: Path = ANNOTATIONS_DATA_DIR, results_dir: Path = RESULTS_DIR,
        root: Path = PROJECT_ROOT, now: datetime | None = None) -> Path:
    settings = config["aspect_classification"]
    aspects = aspects_config["aspects"]
    codes = list(aspects)
    processed_snapshot_dir = snapshots.resolve_snapshot_dir(processed_dir, processed_snapshot)
    gold_dir = annotation_workflow.find_stage_dir("ouro", processed_snapshot, processed_dir, annotations_dir)
    inputs = {"human": annotation_workflow.latest_import(gold_dir),
              "llm": annotation_workflow.latest_llm_labels(gold_dir)}
    silver, silver_dirs = annotation_workflow.silver_labels(config["silver_stages"], processed_snapshot,
                                                            processed_dir, annotations_dir)
    silver_names = [directory.relative_to(annotations_dir).as_posix() for directory in silver_dirs]

    silver = taxonomy.merge_aspects(silver, aspects_config)
    human = taxonomy.merge_aspects(snapshots.read_table(inputs["human"], "annotations"), aspects_config)
    # reviews com aspecto marcado sem polaridade ficam de fora (a importação já as aponta como problema)
    human = human[~human[[f"aspect_{c}" for c in codes]].isin([MISSING_POLARITY]).any(axis=1)]
    gold_ids = human["recommendationid"].tolist()
    reviews = snapshots.read_table(processed_snapshot_dir, "reviews").set_index("recommendationid")

    predictions = {"keywords": keyword_predictions(reviews.loc[gold_ids, "review"], aspects),
                   "llm": taxonomy.merge_aspects(snapshots.read_table(inputs["llm"], "annotations"), aspects_config)
                   .set_index("recommendationid").loc[gold_ids]}
    feature_dir = feature_sets.ensure(config, settings["features"], processed_snapshot_dir, features_dir, root)
    silver = silver[silver["irony"].notna()]           # descarta reviews em que o LLM falhou
    silver_ids = silver["recommendationid"].tolist()
    predictions["tfidf_silver"], training = silver_model_predictions(
        *silver_and_gold_features(feature_dir, silver_ids, gold_ids), silver, gold_ids, codes, settings,
        lambda: _logistic(settings))
    bertimbau_dir = bertimbau_experiment.latest_run(results_dir, processed_snapshot_dir.name, silver_names)
    if bertimbau_dir is not None:
        predictions["bertimbau_silver"] = (taxonomy.merge_aspects(snapshots.read_table(bertimbau_dir, "predictions"),
                                                                  aspects_config)
                                           .set_index("recommendationid").loc[gold_ids])
    silver_models = settings.get("silver_models") or {}
    model_details, model_features = {}, {}
    if silver_models:
        fit, validation = bertimbau_experiment.split_by_game(
            silver.join(reviews["appid"], on="recommendationid"), settings["validation_share"], config["seed"])
        positions = pd.Series(range(len(silver_ids)), index=silver_ids)
        fit_rows = positions.loc[fit["recommendationid"]].to_numpy()
        validation_rows = positions.loc[validation["recommendationid"]].to_numpy()
        mentions = bertimbau_experiment.mention_matrix(silver, codes)
    for name, spec in silver_models.items():
        model_features[name] = feature_sets.ensure(config, spec["features"], processed_snapshot_dir, features_dir, root)
        features, gold_features = silver_and_gold_features(model_features[name], silver_ids, gold_ids)
        parameters, search = choose_parameters(features, mentions, fit_rows, validation_rows, spec, settings,
                                               config["seed"])
        logger.info("%s: hiperparâmetros %s", name, parameters)
        predictions[name], _ = silver_model_predictions(
            features, gold_features, silver, gold_ids, codes, settings,
            lambda: _build(spec, parameters, settings, config["seed"]))
        model_details[name] = {"features": spec["features"], "model": spec["model"], "scale": bool(spec.get("scale")),
                               "parameters": parameters, "search": search,
                               "fit_reviews": len(fit_rows), "validation_reviews": len(validation_rows)}
    approaches = list(predictions)

    human = human.set_index("recommendationid")
    irony = human["irony"].fillna(False).astype(bool)
    results = {"annotated_reviews": len(gold_ids), "irony_reviews": int(irony.sum()),
               "silver_reviews": len(silver), "silver_training": training, "approaches": approaches}
    if model_details:
        results["silver_models"] = model_details
    for approach in approaches:
        predicted = predictions[approach]
        results[approach] = {
            "all": evaluate(human, predicted, codes, polarity=approach != "keywords"),
            "irony_reviews": evaluate(human[irony], predicted.loc[irony[irony].index], codes, polarity=False),
            "non_irony_reviews": evaluate(human[~irony], predicted.loc[irony[~irony].index], codes, polarity=False),
        }
    _, llm_summary = agreement.compare(human.reset_index(), predictions["llm"].reset_index(), codes)
    results["llm_human_agreement"] = llm_summary

    table = human[[f"aspect_{c}" for c in codes] + ["irony"]].add_prefix("human_")
    for approach in approaches:
        table = table.join(predictions[approach][[f"aspect_{c}" for c in codes]].add_prefix(f"{approach}_"))
    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(results_dir / "aspects", timestamp) as output_dir:
        snapshots.write_json(results, output_dir, "metrics")
        snapshots.write_table(table.reset_index(), output_dir, "predictions")
        snapshots.write_manifest(output_dir, {
            "experiment": "aspects",
            "input": {name: {"dir": path.relative_to(annotations_dir).as_posix(),
                             "files": snapshots.read_manifest(path)["files"]} for name, path in inputs.items()},
            "silver": [{"dir": name, "files": snapshots.read_manifest(directory)["files"]}
                       for name, directory in zip(silver_names, silver_dirs)],
            "bertimbau": ({"dir": bertimbau_dir.relative_to(results_dir).as_posix(),
                           "files": snapshots.read_manifest(bertimbau_dir)["files"]}
                          if bertimbau_dir is not None else None),
            "features": feature_dir.relative_to(features_dir).as_posix(),
            "silver_models_features": {name: directory.relative_to(features_dir).as_posix()
                                       for name, directory in model_features.items()},
            "aspect_classification_config": settings,
            "aspects_version": aspects_config["version"],
        })
    return results_dir / "aspects" / timestamp


def keyword_predictions(texts: pd.Series, aspects: dict) -> pd.DataFrame:
    """Menção prevista por palavra-chave; a polaridade fica como 'menciona' (sem valor)."""
    return pd.DataFrame({f"aspect_{code}": np.where(sampling.keyword_matches(texts, aspect["keywords"]), "menciona", None)
                         for code, aspect in aspects.items()}, index=texts.index)


def silver_and_gold_features(feature_dir: Path, silver_ids: list[str], gold_ids: list[str]) -> tuple:
    """(features das reviews da prata, features das reviews do ouro), nas ordens dadas."""
    train_matrix, train_ids, _ = feature_sets.load(feature_dir, "train")
    test_matrix, test_ids, _ = feature_sets.load(feature_dir, "test")
    train_rows = pd.Series(range(len(train_ids)), index=train_ids)
    test_rows = pd.Series(range(len(test_ids)), index=test_ids)
    return train_matrix[train_rows.loc[silver_ids].to_numpy()], test_matrix[test_rows.loc[gold_ids].to_numpy()]


def choose_parameters(features, mentions: np.ndarray, fit_rows: np.ndarray, validation_rows: np.ndarray, spec: dict,
                      settings: dict, seed: int) -> tuple[dict, list[dict]]:
    """Ponto da grade com maior F1 médio de menção entre os aspectos, treinando nos jogos de
    treino da prata e medindo nos de validação. Grade com um ponto só não é avaliada."""
    grid = classifier.parameter_grid(spec.get("grid") or {})
    if len(grid) == 1:
        return grid[0], []
    search = []
    for parameters in grid:
        scores = []
        for column in range(mentions.shape[1]):
            fit_labels, validation_labels = mentions[fit_rows, column], mentions[validation_rows, column]
            if min(fit_labels.sum(), (~fit_labels).sum()) < settings["min_examples"] or not validation_labels.any():
                continue
            model = _build(spec, parameters, settings, seed).fit(features[fit_rows], fit_labels)
            scores.append(f1_score(validation_labels, model.predict(features[validation_rows]), zero_division=0))
        search.append({"parameters": parameters,
                       "validation_mention_f1_macro": round(float(np.mean(scores)), 4) if scores else None})
    best = max(search, key=lambda row: row["validation_mention_f1_macro"] or 0.0)
    return best["parameters"], search


def silver_model_predictions(features, gold_features, silver: pd.DataFrame, gold_ids: list[str], codes: list[str],
                             settings: dict, make_model) -> tuple[pd.DataFrame, dict]:
    """Por aspecto, um classificador de menção e um de polaridade (`make_model()` cria cada um),
    treinados nas features da prata e aplicados às do ouro."""
    silver = silver.set_index("recommendationid")

    predicted = pd.DataFrame(index=pd.Index(gold_ids, name="recommendationid"))
    training = {}
    for code in codes:
        labels = silver[f"aspect_{code}"]
        mentioned = labels.notna().to_numpy()
        training[code] = {"mentions": int(mentioned.sum())}
        column = np.full(len(gold_ids), None, dtype=object)
        if mentioned.sum() >= settings["min_examples"] and (~mentioned).sum() >= settings["min_examples"]:
            mention_model = make_model().fit(features, mentioned)
            predicted_mention = mention_model.predict(gold_features).astype(bool)
            polarity_labels = labels[mentioned]
            counts = polarity_labels.value_counts()
            frequent = counts[counts >= settings["min_examples"]].index
            training[code]["polarities"] = {str(k): int(v) for k, v in counts.items()}
            if len(frequent) >= 2:
                keep = polarity_labels.isin(frequent).to_numpy()
                polarity_model = make_model().fit(features[mentioned][keep], polarity_labels[keep])
                polarity = polarity_model.predict(gold_features)
            else:
                polarity = np.full(len(gold_ids), counts.index[0], dtype=object)
            column = np.where(predicted_mention, polarity, None)
        predicted[f"aspect_{code}"] = column
    return predicted, training


def evaluate(human: pd.DataFrame, predicted: pd.DataFrame, codes: list[str], polarity: bool) -> dict:
    rows = []
    for code in codes:
        truth = human[f"aspect_{code}"]
        guess = predicted.loc[human.index, f"aspect_{code}"]
        true_mention, predicted_mention = truth.notna().to_numpy(), guess.notna().to_numpy()
        precision, recall, f1, _ = precision_recall_fscore_support(
            true_mention, predicted_mention, average="binary", zero_division=0)
        row = {"aspect": code, "human_mentions": int(true_mention.sum()), "predicted_mentions": int(predicted_mention.sum()),
               "mention_precision": round(float(precision), 4), "mention_recall": round(float(recall), 4),
               "mention_f1": round(float(f1), 4)}
        if polarity:
            both = true_mention & predicted_mention
            row["both_mentioned"] = int(both.sum())
            row["polarity_accuracy"] = round(float(accuracy_score(truth[both], guess[both])), 4) if both.any() else None
            row["polarity_f1_macro"] = (round(float(f1_score(truth[both], guess[both], average="macro", zero_division=0)), 4)
                                        if both.any() else None)
        rows.append(row)
    evaluated = [row for row in rows if row["human_mentions"] > 0]
    return {"reviews": len(human),
            "mention_f1_macro": round(float(np.mean([row["mention_f1"] for row in evaluated])), 4) if evaluated else None,
            "aspects_with_human_mentions": len(evaluated),
            "per_aspect": rows}


def _build(spec: dict, parameters: dict, settings: dict, seed: int):
    """Classificador de um item de `silver_models`: parâmetros fixos (`parameters`) mais o ponto da grade."""
    return classifier.build(spec["model"], {**(spec.get("parameters") or {}), **parameters}, seed,
                            settings["class_weight"], scale=bool(spec.get("scale")))


def _logistic(settings: dict) -> LogisticRegression:
    return LogisticRegression(C=settings["C"], class_weight=settings["class_weight"], max_iter=2000)
