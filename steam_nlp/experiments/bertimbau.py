"""BERTimbau treinado nos rótulos prata: previsões de aspecto e polaridade.

O que faz:
    - lê os rótulos prata mais recentes de cada etapa de `silver_stages` (llm-label,
      do treino), juntos, e descarta as reviews em que o LLM falhou;
    - separa uma parte dos jogos da prata (`validation_share`, por jogo) para escolher
      a melhor época, porque não há rótulo humano de aspecto fora do teste;
    - faz o fine-tuning do modelo de menção e depois o de polaridade
      (models.bertimbau), cada um partindo do BERTimbau original;
    - com `tune_mention_threshold`, escolhe o limiar de menção de cada aspecto nessa
      mesma validação da prata (nunca no ouro);
    - prevê aspectos e polaridades em todas as reviews da parte `predict_split`
      (teste). A avaliação contra o ouro fica no experimento `aspects`, que lê estas
      previsões: anotar mais reviews do ouro não exige treinar de novo.
    Os pesos treinados não são gravados (só as previsões), para poupar disco.

O que espera:
    O dicionário do configs/experiments.yaml e o do configs/aspects.yaml.

O que produz:
    results/bertimbau/<AAAAMMDD-HHMMSS>/ com predictions.parquet (uma linha por
    review do teste, colunas aspect_<CÓDIGO> com POS/NEG/NEU ou vazio),
    mention_probabilities.parquet (probabilidade de menção de cada aspecto, para
    estudar limiares sem treinar de novo), metrics.json (divisão da prata, histórico
    de treino por época e limiar de cada aspecto) e manifest.json.
"""

import gc
import logging
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit

from steam_nlp.annotation import taxonomy
from steam_nlp.annotation import workflow as annotation_workflow
from steam_nlp.config import ANNOTATIONS_DATA_DIR, PROCESSED_DATA_DIR, RESULTS_DIR
from steam_nlp.models import bertimbau
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)


def load_pretrained(settings: dict, num_labels: int):
    import os

    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    # A revisão só tem pytorch_model.bin (lido com weights_only pelo torch). Ao carregar um .bin, o
    # transformers abre uma thread que baixa a conversão para safetensors de outra revisão
    # (refs/pr/5, ~440 MB, nunca usada); a variável abaixo desliga essa thread.
    os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "1")
    tokenizer = AutoTokenizer.from_pretrained(settings["model"], revision=settings["model_revision"])
    model = AutoModelForSequenceClassification.from_pretrained(
        settings["model"], revision=settings["model_revision"], num_labels=num_labels, use_safetensors=False)
    return model, tokenizer


