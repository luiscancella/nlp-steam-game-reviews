"""Divisão das reviews em treino, validação e teste, por jogo.

O que faz:
    Distribui as reviews em `number_of_folds` partes com StratifiedGroupKFold:
      - grupo = jogo (`appid`): todas as reviews de um jogo ficam na mesma parte,
        para o modelo não memorizar vocabulário específico do jogo (vazamento
        observado na EDA antiga, O002 antiga);
      - estratificação por `voted_up`: a proporção de positivas e negativas fica
        parecida entre as partes.
    A parte `test_fold` vira "test", a `validation_fold` vira "validation" e as
    demais viram "train". O número da parte fica em `fold`, para permitir
    validação cruzada entre as partes que não são de teste.
    O resultado depende só das reviews (na ordem recebida) e da seed.

O que espera:
    Tabela de reviews com `appid` e `voted_up`, e os parâmetros de `split` do
    configs/preprocessing.yaml.

O que produz:
    A tabela com as colunas `fold` (0 a number_of_folds - 1) e `split`.
    `assign_by_game` leva a mesma divisão para outras tabelas com `appid`
    (descartadas, jogos).
"""

import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedGroupKFold

TRAIN, VALIDATION, TEST = "train", "validation", "test"


def run(reviews: pd.DataFrame, number_of_folds: int, test_fold: int, validation_fold: int,
        seed: int) -> pd.DataFrame:
    if test_fold == validation_fold or not {test_fold, validation_fold} <= set(range(number_of_folds)):
        raise ValueError("test_fold e validation_fold devem ser partes diferentes entre 0 e number_of_folds - 1")
    number_of_games = reviews["appid"].nunique()
    if number_of_games < number_of_folds:
        raise ValueError(f"há {number_of_games} jogos para {number_of_folds} partes; "
                         "cada parte precisa de pelo menos um jogo")
    if reviews["voted_up"].isna().any():
        raise ValueError("há reviews sem voted_up; a estratificação precisa do rótulo")

    splitter = StratifiedGroupKFold(n_splits=number_of_folds, shuffle=True, random_state=seed)
    labels = reviews["voted_up"].astype(int).to_numpy()
    folds = np.empty(len(reviews), dtype=np.int64)
    for fold, (_, fold_positions) in enumerate(splitter.split(reviews, labels, groups=reviews["appid"])):
        folds[fold_positions] = fold

    split_names = {fold: TRAIN for fold in range(number_of_folds)}
    split_names[test_fold] = TEST
    split_names[validation_fold] = VALIDATION

    divided = reviews.copy()
    divided["fold"] = folds
    divided["split"] = divided["fold"].map(split_names)
    return divided


def assign_by_game(table: pd.DataFrame, divided_reviews: pd.DataFrame) -> pd.DataFrame:
    """Copia `fold` e `split` de cada jogo para outra tabela; jogos sem review mantida ficam vazios."""
    by_game = divided_reviews.drop_duplicates("appid").set_index("appid")[["fold", "split"]]
    assigned = table.drop(columns=["fold", "split"], errors="ignore").copy()
    assigned["fold"] = assigned["appid"].map(by_game["fold"]).astype("Int64")
    assigned["split"] = assigned["appid"].map(by_game["split"])
    return assigned
