"""Representação das reviews por contagem de palavras ou TF-IDF.

O que faz:
    Monta um vetorizador do scikit-learn (CountVectorizer ou TfidfVectorizer) a
    partir de um conjunto de parâmetros do configs/experiments.yaml, ajusta o
    vocabulário (e os pesos IDF) só nas reviews de treino e transforma todas as
    partes da divisão com esse mesmo vocabulário. Ajustar no treino evita que o
    vocabulário ou o peso das palavras venham de validação e teste.

    As stopwords são lidas de arquivos (uma palavra por linha, # para
    comentários) e recebem o mesmo pré-processamento do texto (minúsculas e,
    se configurado, remoção de acentos), para que a comparação com os tokens
    seja coerente. Os n-gramas são formados depois da remoção das stopwords.

O que espera:
    Reviews processadas com `recommendationid`, `review` e `split`, e um
    dicionário de parâmetros: representation (counts ou tfidf), lowercase,
    strip_accents, token_pattern, stopword_files (opcional), ngram_range,
    min_df e max_df.

O que produz:
    TextFeatures: vocabulário, uma matriz esparsa por parte da divisão e os
    recommendationid de cada linha, na mesma ordem.
"""

from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from scipy import sparse
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer, strip_accents_unicode

from steam_nlp.config import PROJECT_ROOT

REPRESENTATIONS = {"counts": CountVectorizer, "tfidf": TfidfVectorizer}


@dataclass
class TextFeatures:
    vocabulary: list[str]
    matrices: dict[str, sparse.csr_matrix]
    recommendation_ids: dict[str, list[str]]


def read_stopword_file(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def load_stopwords(stopword_files: list[str], lowercase: bool, strip_accents: bool,
                   root: Path = PROJECT_ROOT) -> list[str]:
    """Stopwords de todos os arquivos, com o mesmo pré-processamento aplicado ao texto."""
    words = set()
    for name in stopword_files:
        for word in read_stopword_file(root / name):
            word = word.lower() if lowercase else word
            words.add(strip_accents_unicode(word) if strip_accents else word)
    return sorted(words)


def build_vectorizer(parameters: dict, root: Path = PROJECT_ROOT):
    representation = parameters["representation"]
    if representation not in REPRESENTATIONS:
        raise ValueError(f"representation deve ser uma de {sorted(REPRESENTATIONS)}")
    stopword_files = parameters.get("stopword_files") or []
    stopwords = load_stopwords(stopword_files, parameters["lowercase"], parameters["strip_accents"], root)
    return REPRESENTATIONS[representation](
        lowercase=parameters["lowercase"],
        strip_accents="unicode" if parameters["strip_accents"] else None,
        token_pattern=parameters["token_pattern"],
        stop_words=stopwords or None,
        ngram_range=tuple(parameters["ngram_range"]),
        min_df=parameters["min_df"],
        max_df=parameters["max_df"],
    )


def run(reviews: pd.DataFrame, parameters: dict, fit_split: str = "train",
        root: Path = PROJECT_ROOT) -> TextFeatures:
    if fit_split not in set(reviews["split"]):
        raise ValueError(f"não há reviews na parte {fit_split!r} para ajustar o vocabulário")
    vectorizer = build_vectorizer(parameters, root)
    vectorizer.fit(reviews.loc[reviews["split"] == fit_split, "review"])

    matrices, recommendation_ids = {}, {}
    for split_name, part in reviews.groupby("split", sort=True):
        matrices[split_name] = sparse.csr_matrix(vectorizer.transform(part["review"]))
        recommendation_ids[split_name] = part["recommendationid"].tolist()
    return TextFeatures(vectorizer.get_feature_names_out().tolist(), matrices, recommendation_ids)
