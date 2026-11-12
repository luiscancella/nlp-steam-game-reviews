import pandas as pd
import pytest

from steam_nlp.annotation import sampling

ASPECTS = {
    "LOCALIZACAO": {"keywords": ["dublage", "traducao"]},
    "BUGS": {"keywords": ["bug", "crash"]},
}


def make_pool():
    """200 reviews: 2 jogos × positivas/negativas; poucas de localização, algumas de bug e de humor."""
    rows = []
    for index in range(200):
        game = "Jogo A" if index % 2 else "Jogo B"
        text = "texto comum sobre o jogo"
        if index < 6:
            text = "a dublagem ficou estranha"
        elif index < 40:
            text = "muito bug e crash"
        rows.append({"recommendationid": str(index), "appid": 1 if game == "Jogo A" else 2, "game_name": game,
                     "review": text, "word_count": 400 if index in (190, 191) else 5,
                     "voted_up": index % 4 != 0, "votes_funny": 3 if 100 <= index < 130 else 0})
    return pd.DataFrame(rows)


def select(pool=None, **overrides):
    parameters = {"size": 50, "quota_share": 0.4, "quota_aspects": ["LOCALIZACAO", "BUGS"],
                  "quota_funny_votes": True, "max_words": 300, "seed": 42} | overrides
    return sampling.select(make_pool() if pool is None else pool, ASPECTS, **parameters)


def test_sample_has_requested_size_unique_reviews_and_no_label_columns():
    sample, _ = select()

    assert len(sample) == 50 and sample["recommendationid"].is_unique
    assert list(sample.columns) == sampling.SAMPLE_COLUMNS
    assert "voted_up" not in sample.columns and "votes_funny" not in sample.columns   # anotação cega
    assert list(sample["order"]) == list(range(1, 51))


def test_quota_is_split_between_categories_and_shortage_goes_to_random_draw():
    sample, strata = select()

    by_stratum = {row["stratum"]: row for row in strata}
    # cota de 20 reviews em 3 categorias: 7 + 7 + 6; localização só tem 6 candidatas
    assert by_stratum["cota_LOCALIZACAO"]["selected"] == 6 and by_stratum["cota_LOCALIZACAO"]["available"] == 6
    assert by_stratum["cota_BUGS"]["selected"] == 7
    assert by_stratum[sampling.FUNNY_STRATUM]["selected"] == 6
    assert by_stratum[sampling.RANDOM_STRATUM]["selected"] == 50 - 6 - 7 - 6
    assert sample["stratum"].value_counts().to_dict() == {row["stratum"]: row["selected"] for row in strata}
    localization = sample[sample["stratum"] == "cota_LOCALIZACAO"]
    assert localization["review"].str.contains("dublagem").all()


def test_long_reviews_are_excluded():
    sample, _ = select(size=198)

    assert not {"190", "191"} & set(sample["recommendationid"])


def test_random_draw_is_proportional_to_game_and_polarity():
    pool = make_pool()
    sample, _ = select(pool=pool, size=100, quota_share=0.0)

    merged = sample.merge(pool[["recommendationid", "voted_up"]], on="recommendationid")
    counts = merged.groupby(["game_name", "voted_up"]).size()
    expected = pool[pool["word_count"] <= 300].groupby(["game_name", "voted_up"]).size() / 198 * 100
    assert (counts - expected).abs().max() <= 1


def test_same_seed_gives_same_sample():
    first, _ = select()
    second, _ = select()
    other, _ = select(seed=7)

    assert first.equals(second)
    assert not first["recommendationid"].equals(other["recommendationid"])


def test_invalid_requests_are_rejected():
    with pytest.raises(ValueError, match="fora de configs/aspects.yaml"):
        select(quota_aspects=["INEXISTENTE"])
    with pytest.raises(ValueError, match="só 198 reviews"):
        select(size=199)


def test_proportional_allocation_respects_total_and_group_sizes():
    allocation = sampling.proportional_allocation(pd.Series({"a": 10, "b": 5, "c": 1}), 8)

    assert allocation.sum() == 8 and (allocation <= pd.Series({"a": 10, "b": 5, "c": 1})).all()
    assert allocation["a"] > allocation["b"] > 0


def test_keyword_matching_ignores_accents_and_case_and_matches_word_start():
    texts = pd.Series(["A DUBLAGEM é ótima", "tradução ruim", "rebug não conta", "sem nada"])

    assert sampling.keyword_matches(texts, ["dublage", "traducao", "bug"]).tolist() == [True, True, False, False]


def test_subset_draws_new_order_from_existing_sample():
    sample, _ = select()

    subset = sampling.select_subset(sample, 10, seed=1)

    assert len(subset) == 10 and set(subset["recommendationid"]) <= set(sample["recommendationid"])
    assert list(subset["order"]) == list(range(1, 11))
    with pytest.raises(ValueError, match="tem 50 reviews"):
        sampling.select_subset(sample, 51, seed=1)
