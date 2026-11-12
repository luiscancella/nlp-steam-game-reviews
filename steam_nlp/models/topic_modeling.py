"""Descoberta de tópicos com LDA e NMF.

O que faz:
    Ajusta um modelo de tópicos sobre uma matriz documento-termo:
      - "lda": LatentDirichletAllocation sobre contagens de palavras;
      - "nmf": fatoração NMF sobre TF-IDF.
    Para cada tópico, devolve as palavras de maior peso, a fração das reviews em
    que ele é o tópico dominante e as linhas com maior peso no tópico (exemplos).
    Calcula duas métricas de apoio à escolha do número de tópicos:
      - coerência NPMI: se as palavras principais de um tópico aparecem de fato
        juntas nas mesmas reviews (de -1 a 1; maior é melhor);
      - diversidade: fração de palavras distintas entre as principais de todos os
        tópicos (de 0 a 1; perto de 1, os tópicos não repetem palavras).
    As métricas ajudam, mas não decidem: a leitura das palavras e dos exemplos é
    o critério final. O módulo não lê nem grava arquivos.

O que espera:
    Matriz esparsa documento-termo (contagens para LDA, TF-IDF para NMF), o
    vocabulário na ordem das colunas, o número de tópicos, a seed e os limites
    de iteração e de palavras.

O que produz:
    TopicModelResult com os tópicos, a distribuição de tópicos por review
    (linhas somam 1; zero para review sem nenhum termo) e as métricas.
"""

from dataclasses import dataclass

import numpy as np
from scipy import sparse
from sklearn.decomposition import NMF, LatentDirichletAllocation

METHODS = ("lda", "nmf")


@dataclass
class Topic:
    index: int
    top_words: list[tuple[str, float]]
    share_of_reviews: float          # fração das reviews em que é o tópico dominante
    coherence: float                 # NPMI das palavras principais
    example_rows: list[int]          # linhas da matriz com maior peso no tópico


@dataclass
class TopicModelResult:
    method: str
    number_of_topics: int
    topics: list[Topic]
    document_topics: np.ndarray
    coherence: float                 # média do NPMI dos tópicos
    diversity: float


def fit(method: str, matrix: sparse.spmatrix, number_of_topics: int, seed: int, max_iter: int):
    """Ajusta o modelo e devolve (pesos tópico x termo, distribuição de tópicos por linha)."""
    if method == "lda":
        model = LatentDirichletAllocation(n_components=number_of_topics, learning_method="batch",
                                          max_iter=max_iter, random_state=seed)
    elif method == "nmf":
        model = NMF(n_components=number_of_topics, init="nndsvda", max_iter=max_iter, random_state=seed)
    else:
        raise ValueError(f"method deve ser um de {METHODS}")
    weights = model.fit_transform(matrix)
    return model.components_, normalize_rows(weights)


def normalize_rows(weights: np.ndarray) -> np.ndarray:
    totals = weights.sum(axis=1, keepdims=True)
    return np.divide(weights, totals, out=np.zeros_like(weights, dtype=float), where=totals > 0)


def top_word_indices(components: np.ndarray, number_of_words: int) -> np.ndarray:
    return np.argsort(-components, axis=1)[:, :number_of_words]


def npmi_coherence(binary_matrix: sparse.spmatrix, word_indices: np.ndarray) -> list[float]:
    """NPMI médio dos pares de palavras de cada tópico, com coocorrência por review.

    NPMI(i, j) = log(p(i, j) / (p(i) p(j))) / -log p(i, j); vale -1 se o par nunca
    aparece junto.
    """
    binary = sparse.csc_matrix(binary_matrix > 0, dtype=np.float64)
    number_of_documents = binary.shape[0]
    scores = []
    for indices in word_indices:
        columns = binary[:, indices]
        together = (columns.T @ columns).toarray() / number_of_documents
        alone = np.diag(together)
        pair_scores = []
        for first in range(len(indices)):
            for second in range(first + 1, len(indices)):
                joint = together[first, second]
                if joint == 0:
                    pair_scores.append(-1.0)
                elif joint == 1:
                    pair_scores.append(1.0)
                else:
                    pair_scores.append(np.log(joint / (alone[first] * alone[second])) / -np.log(joint))
        scores.append(float(np.mean(pair_scores)))
    return scores


def topic_diversity(components: np.ndarray, number_of_words: int) -> float:
    indices = top_word_indices(components, number_of_words)
    return len(np.unique(indices)) / indices.size


def run(method: str, matrix: sparse.spmatrix, vocabulary: list[str], number_of_topics: int, seed: int,
        max_iter: int, top_words: int, coherence_top_words: int, diversity_top_words: int,
        example_reviews: int) -> TopicModelResult:
    components, document_topics = fit(method, matrix, number_of_topics, seed, max_iter)
    coherences = npmi_coherence(matrix, top_word_indices(components, coherence_top_words))

    has_topic = document_topics.sum(axis=1) > 0
    dominant = document_topics.argmax(axis=1)
    reviews_with_topic = max(int(has_topic.sum()), 1)
    topics = []
    for index, word_indices in enumerate(top_word_indices(components, top_words)):
        examples = np.argsort(-document_topics[:, index], kind="stable")[:example_reviews]
        topics.append(Topic(
            index=index,
            top_words=[(vocabulary[word], float(components[index, word])) for word in word_indices],
            share_of_reviews=float(((dominant == index) & has_topic).sum() / reviews_with_topic),
            coherence=coherences[index],
            example_rows=[int(row) for row in examples if document_topics[row, index] > 0],
        ))
    return TopicModelResult(method, number_of_topics, topics, document_topics,
                            float(np.mean(coherences)), topic_diversity(components, diversity_top_words))
