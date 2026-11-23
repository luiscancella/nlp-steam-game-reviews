from steam_nlp.config import load_config

PLAN_ASPECTS = {"DESEMPENHO", "JOGABILIDADE", "NARRATIVA", "ARTE", "DIFICULDADE", "CONTEUDO",
                "PRECO", "BUGS", "COMUNIDADE", "MONETIZACAO", "LOCALIZACAO"}


def test_taxonomy_keeps_plan_aspects_adds_suporte_and_merges_bugs_into_desempenho():
    config = load_config("aspects")

    assert set(config["aspects"]) == (PLAN_ASPECTS - {"BUGS"}) | {"SUPORTE"}
    assert config["merged"] == {"BUGS": "DESEMPENHO"}
    assert all(target in config["aspects"] and old not in config["aspects"] for old, target in config["merged"].items())


def test_every_aspect_is_fully_described():
    for code, aspect in load_config("aspects")["aspects"].items():
        assert code.isupper() and code.isascii(), code
        for field in ("name", "covers", "boundaries"):
            assert isinstance(aspect[field], str) and aspect[field].strip(), (code, field)
        keywords = aspect["keywords"]
        assert keywords and len(keywords) == len(set(keywords)), code
        assert all(word == word.lower() and word.isascii() for word in keywords), code   # sem acento, minúsculas