def run(config: dict, aspects_config: dict, processed_snapshot: str | None = None,
        processed_dir: Path = PROCESSED_DATA_DIR, annotations_dir: Path = ANNOTATIONS_DATA_DIR,
        results_dir: Path = RESULTS_DIR, now: datetime | None = None, load=load_pretrained,
        device: str | None = None) -> Path:
    import torch

    settings, seed = config["bertimbau"], config["seed"]
    aspects = aspects_config["aspects"]
    codes = list(aspects)
    device = device or bertimbau.device_for()
    processed_snapshot_dir = snapshots.resolve_snapshot_dir(processed_dir, processed_snapshot)
    snapshots.verify_snapshot(processed_snapshot_dir)
    reviews = snapshots.read_table(processed_snapshot_dir, "reviews").set_index("recommendationid")
    silver, silver_dirs = annotation_workflow.silver_labels(config["silver_stages"], processed_snapshot,
                                                            processed_dir, annotations_dir)
    silver = taxonomy.merge_aspects(silver, aspects_config)
    silver = silver[silver["irony"].notna()].join(reviews[["review", "appid"]], on="recommendationid")
    fit, validation = split_by_game(silver, settings["validation_share"], seed)
    target = reviews[reviews["split"] == settings["predict_split"]]
    logger.info("prata: %d reviews para treino, %d para validação; previsões em %d reviews",
                len(fit), len(validation), len(target))

    torch.manual_seed(seed)
    model, tokenizer = load(settings, len(codes))
    mention_model, mention_history, mention_epoch = bertimbau.fit_mention(
        model, tokenizer, fit["review"].tolist(), mention_matrix(fit, codes),
        validation["review"].tolist(), mention_matrix(validation, codes), settings, seed, device)
    if settings["tune_mention_threshold"]:
        validation_probabilities = bertimbau.mention_probabilities(
            mention_model, tokenizer, validation["review"].tolist(), settings, device)
        thresholds = bertimbau.choose_thresholds(validation_probabilities, mention_matrix(validation, codes),
                                                 settings["mention_threshold_candidates"], settings["mention_threshold"])
    else:
        thresholds = np.full(len(codes), settings["mention_threshold"], dtype=float)
    probabilities = bertimbau.mention_probabilities(mention_model, tokenizer, target["review"].tolist(), settings, device)
    mentioned = probabilities > thresholds
    del model, mention_model
    _free_memory(device)

    torch.manual_seed(seed)
    model, tokenizer = load(settings, len(bertimbau.POLARITIES))
    names = {code: aspect["name"] for code, aspect in aspects.items()}
    fit_pairs, validation_pairs = polarity_pairs(fit, codes, names), polarity_pairs(validation, codes, names)
    polarity_model, polarity_history, polarity_epoch = bertimbau.fit_polarity(
        model, tokenizer, fit_pairs["aspect_name"].tolist(), fit_pairs["review"].tolist(), fit_pairs["label"].tolist(),
        (validation_pairs["aspect_name"].tolist(), validation_pairs["review"].tolist(),
         validation_pairs["label"].tolist()), settings, seed, device)
    rows, columns = np.nonzero(mentioned)
    polarities = bertimbau.predict_polarity(polarity_model, tokenizer, [names[codes[c]] for c in columns],
                                            target["review"].iloc[rows].tolist(), settings, device)
    del model, polarity_model
    _free_memory(device)

    predictions = pd.DataFrame(None, index=target.index, columns=[f"aspect_{code}" for code in codes], dtype=object)
    for row, column, polarity in zip(rows, columns, polarities):
        predictions.iat[row, column] = polarity
    results = {
        "silver_reviews": len(silver), "fit_reviews": len(fit), "validation_reviews": len(validation),
        "validation_games": sorted(int(appid) for appid in validation["appid"].unique()),
        "fit_polarity_pairs": len(fit_pairs), "validation_polarity_pairs": len(validation_pairs),
        "predicted_reviews": len(target), "predicted_mentions": int(mentioned.sum()),
        "mention": {"best_epoch": mention_epoch, "history": mention_history,
                    "thresholds": {code: round(float(t), 2) for code, t in zip(codes, thresholds)}},
        "polarity": {"best_epoch": polarity_epoch, "history": polarity_history},
        "device": device,
        "mixed_precision": bertimbau.uses_mixed_precision(settings, device),
    }
    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(results_dir / "bertimbau", timestamp) as output_dir:
        snapshots.write_table(predictions.reset_index(), output_dir, "predictions")
        snapshots.write_table(pd.DataFrame(probabilities, index=target.index,
                                           columns=[f"probability_{code}" for code in codes]).reset_index(),
                              output_dir, "mention_probabilities")
        snapshots.write_json(results, output_dir, "metrics")
        snapshots.write_manifest(output_dir, {
            "experiment": "bertimbau",
            "input": {"processed_snapshot": processed_snapshot_dir.name,
                      "silver": [{"dir": directory.relative_to(annotations_dir).as_posix(),
                                  "files": snapshots.read_manifest(directory)["files"]}
                                 for directory in silver_dirs]},
            "bertimbau_config": settings,
            "seed": seed,
            "aspects_version": aspects_config["version"],
        })
    return results_dir / "bertimbau" / timestamp


def split_by_game(silver: pd.DataFrame, validation_share: float, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    splitter = GroupShuffleSplit(n_splits=1, test_size=validation_share, random_state=seed)
    fit_rows, validation_rows = next(splitter.split(silver, groups=silver["appid"]))
    return silver.iloc[fit_rows], silver.iloc[validation_rows]


def mention_matrix(labels: pd.DataFrame, codes: list[str]) -> np.ndarray:
    return labels[[f"aspect_{code}" for code in codes]].notna().to_numpy()


def polarity_pairs(labels: pd.DataFrame, codes: list[str], names: dict) -> pd.DataFrame:
    pairs = [{"aspect_name": names[code], "review": row["review"], "label": row[f"aspect_{code}"]}
             for _, row in labels.iterrows() for code in codes if pd.notna(row[f"aspect_{code}"])]
    return pd.DataFrame(pairs, columns=["aspect_name", "review", "label"])


def latest_run(results_dir: Path, processed_snapshot: str, silver_dirs: list[str]) -> Path | None:
    """Execução mais recente feita com o mesmo snapshot processado e os mesmos rótulos prata."""
    def silver_of(manifest):
        silver = manifest["input"]["silver"]
        return [silver["dir"]] if isinstance(silver, dict) else [item["dir"] for item in silver]   # dict: execuções antigas

    runs = [run for run in snapshots.list_snapshots(results_dir / "bertimbau")
            if (manifest := snapshots.read_manifest(results_dir / "bertimbau" / run))["input"]["processed_snapshot"]
            == processed_snapshot and silver_of(manifest) == list(silver_dirs)]
    return results_dir / "bertimbau" / runs[-1] if runs else None


def _free_memory(device: str) -> None:
    import torch

    gc.collect()
    if device == "mps":
        torch.mps.empty_cache()
    elif device == "cuda":
        torch.cuda.empty_cache()
