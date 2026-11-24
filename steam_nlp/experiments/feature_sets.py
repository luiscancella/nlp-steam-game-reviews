"""Geração, gravação e leitura dos conjuntos de features em data/features.

O que faz:
    Gera um conjunto de features nomeado no configs/experiments.yaml
    (`feature_sets`) a partir de um snapshot processado e o grava em
    data/features/<snapshot processado>/<nome>/. Dois tipos, pelo campo
    `representation`:
      - `counts` ou `tfidf`: matriz esparsa documento-termo (steam_nlp.features.tfidf);
      - `embeddings`: matriz densa com um vetor por review, de um encoder
        pré-treinado congelado (steam_nlp.features.embeddings);
      - `word2vec`: matriz densa com a média dos vetores de palavras de cada review,
        treinados só no treino (steam_nlp.features.word_vectors).
    Um conjunto já gravado é reaproveitado, desde que os parâmetros e os arquivos de
    stopwords sejam os mesmos de quando foi gerado; se mudaram, a execução para e
    pede outro nome, para que dois resultados nunca usem o mesmo nome com features
    diferentes.

O que espera:
    O dicionário do configs/experiments.yaml, o nome do conjunto e o diretório
    do snapshot processado.

O que produz:
    <parte>.npz (matriz esparsa) ou <parte>.npy (matriz densa) de cada parte da
    divisão, rows.parquet (recommendationid, split e linha na matriz da parte),
    vocabulary.json (só nos conjuntos esparsos) e manifest.json (snapshot de origem
    com hashes, parâmetros, hash dos arquivos de stopwords e dimensões).
"""

import logging
from pathlib import Path

import pandas as pd

from steam_nlp.config import FEATURES_DATA_DIR, PROJECT_ROOT
from steam_nlp.features import embeddings, tfidf, word_vectors
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)

EMBEDDINGS, WORD2VEC = "embeddings", "word2vec"
DENSE = (EMBEDDINGS, WORD2VEC)


def ensure(config: dict, name: str, processed_snapshot_dir: Path, features_dir: Path = FEATURES_DATA_DIR,
           root: Path = PROJECT_ROOT, embed=embeddings.run) -> Path:
    """Diretório do conjunto: reaproveita o gravado (se compatível) ou gera um novo."""
    parameters = _parameters(config, name)
    feature_dir = features_dir / processed_snapshot_dir.name / name
    if not feature_dir.exists():
        return build(config, name, processed_snapshot_dir, features_dir, root, embed)

    snapshots.verify_snapshot(feature_dir)
    manifest = snapshots.read_manifest(feature_dir)
    if manifest["parameters"] != parameters or manifest["stopword_files"] != _describe_stopwords(parameters, root):
        raise ValueError(
            f"o conjunto de features {name!r} já existe em {feature_dir} com parâmetros ou stopwords diferentes "
            "dos atuais; dê outro nome ao conjunto em configs/experiments.yaml para gerar um novo")
    logger.info("features %s: reaproveitando %s", name, feature_dir)
    return feature_dir


