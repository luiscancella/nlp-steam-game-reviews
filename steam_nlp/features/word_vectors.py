"""Vetores de palavras (word2vec) treinados no corpus e o vetor médio de cada review.

O que faz:
    Treina um word2vec (gensim) só com as reviews da parte `fit_split` (por padrão, o
    treino), para que nada da validação e do teste entre nos vetores, e representa
    cada review, de todas as partes, pela média dos vetores das suas palavras
    conhecidas. Review sem nenhuma palavra do vocabulário fica com o vetor zero.
    As palavras são extraídas em minúsculas pelo `token_pattern`, o mesmo esquema do
    TF-IDF. Para o resultado ser reproduzível, o treino usa uma thread só e uma função
    de hash fixa (a `hash` do Python muda a cada execução).

O que espera:
    Tabela de reviews com `review` e `split`, o dicionário do conjunto de features
    (vector_size, window, min_count, skip_gram, epochs, token_pattern) e a seed.

O que produz:
    Matriz float32 (reviews × vector_size), na ordem da tabela, e o tamanho do vocabulário.
"""

import re
import zlib

import numpy as np
import pandas as pd


def run(reviews: pd.DataFrame, parameters: dict, seed: int, fit_split: str = "train") -> tuple[np.ndarray, int]:
    from gensim.models import Word2Vec

    if fit_split not in set(reviews["split"]):
        raise ValueError(f"não há reviews na parte {fit_split!r} para treinar os vetores de palavras")
    pattern = re.compile(parameters["token_pattern"])
    tokens = [pattern.findall(text.lower()) for text in reviews["review"]]
    fit_tokens = [words for words, split in zip(tokens, reviews["split"]) if split == fit_split]
    model = Word2Vec(sentences=fit_tokens, vector_size=parameters["vector_size"], window=parameters["window"],
                     min_count=parameters["min_count"], sg=int(parameters["skip_gram"]), epochs=parameters["epochs"],
                     seed=seed, workers=1, hashfxn=_stable_hash)

    vectors = np.zeros((len(tokens), parameters["vector_size"]), dtype=np.float32)
    for row, words in enumerate(tokens):
        known = [word for word in words if word in model.wv.key_to_index]
        if known:
            vectors[row] = model.wv[known].mean(axis=0)
    return vectors, len(model.wv.key_to_index)


def _stable_hash(word: str) -> int:
    return zlib.crc32(word.encode("utf-8"))
