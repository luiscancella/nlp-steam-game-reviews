"""Experimento de modelagem de tópicos para validar a taxonomia de aspectos.

O que faz:
    Lê o snapshot processado (o mais recente, se nenhum for indicado), garante os
    conjuntos de features de `topic_modeling` (gera ou reaproveita, via
    feature_sets), ajusta LDA e NMF para cada número de tópicos configurado,
    só nas reviews da parte `split` (treino), e grava os resultados. Para cada
    tópico, junta às palavras os jogos que mais contribuem para ele (tópico
    concentrado num jogo indica vocabulário do jogo, não aspecto) e reviews de
    exemplo. Não implementa os modelos: só coordena features, modelos e saída.

    Nos exemplos, são puladas as reviews que repetem uma frase ou palavra (menos
    de MIN_DISTINCT_WORD_RATIO de palavras distintas, como "lixo lixo lixo…"):
    são 0,06% da base, mas concentram um termo e tomariam as vagas de exemplo
    (PROJETO.md O004). Só a exibição muda; tópicos e dados não.

O que espera:
    O dicionário do configs/experiments.yaml e, opcionalmente, o nome do
    snapshot processado.

O que produz:
    results/topic_modeling/<AAAAMMDD-HHMMSS>/ com:
        metrics.json                coerência NPMI e diversidade por método e número de tópicos
        topics_<método>_k<k>.json   tópicos completos (palavras, pesos, jogos, exemplos)
        topicos_<método>_k<k>.md    os mesmos tópicos em texto, com campo para a
                                    classificação humana (aspecto / não é aspecto /
                                    candidato a aspecto novo)
        manifest.json               snapshot e features de origem (com hashes), config
                                    usada e commit do código
"""

import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from steam_nlp.config import FEATURES_DATA_DIR, PROCESSED_DATA_DIR, PROJECT_ROOT, RESULTS_DIR
from steam_nlp.experiments import feature_sets
from steam_nlp.models import topic_modeling
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)

EXAMPLE_LENGTH = 300
MIN_DISTINCT_WORD_RATIO = 0.3
EXAMPLE_CANDIDATES_PER_SLOT = 10


def run(config: dict, processed_snapshot: str | None = None, processed_dir: Path = PROCESSED_DATA_DIR,
        features_dir: Path = FEATURES_DATA_DIR, results_dir: Path = RESULTS_DIR,
        root: Path = PROJECT_ROOT, now: datetime | None = None) -> Path:
    settings = config["topic_modeling"]
    processed_snapshot_dir = snapshots.resolve_snapshot_dir(processed_dir, processed_snapshot)
    snapshots.verify_snapshot(processed_snapshot_dir)
    feature_dirs = {
        "lda": feature_sets.ensure(config, settings["lda_features"], processed_snapshot_dir, features_dir, root),
        "nmf": feature_sets.ensure(config, settings["nmf_features"], processed_snapshot_dir, features_dir, root),
    }
    reviews = snapshots.read_table(processed_snapshot_dir, "reviews").set_index("recommendationid")

    runs = []
    for method, feature_dir in feature_dirs.items():
        matrix, ids, vocabulary = feature_sets.load(feature_dir, settings["split"])
        split_reviews = reviews.loc[ids]
        for number_of_topics in settings["numbers_of_topics"]:
            logger.info("%s com %d tópicos em %d reviews", method.upper(), number_of_topics, matrix.shape[0])
            result = topic_modeling.run(
                method, matrix, vocabulary, number_of_topics, config["seed"],
                max_iter=settings[f"{method}_max_iter"], top_words=settings["top_words"],
                coherence_top_words=settings["coherence_top_words"],
                diversity_top_words=settings["diversity_top_words"],
                example_reviews=settings["example_reviews"] * EXAMPLE_CANDIDATES_PER_SLOT,
            )
            runs.append((result, describe_topics(result, split_reviews, settings["top_games"],
                                                 settings["example_reviews"])))

    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(results_dir / "topic_modeling", timestamp) as output_dir:
        metrics = [{"method": result.method, "number_of_topics": result.number_of_topics,
                    "coherence_npmi": round(result.coherence, 4), "diversity": round(result.diversity, 4)}
                   for result, _ in runs]
        snapshots.write_json(metrics, output_dir, "metrics")
        for result, topics in runs:
            name = f"{result.method}_k{result.number_of_topics}"
            snapshots.write_json(topics, output_dir, f"topics_{name}")
            (output_dir / f"topicos_{name}.md").write_text(
                topics_markdown(result, topics, processed_snapshot_dir.name, settings["split"]), encoding="utf-8")
        snapshots.write_manifest(output_dir, {
            "experiment": "topic_modeling",
            "input": {
                "processed_snapshot": processed_snapshot_dir.name,
                "features": {method: {"dir": path.relative_to(features_dir).as_posix(),
                                      "files": snapshots.read_manifest(path)["files"]}
                             for method, path in feature_dirs.items()},
            },
            "seed": config["seed"],
            "topic_modeling_config": settings,
            "feature_sets_config": {name: config["feature_sets"][name]
                                    for name in (settings["lda_features"], settings["nmf_features"])},
        })
    return results_dir / "topic_modeling" / timestamp


