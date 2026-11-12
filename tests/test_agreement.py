import pandas as pd

from steam_nlp.evaluation import agreement


def annotations(rows):
    return pd.DataFrame(rows, columns=["recommendationid", "irony", "aspect_BUGS", "aspect_PRECO"])


def test_kappa_values():
    assert agreement.kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert agreement.kappa(["POS", "POS"], ["POS", "POS"]) is None          # indefinido: uma categoria só
    assert agreement.kappa([], []) is None
    assert agreement.kappa([True, True, False, False], [False, False, True, True]) == -1.0


def test_compare_mentions_polarities_and_irony_on_common_reviews():
    first = annotations([
        ("1", True, "NEG", None),
        ("2", False, "NEG", "POS"),
        ("3", False, None, "POS"),
        ("4", False, None, None),
        ("5", True, "NEG", None),     # só na primeira: fora da comparação
    ])
    second = annotations([
        ("1", True, "NEG", None),
        ("2", False, "POS", "POS"),
        ("3", False, None, None),
        ("4", False, None, None),
    ])

    table, summary = agreement.compare(first, second, ["BUGS", "PRECO"])
    rows = table.set_index("aspect")

    assert summary["reviews_in_common"] == 4
    assert summary["irony_agreement"] == 1.0 and summary["irony_kappa"] == 1.0
    assert rows.loc["BUGS", "mention_kappa"] == 1.0
    assert rows.loc["BUGS", "both_mentioned"] == 2 and rows.loc["BUGS", "polarity_agreement"] == 0.5
    assert rows.loc["PRECO", "mention_agreement"] == 0.75
    assert rows.loc["PRECO", "polarity_agreement"] == 1.0
    assert pd.isna(rows.loc["PRECO", "polarity_kappa"])                   # só POS: Kappa indefinido
