"""Classificadores supervisionados sobre features esparsas (TF-IDF) ou densas (embeddings).

O que faz:
    Cria, treina e aplica Regressão Logística, SVM linear, Naive Bayes e Random
    Forest, e escolhe o hiperparâmetro de cada um pelo melhor F1 macro na validação.
    O modelo escolhido fica treinado só no treino; validação e teste não entram no
    ajuste. Dois Naive Bayes: `naive_bayes` é o ComplementNB, indicado para classes
    desbalanceadas, e só aceita features não negativas (contagens, TF-IDF);
    `gaussian_naive_bayes` é o GaussianNB, para features densas com valores negativos
    (embeddings). Com `scale=True`, as features são padronizadas (média 0, desvio 1)
    antes do modelo, o que os modelos lineares precisam em features densas.
    Não conhece a origem das features nem dos rótulos: os mesmos modelos servem
    para sentimento e para aspectos.

O que espera:
    Matrizes de treino e validação, rótulos, o nome do modelo, a grade de
    hiperparâmetros (ex.: {"C": [0.1, 1, 10]}), a seed e o class_weight.

O que produz:
    (modelo treinado, hiperparâmetros escolhidos, F1 macro de cada ponto da grade).
"""

from itertools import product

from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.naive_bayes import ComplementNB, GaussianNB
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC

MODEL_NAMES = ("logistic_regression", "linear_svm", "naive_bayes", "gaussian_naive_bayes", "random_forest")


def build(name: str, parameters: dict, seed: int, class_weight: str | None, scale: bool = False):
    if name == "logistic_regression":
        model = LogisticRegression(max_iter=2000, class_weight=class_weight, random_state=seed, **parameters)
    elif name == "linear_svm":
        model = LinearSVC(class_weight=class_weight, random_state=seed, **parameters)
    elif name == "naive_bayes":
        model = ComplementNB(**parameters)
    elif name == "gaussian_naive_bayes":
        model = GaussianNB(**parameters)
    elif name == "random_forest":
        model = RandomForestClassifier(class_weight=class_weight, random_state=seed, n_jobs=-1, **parameters)
    else:
        raise ValueError(f"modelo deve ser um de {MODEL_NAMES}")
    return make_pipeline(StandardScaler(), model) if scale else model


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
