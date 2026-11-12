import numpy as np
import pytest
from scipy import sparse
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer

from steam_nlp.models import topic_modeling

THEMES = {
    "desempenho": "fps trava otimização placa travamento queda",
    "preco": "preço caro promoção reais dlc desconto",
    "historia": "história personagens final enredo narrativa roteiro",
}


def corpus(reviews_per_theme=40, seed=0):
    """Reviews sintéticas: cada uma sorteia 4 palavras de um só tema."""
    generator = np.random.default_rng(seed)
    texts, labels = [], []
    for theme, words in THEMES.items():
        vocabulary = words.split()
        for _ in range(reviews_per_theme):
            texts.append(" ".join(generator.choice(vocabulary, size=4)))
            labels.append(theme)
    return texts, labels


def run(method, number_of_topics=3):
    texts, labels = corpus()
    vectorizer = (CountVectorizer() if method == "lda" else TfidfVectorizer())
    matrix = vectorizer.fit_transform(texts)
    result = topic_modeling.run(method, matrix, vectorizer.get_feature_names_out().tolist(), number_of_topics,
                                seed=42, max_iter=200, top_words=4, coherence_top_words=4,
                                diversity_top_words=4, example_reviews=3)
    return result, labels


@pytest.mark.parametrize("method", ["lda", "nmf"])
def test_each_theme_becomes_one_topic(method):
    result, _ = run(method)

    theme_of_topic = []
    for topic in result.topics:
        words = {word for word, _ in topic.top_words}
        matches = [theme for theme, theme_words in THEMES.items() if words <= set(theme_words.split())]
        assert len(matches) == 1, f"tópico mistura temas: {words}"
        theme_of_topic.append(matches[0])
    assert sorted(theme_of_topic) == sorted(THEMES)


@pytest.mark.parametrize("method", ["lda", "nmf"])
def test_shares_examples_and_metrics_are_consistent(method):
    result, labels = run(method)

    assert sum(topic.share_of_reviews for topic in result.topics) == pytest.approx(1.0)
    assert np.allclose(result.document_topics.sum(axis=1), 1.0)
    for topic in result.topics:
        example_themes = {labels[row] for row in topic.example_rows}
        assert len(example_themes) == 1 and len(topic.example_rows) == 3
    assert result.diversity == 1.0          # temas sem palavras em comum
    assert result.coherence > 0


def test_npmi_extremes():
    # colunas: 0 e 1 sempre juntas; 2 e 3 nunca juntas
    binary = sparse.csr_matrix(np.array([
        [1, 1, 1, 0],
        [1, 1, 0, 1],
        [0, 0, 1, 0],
        [0, 0, 0, 1],
    ]))

    always_together, never_together = topic_modeling.npmi_coherence(binary, np.array([[0, 1], [2, 3]]))

    assert always_together == pytest.approx(1.0)
    assert never_together == pytest.approx(-1.0)


def test_diversity_counts_repeated_words_between_topics():
    components = np.array([[3.0, 2.0, 0.0, 0.0], [3.0, 0.0, 2.0, 0.0]])   # a palavra 0 é a principal dos dois

    assert topic_modeling.topic_diversity(components, number_of_words=2) == 0.75


def test_reviews_without_terms_have_no_topic():
    weights = np.array([[2.0, 2.0], [0.0, 0.0]])

    assert topic_modeling.normalize_rows(weights).tolist() == [[0.5, 0.5], [0.0, 0.0]]


def test_unknown_method_is_rejected():
    with pytest.raises(ValueError, match="method"):
        topic_modeling.fit("bertopic", sparse.csr_matrix(np.eye(3)), 2, seed=1, max_iter=5)
