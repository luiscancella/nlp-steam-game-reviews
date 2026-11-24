import numpy as np
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer

from steam_nlp.evaluation import metrics
from steam_nlp.models import classifier

TRAIN = ["jogo bom demais", "muito bom recomendo", "excelente e bom", "ruim e travando", "péssimo não recomendo",
         "lixo ruim", "bom jogo", "horrível ruim"]
TRAIN_LABELS = ["positiva", "positiva", "positiva", "negativa", "negativa", "negativa", "positiva", "negativa"]
VALIDATION = ["bom e excelente", "ruim demais"]
VALIDATION_LABELS = ["positiva", "negativa"]


@pytest.mark.parametrize("name, grid", [
    ("logistic_regression", {"C": [0.01, 10.0]}),
    ("linear_svm", {"C": [0.01, 1.0]}),
    ("naive_bayes", {"alpha": [0.1, 1.0]}),
])
def test_models_learn_simple_polarity_and_report_the_search(name, grid):
    vectorizer = TfidfVectorizer().fit(TRAIN)

    model, parameters, search = classifier.select_and_train(
        name, grid, vectorizer.transform(TRAIN), TRAIN_LABELS, vectorizer.transform(VALIDATION), VALIDATION_LABELS,
        seed=1, class_weight="balanced" if name != "naive_bayes" else None)

    assert list(model.predict(vectorizer.transform(["bom recomendo", "ruim lixo"]))) == ["positiva", "negativa"]
    assert len(search) == 2 and parameters in [row["parameters"] for row in search]
    best = max(search, key=lambda row: row["validation_f1_macro"])["validation_f1_macro"]
    assert next(row for row in search if row["parameters"] == parameters)["validation_f1_macro"] == best


@pytest.mark.parametrize("name, parameters, scale", [
    ("gaussian_naive_bayes", {}, False),
    ("random_forest", {"n_estimators": 20}, False),
    ("logistic_regression", {"C": 1.0}, True),
    ("linear_svm", {"C": 1.0}, True),
])
def test_models_for_dense_features_with_negative_values(name, parameters, scale):
    vectorizer = TfidfVectorizer().fit(TRAIN)
    dense = lambda texts: vectorizer.transform(texts).toarray() - 0.5    # noqa: E731

    model = classifier.build(name, parameters, seed=1, class_weight="balanced", scale=scale).fit(dense(TRAIN), TRAIN_LABELS)

    assert list(model.predict(dense(["bom recomendo", "ruim lixo"]))) == ["positiva", "negativa"]


def test_parameter_grid_and_unknown_model():
    assert classifier.parameter_grid({}) == [{}]
    assert classifier.parameter_grid({"C": [1, 2], "a": [0]}) == [{"C": 1, "a": 0}, {"C": 2, "a": 0}]
    with pytest.raises(ValueError, match="modelo"):
        classifier.build("bert", {}, seed=1, class_weight=None)


def test_report_values():
    result = metrics.report(["neg", "neg", "pos", "pos"], ["neg", "pos", "pos", "pos"], ["neg", "pos"])

    assert result["accuracy"] == 0.75
    assert result["per_class"]["neg"] == {"precision": 1.0, "recall": 0.5, "f1": 0.6667, "support": 2}
    assert result["confusion_matrix"]["rows_true_columns_predicted"] == [[1, 1], [0, 2]]
    assert result["f1_macro"] == pytest.approx(np.mean([0.6667, 0.8]), abs=1e-4)


def test_by_group_reports_each_group():
    rows = metrics.by_group(["neg", "pos", "neg", "pos"], ["neg", "pos", "pos", "pos"], ["A", "A", "B", "B"],
                            ["neg", "pos"])

    assert [row["group"] for row in rows] == ["A", "B"]
    assert rows[0]["accuracy"] == 1.0 and rows[1]["recall_neg"] == 0.0