def build(config: dict, name: str, processed_snapshot_dir: Path, features_dir: Path = FEATURES_DATA_DIR,
          root: Path = PROJECT_ROOT, embed=embeddings.run) -> Path:
    parameters = _parameters(config, name)
    snapshots.verify_snapshot(processed_snapshot_dir)
    reviews = snapshots.read_table(processed_snapshot_dir, "reviews")
    if parameters["representation"] == EMBEDDINGS:
        logger.info("features %s: calculando embeddings de %d reviews com %s", name, len(reviews), parameters["model"])
        vectors = embed(reviews["review"].tolist(), parameters)
        return _write_dense(name, parameters, reviews, vectors, processed_snapshot_dir, features_dir, {})
    if parameters["representation"] == WORD2VEC:
        logger.info("features %s: treinando word2vec no treino e vetorizando %d reviews", name, len(reviews))
        vectors, vocabulary_size = word_vectors.run(reviews, parameters, config["seed"])
        return _write_dense(name, parameters, reviews, vectors, processed_snapshot_dir, features_dir,
                            {"vocabulary_size": vocabulary_size, "seed": config["seed"]})
    features = tfidf.run(reviews, parameters, root=root)

    rows = pd.concat([
        pd.DataFrame({"recommendationid": ids, "split": split_name, "row": range(len(ids))})
        for split_name, ids in features.recommendation_ids.items()
    ], ignore_index=True)
    with snapshots.create_snapshot_dir(features_dir / processed_snapshot_dir.name, name) as output_dir:
        for split_name, matrix in features.matrices.items():
            snapshots.write_sparse_matrix(matrix, output_dir, split_name)
        snapshots.write_table(rows, output_dir, "rows")
        snapshots.write_json(features.vocabulary, output_dir, "vocabulary")
        snapshots.write_manifest(output_dir, {
            "layer": "features",
            "feature_set": name,
            "input": {
                "layer": "processed",
                "snapshot": processed_snapshot_dir.name,
                "files": snapshots.read_manifest(processed_snapshot_dir)["files"],
            },
            "parameters": parameters,
            "stopword_files": _describe_stopwords(parameters, root),
            "vocabulary_size": len(features.vocabulary),
            "shapes": {split_name: list(matrix.shape) for split_name, matrix in features.matrices.items()},
        })
    feature_dir = features_dir / processed_snapshot_dir.name / name
    logger.info("features %s: %d termos -> %s", name, len(features.vocabulary), feature_dir)
    return feature_dir


def _write_dense(name: str, parameters: dict, reviews: pd.DataFrame, vectors, processed_snapshot_dir: Path,
                 features_dir: Path, details: dict) -> Path:
    """Grava uma matriz densa (uma linha por review, na ordem da tabela) separada por parte da divisão."""
    splits = reviews["split"].to_numpy()
    rows, shapes = [], {}
    with snapshots.create_snapshot_dir(features_dir / processed_snapshot_dir.name, name) as output_dir:
        for split_name in sorted(set(splits)):
            selected = splits == split_name
            ids = reviews.loc[selected, "recommendationid"].tolist()
            snapshots.write_array(vectors[selected], output_dir, split_name)
            rows.append(pd.DataFrame({"recommendationid": ids, "split": split_name, "row": range(len(ids))}))
            shapes[split_name] = [len(ids), int(vectors.shape[1])]
        snapshots.write_table(pd.concat(rows, ignore_index=True), output_dir, "rows")
        snapshots.write_manifest(output_dir, {
            "layer": "features",
            "feature_set": name,
            "input": {
                "layer": "processed",
                "snapshot": processed_snapshot_dir.name,
                "files": snapshots.read_manifest(processed_snapshot_dir)["files"],
            },
            "parameters": parameters,
            "stopword_files": {},
            "shapes": shapes,
            **details,
        })
    feature_dir = features_dir / processed_snapshot_dir.name / name
    logger.info("features %s: %d dimensões -> %s", name, vectors.shape[1], feature_dir)
    return feature_dir


def load(feature_dir: Path, split: str) -> tuple:
    """(matriz da parte, recommendationid de cada linha, vocabulário). Nos conjuntos densos
    (embeddings e word2vec) o vocabulário é None."""
    snapshots.verify_snapshot(feature_dir)
    rows = snapshots.read_table(feature_dir, "rows")
    ids = rows[rows["split"] == split].sort_values("row")["recommendationid"].tolist()
    if snapshots.read_manifest(feature_dir)["parameters"]["representation"] in DENSE:
        return snapshots.read_array(feature_dir, split), ids, None
    return snapshots.read_sparse_matrix(feature_dir, split), ids, snapshots.read_json(feature_dir, "vocabulary")


def _parameters(config: dict, name: str) -> dict:
    if name not in config["feature_sets"]:
        raise ValueError(f"conjunto de features {name!r} não está em configs/experiments.yaml")
    return config["feature_sets"][name]


def _describe_stopwords(parameters: dict, root: Path) -> dict:
    return {name: snapshots.describe_file(root / name)["sha256"] for name in parameters.get("stopword_files") or []}
