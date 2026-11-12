"""Classificadores supervisionados sobre features esparsas (TF-IDF).

O que faz:
    Cria, treina e aplica Regressão Logística, SVM linear e Naive Bayes
    (ComplementNB, indicado para classes desbalanceadas), e escolhe o
    hiperparâmetro de cada um pelo melhor F1 macro na validação. O modelo
    escolhido fica treinado só no treino; validação e teste não entram no ajuste.
    Não conhece a origem das features nem dos rótulos: os mesmos modelos servem
    para sentimento e para aspectos.

O que espera:
    Matrizes de treino e validação, rótulos, o nome do modelo, a grade de
    hiperparâmetros (ex.: {"C": [0.1, 1, 10]}), a seed e o class_weight.

O que produz:
    (modelo treinado, hiperparâmetros escolhidos, F1 macro de cada ponto da grade).
"""

from itertools import product

from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.naive_bayes import ComplementNB
from sklearn.svm import LinearSVC

MODEL_NAMES = ("logistic_regression", "linear_svm", "naive_bayes")


def build(name: str, parameters: dict, seed: int, class_weight: str | None):
    if name == "logistic_regression":
        return LogisticRegression(max_iter=2000, class_weight=class_weight, random_state=seed, **parameters)
    if name == "linear_svm":
        return LinearSVC(class_weight=class_weight, random_state=seed, **parameters)
    if name == "naive_bayes":
        return ComplementNB(**parameters)
    raise ValueError(f"modelo deve ser um de {MODEL_NAMES}")


def parameter_grid(grid: dict) -> list[dict]:
    names = sorted(grid)
    return [dict(zip(names, values)) for values in product(*(grid[name] for name in names))]


def select_and_train(name: str, grid: dict, train_features, train_labels, validation_features, validation_labels,
                     seed: int, class_weight: str | None):
    search = []
    best = None
    for parameters in parameter_grid(grid):
        model = build(name, parameters, seed, class_weight).fit(train_features, train_labels)
        score = f1_score(validation_labels, model.predict(validation_features), average="macro")
        search.append({"parameters": parameters, "validation_f1_macro": round(float(score), 4)})
        if best is None or score > best[0]:
            best = (score, parameters, model)
    return best[2], best[1], search
