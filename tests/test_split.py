import numpy as np
import pandas as pd
import pytest

from steam_nlp.processing import split

PARAMETERS = {"number_of_folds": 7, "test_fold": 0, "validation_fold": 1, "seed": 42}


def make_reviews(number_of_games=21, reviews_per_game=40, negative_share=0.2, seed=0):
    """Jogos de mesmo tamanho; parte deles com mais negativas, como jogos mistos."""
    generator = np.random.default_rng(seed)
    rows = []
    for appid in range(1, number_of_games + 1):
        share = negative_share * (2 if appid % 3 == 0 else 0.5)
        for index in range(reviews_per_game):
            rows.append({"recommendationid": f"{appid}-{index}", "appid": appid,
                         "game_name": f"Jogo {appid}", "voted_up": generator.random() >= share})
    reviews = pd.DataFrame(rows)
    reviews["voted_up"] = reviews["voted_up"].astype("boolean")
    return reviews


def test_each_game_falls_entirely_in_one_fold():
    divided = split.run(make_reviews(), **PARAMETERS)

    assert (divided.groupby("appid")["fold"].nunique() == 1).all()
    assert set(divided["fold"]) == set(range(7))


def test_folds_are_named_and_proportions_follow_the_number_of_folds():
    divided = split.run(make_reviews(), **PARAMETERS)

    assert set(divided.loc[divided["fold"] == 0, "split"]) == {split.TEST}
    assert set(divided.loc[divided["fold"] == 1, "split"]) == {split.VALIDATION}
    assert set(divided.loc[divided["fold"] >= 2, "split"]) == {split.TRAIN}
    games_per_split = divided.groupby("split")["appid"].nunique()
    assert games_per_split.to_dict() == {split.TEST: 3, split.TRAIN: 15, split.VALIDATION: 3}


def test_class_proportion_is_balanced_across_splits():
    reviews = make_reviews(number_of_games=42)
    divided = split.run(reviews, **PARAMETERS)

    overall = 1 - reviews["voted_up"].astype(bool).mean()
    for _, part in divided.groupby("split"):
        assert abs((1 - part["voted_up"].astype(bool).mean()) - overall) < 0.05


def test_same_seed_gives_same_division_and_other_seed_changes_it():
    reviews = make_reviews()

    first = split.run(reviews, **PARAMETERS)
    again = split.run(reviews, **PARAMETERS)
    other = split.run(reviews, **{**PARAMETERS, "seed": 7})

    assert first["fold"].tolist() == again["fold"].tolist()
    assert first["fold"].tolist() != other["fold"].tolist()


def test_input_table_is_not_modified():
    reviews = make_reviews()

    split.run(reviews, **PARAMETERS)

    assert "split" not in reviews.columns and "fold" not in reviews.columns


@pytest.mark.parametrize("parameters, message", [
    ({"number_of_folds": 7, "test_fold": 0, "validation_fold": 0, "seed": 1}, "diferentes"),
    ({"number_of_folds": 7, "test_fold": 0, "validation_fold": 7, "seed": 1}, "diferentes"),
    ({"number_of_folds": 30, "test_fold": 0, "validation_fold": 1, "seed": 1}, "21 jogos para 30 partes"),
])
def test_invalid_parameters_are_rejected(parameters, message):
    with pytest.raises(ValueError, match=message):
        split.run(make_reviews(), **parameters)


def test_assign_by_game_copies_the_division_to_other_tables():
    divided = split.run(make_reviews(), **PARAMETERS)
    other = pd.DataFrame({"appid": [1, 2, 999]})

    assigned = split.assign_by_game(other, divided)

    expected = divided.drop_duplicates("appid").set_index("appid")
    assert assigned.loc[0, "split"] == expected.loc[1, "split"]
    assert assigned.loc[1, "fold"] == expected.loc[2, "fold"]
    assert pd.isna(assigned.loc[2, "split"]) and pd.isna(assigned.loc[2, "fold"])
