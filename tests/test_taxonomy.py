import pandas as pd

from steam_nlp.annotation import taxonomy
from steam_nlp.annotation.label_studio import MISSING_POLARITY
from steam_nlp.config import load_config

CONFIG = {"aspects": {"DESEMPENHO": {}, "PRECO": {}}, "merged": {"BUGS": "DESEMPENHO"}}


def test_merged_polarity_follows_the_annotation_guide():
    assert taxonomy.merge_polarity([None, None]) is None
    assert taxonomy.merge_polarity(["NEG", None]) == "NEG"
    assert taxonomy.merge_polarity(["NEU", "NEG"]) == "NEG"            # julgamento prevalece sobre menção factual
    assert taxonomy.merge_polarity(["POS", "NEG"]) == "NEU"            # elogio e crítica juntos (regra 4)
    assert taxonomy.merge_polarity(["NEU", None]) == "NEU"
    assert taxonomy.merge_polarity([MISSING_POLARITY, "POS"]) == "POS"
    assert taxonomy.merge_polarity([MISSING_POLARITY, None]) == MISSING_POLARITY


def test_merge_aspects_drops_absorbed_column_and_keeps_new_tables_unchanged():
    old = pd.DataFrame({"recommendationid": ["1", "2", "3"], "aspect_DESEMPENHO": [None, "POS", "NEU"],
                        "aspect_BUGS": ["NEG", "NEG", None], "aspect_PRECO": [None, "POS", None]})

    merged = taxonomy.merge_aspects(old, CONFIG)

    assert list(merged.columns) == ["recommendationid", "aspect_DESEMPENHO", "aspect_PRECO"]
    assert merged["aspect_DESEMPENHO"].tolist() == ["NEG", "NEU", "NEU"]
    new = merged.copy()
    assert taxonomy.merge_aspects(new, CONFIG).equals(new)


def test_annotation_aspects_include_absorbed_codes():
    config = load_config("aspects")

    assert set(taxonomy.annotation_aspects(config)) == set(config["aspects"]) | set(config["merged"])
