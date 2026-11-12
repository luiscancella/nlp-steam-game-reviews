import pandas as pd
import pytest

from steam_nlp.config import load_config
from steam_nlp.features import tfidf

PARAMETERS = {
    "representation": "counts",
    "lowercase": True,
    "strip_accents": True,
    "token_pattern": r"(?u)\b[^\W\d_]{2,}\b",
    "ngram_range": [1, 1],
    "min_df": 1,
    "max_df": 1.0,
}


def make_reviews(rows):
    return pd.DataFrame(rows, columns=["recommendationid", "split", "review"])


def test_stopword_files_ignore_comments_and_receive_text_preprocessing(tmp_path):
    (tmp_path / "lista.txt").write_text("# comentário\nNão\n\n  você  \njogo\n", encoding="utf-8")

    words = tfidf.load_stopwords(["lista.txt"], lowercase=True, strip_accents=True, root=tmp_path)

    assert words == ["jogo", "nao", "voce"]


def test_stopwords_remove_accented_and_unaccented_forms(tmp_path):
    (tmp_path / "lista.txt").write_text("não\n", encoding="utf-8")
    reviews = make_reviews([("1", "train", "Não roda, nao abre, otimização péssima"),
                            ("2", "train", "otimizacao ruim")])

    features = tfidf.run(reviews, {**PARAMETERS, "stopword_files": ["lista.txt"]}, root=tmp_path)

    assert "nao" not in features.vocabulary
    assert features.vocabulary.count("otimizacao") == 1   # as duas grafias viram um termo


def test_vocabulary_is_fitted_only_on_train_and_applied_to_every_split():
    reviews = make_reviews([
        ("1", "train", "gráficos bonitos"),
        ("2", "test", "gráficos servidor"),
        ("3", "validation", "servidor caiu"),
        ("4", "train", "bonitos mesmo"),
    ])

    features = tfidf.run(reviews, PARAMETERS)

    assert "servidor" not in features.vocabulary   # só aparece fora do treino
    assert set(features.matrices) == {"train", "validation", "test"}
    assert features.recommendation_ids == {"test": ["2"], "train": ["1", "4"], "validation": ["3"]}
    test_terms = dict(zip(features.vocabulary, features.matrices["test"].toarray()[0]))
    assert test_terms["graficos"] == 1


def test_numbers_and_single_letters_are_not_terms():
    features = tfidf.run(make_reviews([("1", "train", "nota 10/10 q jogo 2042 fps")]), PARAMETERS)

    assert features.vocabulary == ["fps", "jogo", "nota"]


def test_tfidf_representation_and_invalid_representation():
    reviews = make_reviews([("1", "train", "bug bug crash"), ("2", "train", "crash feio")])

    features = tfidf.run(reviews, {**PARAMETERS, "representation": "tfidf"})

    assert features.matrices["train"].dtype.kind == "f"
    with pytest.raises(ValueError, match="representation"):
        tfidf.run(reviews, {**PARAMETERS, "representation": "word2vec"})


def test_fit_split_must_exist():
    with pytest.raises(ValueError, match="train"):
        tfidf.run(make_reviews([("1", "test", "texto qualquer")]), PARAMETERS)


def test_project_topic_feature_sets_share_vocabulary_parameters():
    feature_sets = load_config("experiments")["feature_sets"]

    counts, tfidf_set = feature_sets["topics_counts"], feature_sets["topics_tfidf"]

    assert counts["representation"] == "counts" and tfidf_set["representation"] == "tfidf"
    assert {k: v for k, v in counts.items() if k != "representation"} == \
        {k: v for k, v in tfidf_set.items() if k != "representation"}