def describe_topics(result: topic_modeling.TopicModelResult, split_reviews, top_games: int,
                    example_reviews: int) -> list[dict]:
    """Tópicos com jogos que mais contribuem e exemplos, prontos para gravar."""
    has_topic = result.document_topics.sum(axis=1) > 0
    dominant = np.where(has_topic, result.document_topics.argmax(axis=1), -1)
    game_names = split_reviews["game_name"].to_numpy()
    described = []
    for topic in result.topics:
        in_topic = game_names[dominant == topic.index]
        games, counts = np.unique(in_topic, return_counts=True)
        order = np.argsort(-counts)[:top_games]
        described.append({
            "topic": topic.index,
            "share_of_reviews": round(topic.share_of_reviews, 4),
            "coherence_npmi": round(topic.coherence, 4),
            "top_words": [{"word": word, "weight": round(weight, 4)} for word, weight in topic.top_words],
            "top_games": [{"game": str(games[i]), "share_of_topic": round(counts[i] / len(in_topic), 4)}
                          for i in order],
            "examples": [{
                "recommendationid": str(split_reviews.index[row]),
                "game": str(split_reviews.iloc[row]["game_name"]),
                "voted_up": bool(split_reviews.iloc[row]["voted_up"]),
                "review": _shorten(split_reviews.iloc[row]["review"]),
            } for row in _readable_examples(topic.example_rows, split_reviews, example_reviews)],
        })
    return described


def distinct_word_ratio(text: str) -> float:
    words = re.findall(r"\w+", str(text).lower())
    return len(set(words)) / len(words) if words else 1.0


def _readable_examples(rows: list[int], split_reviews, limit: int) -> list[int]:
    """Primeiras linhas (por peso no tópico) que não são repetição de uma frase."""
    readable = [row for row in rows if distinct_word_ratio(split_reviews.iloc[row]["review"]) >= MIN_DISTINCT_WORD_RATIO]
    return readable[:limit]


def topics_markdown(result: topic_modeling.TopicModelResult, topics: list[dict], processed_snapshot: str,
                    split: str) -> str:
    lines = [
        f"# Tópicos: {result.method.upper()} com {result.number_of_topics} tópicos",
        "",
        f"Snapshot processado `{processed_snapshot}`, parte `{split}`. "
        f"Coerência NPMI média {result.coherence:.3f}; diversidade {result.diversity:.3f}.",
        "",
        "Para cada tópico, preencha a classificação com um dos aspectos de `configs/aspects.yaml`, "
        "**não é aspecto** (opinião genérica ou vocabulário de um jogo) ou **candidato a aspecto novo**.",
        "",
    ]
    for topic in sorted(topics, key=lambda item: -item["share_of_reviews"]):
        games = ", ".join(f"{game['game']} ({100 * game['share_of_topic']:.0f}%)" for game in topic["top_games"])
        lines += [
            f"## Tópico {topic['topic']}: {100 * topic['share_of_reviews']:.1f}% das reviews "
            f"(NPMI {topic['coherence_npmi']:.3f})",
            "",
            "**Palavras:** " + ", ".join(word["word"] for word in topic["top_words"]),
            "",
            f"**Jogos que mais contribuem:** {games}",
            "",
            "**Exemplos:**",
            "",
        ]
        lines += [f"- ({example['game']}, {'+' if example['voted_up'] else '-'}) {example['review']}"
                  for example in topic["examples"]]
        lines += ["", "**Classificação:** _a preencher_", ""]
    return "\n".join(lines)


def _shorten(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= EXAMPLE_LENGTH else text[: EXAMPLE_LENGTH - 1] + "…"
