"""Coordenação do processamento data/raw -> data/processed.

O que faz:
    Lê um snapshot raw (o mais recente, se nenhum for indicado), confere seus
    hashes e aplica as etapas, cada uma implementada no próprio módulo:
        flatten -> cleaner -> filters -> language -> deduplication -> split
    Não transforma dados diretamente: só encadeia as etapas, junta as descartadas
    e monta o relatório.

O que espera:
    O dicionário do configs/preprocessing.yaml e, opcionalmente, o nome do
    snapshot raw.

O que produz:
    data/processed/<snapshot raw>_<version>/ com:
        reviews.parquet    reviews mantidas (texto limpo em `review`, original em
                           `review_raw`, idioma detectado, `split` e `fold`)
        discarded.parquet  reviews descartadas, com `discard_reason` e a parte do
                           jogo (`split`, `fold`)
        games.parquet      um jogo por linha e idioma, com metadados, totais da
                           Steam e a parte em que o jogo ficou
        report.json        quanto cada regra removeu, retenção por jogo e divisão
        manifest.json      snapshot raw de origem (com hashes), config usada,
                           contagens e commit do código
    Um snapshot processado nunca é sobrescrito: para outra configuração, mude
    `version` no config.
"""

import json
import logging
from pathlib import Path

import pandas as pd

from steam_nlp.config import PROCESSED_DATA_DIR, RAW_DATA_DIR
from steam_nlp.processing import cleaner, deduplication, filters, flatten, language, split
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)

RULES_IN_ORDER = [
    filters.REASON_NO_LETTER_OR_DIGIT,
    filters.REASON_TOO_SHORT,
    language.REASON_NON_LATIN_SCRIPT,
    language.REASON_FOREIGN_LANGUAGE,
    deduplication.REASON_DUPLICATE,
]


def run(config: dict, raw_snapshot: str | None = None, raw_dir: Path = RAW_DATA_DIR,
        processed_dir: Path = PROCESSED_DATA_DIR) -> Path:
    raw_snapshot_dir = snapshots.resolve_snapshot_dir(raw_dir, raw_snapshot)
    snapshots.verify_snapshot(raw_snapshot_dir)
    output_name = f"{raw_snapshot_dir.name}_{config['version']}"
    if (processed_dir / output_name).exists():
        raise FileExistsError(f"{processed_dir / output_name} já existe; mude `version` em "
                              "configs/preprocessing.yaml para processar com outra configuração")
    logger.info("raw: %s", raw_snapshot_dir)

    reviews, games = flatten.run(
        snapshots.read_table(raw_snapshot_dir, "reviews"),
        snapshots.read_table(raw_snapshot_dir, "games"),
        snapshots.read_table(raw_snapshot_dir, "collection_state"),
        config["languages"],
    )
    input_reviews = len(reviews)
    logger.info("entrada: %d reviews de %d jogos", input_reviews, reviews["appid"].nunique())

    reviews = cleaner.run(reviews)
    normalization = cleaner.describe_changes(reviews)
    before_filters = reviews

    kept, discarded_by_filters = filters.run(reviews, config["min_words"])
    kept, discarded_by_language = language.run(kept, **config["language_detection"])
    kept, discarded_as_duplicate = deduplication.run(kept)
    discarded = pd.concat([discarded_by_filters, discarded_by_language, discarded_as_duplicate]).sort_index()

    kept = split.run(kept, **config["split"])
    discarded = split.assign_by_game(discarded, kept)
    games = split.assign_by_game(games, kept)

    report = build_report(before_filters, kept, discarded, normalization)
    with snapshots.create_snapshot_dir(processed_dir, output_name) as output_dir:
        snapshots.write_table(kept.reset_index(drop=True), output_dir, "reviews")
        snapshots.write_table(discarded.reset_index(drop=True), output_dir, "discarded")
        snapshots.write_table(games, output_dir, "games")
        (output_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        snapshots.write_manifest(output_dir, {
            "layer": "processed",
            "snapshot": output_name,
            "input": {
                "layer": "raw",
                "snapshot": raw_snapshot_dir.name,
                "files": snapshots.read_manifest(raw_snapshot_dir)["files"],
            },
            "preprocessing_config": config,
            "counts": {"input_reviews": input_reviews, "kept": len(kept), "discarded": len(discarded)},
        })
    return processed_dir / output_name


def build_report(reviews: pd.DataFrame, kept: pd.DataFrame, discarded: pd.DataFrame,
                 normalization: dict) -> dict:
    """Relatório por regra (na ordem aplicada) e retenção por jogo."""
    total = len(reviews)

    def percent(part: int, whole: int) -> float | None:
        return round(100 * part / whole, 2) if whole else None

    rules = []
    for reason in RULES_IN_ORDER:
        removed = discarded[discarded["discard_reason"] == reason]
        rules.append({
            "reason": reason,
            "removed": len(removed),
            "percent_of_input": percent(len(removed), total),
            "percent_positive_in_removed": percent(int(removed["voted_up"].sum()), len(removed)),
        })

    before_by_game = reviews.groupby("appid").size()
    after_by_game = kept.groupby("appid").size().reindex(before_by_game.index, fill_value=0)
    names = reviews.drop_duplicates("appid").set_index("appid")["game_name"]
    retention = sorted(
        ({"appid": int(appid), "game_name": names.get(appid), "before": int(before),
          "after": int(after_by_game[appid]), "percent_kept": percent(int(after_by_game[appid]), int(before))}
         for appid, before in before_by_game.items()),
        key=lambda row: row["percent_kept"],
    )
    return {
        "input_reviews": total,
        "normalization": {**normalization, "percent_text_changed": percent(normalization["text_changed"], total)},
        "rules": rules,
        "kept": {
            "reviews": len(kept),
            "percent_of_input": percent(len(kept), total),
            "percent_positive": percent(int(kept["voted_up"].sum()), len(kept)),
            "median_words": float(kept["word_count"].median()) if len(kept) else None,
            "undetermined_language": int((kept["detected_language"] == language.UNDETERMINED).sum()),
        },
        "retention_by_game": retention,
        "split": [
            {
                "split": split_name,
                "games": int(part["appid"].nunique()),
                "reviews": len(part),
                "percent_of_kept": percent(len(part), len(kept)),
                "percent_negative": percent(int((~part["voted_up"].astype(bool)).sum()), len(part)),
                "game_names": sorted(part["game_name"].dropna().unique().tolist()),
            }
            for split_name in (split.TRAIN, split.VALIDATION, split.TEST)
            for part in [kept[kept["split"] == split_name]]
        ],
    }
