"""Testes das etapas de processamento, cada uma isolada."""

import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from steam_nlp.processing import cleaner, deduplication, filters, flatten, language


def make_reviews(texts, **columns):
    """Tabela mínima no formato que sai do cleaner."""
    reviews = pd.DataFrame({
        "recommendationid": [str(index) for index in range(len(texts))],
        "review_raw": texts,
        "voted_up": [True] * len(texts),
        "timestamp_created": pd.to_datetime([1_700_000_000 + index for index in range(len(texts))], unit="s", utc=True),
        **columns,
    })
    return cleaner.run(reviews)


# ------------------------------------------------------------------ flatten

def raw_tables():
    payload = {
        "recommendationid": "10",
        "author": {"steamid": "76561198000000000", "personaname": "Fulano", "avatar": "abc",
                   "num_reviews": 3, "playtime_at_review": 125, "last_played": 1700000500,
                   "deck_playtime_at_review": 7},
        "language": "brazilian",
        "review": "Texto [b]original[/b]",
        "timestamp_created": 1700000000,
        "timestamp_updated": 1700000100,
        "voted_up": False,
        "votes_up": 4,
        "votes_funny": 2,
        "weighted_vote_score": "0.523",
        "comment_count": 0,
        "steam_purchase": True,
        "refunded": False,
        "app_release_date": "1600000000",
        "reactions": [{"reaction_type": 1, "count": 2}, {"reaction_type": 3, "count": 5}],
        "hardware": {"os": "Windows"},
        "developer_response": "obrigado",
    }
    collected = datetime(2026, 11, 4, tzinfo=timezone.utc)
    raw_reviews = pd.DataFrame({
        "recommendationid": ["10", "11"], "appid": [730, 730], "language": ["brazilian", "english"],
        "first_collected_at": [collected] * 2, "last_collected_at": [collected] * 2,
        "payload_json": [json.dumps(payload), json.dumps({**payload, "recommendationid": "11"})],
    })
    store = {"name": "Counter-Strike 2", "type": "game", "is_free": True,
             "genres": [{"id": "1", "description": "Ação"}],
             "supported_languages": "Inglês<strong>*</strong>, Português (Brasil)",
             "release_date": {"coming_soon": False, "date": "21 ago. 2012"}}
    raw_games = pd.DataFrame({"appid": [730], "collected_at": [collected], "payload_json": [json.dumps(store)]})
    raw_states = pd.DataFrame({
        "appid": [730, 730], "language": ["brazilian", "brazilian"], "review_filter": ["updated", "recent"],
        "status": ["interrupted", "complete"], "updated_at": [collected.replace(day=1), collected],
        "query_summary_json": [None, json.dumps({"total_reviews": 1, "review_score": 5, "review_score_desc": "Mixed"})],
    })
    return raw_reviews, raw_games, raw_states


def test_flatten_builds_typed_review_columns_without_personal_data():
    reviews, _ = flatten.run(*raw_tables(), languages=["brazilian"])

    assert list(reviews.columns) == flatten.REVIEW_COLUMNS
    row = reviews.iloc[0]
    assert len(reviews) == 1   # só o idioma pedido
    assert row["game_name"] == "Counter-Strike 2"
    assert row["review_raw"] == "Texto [b]original[/b]"   # texto não é tocado aqui
    assert row["author_steamid"] == "76561198000000000"
    assert row["author_playtime_at_review"] == 125
    assert row["weighted_vote_score"] == pytest.approx(0.523)
    assert row["timestamp_created"] == pd.Timestamp(1700000000, unit="s", tz="UTC")
    assert pd.isna(row["received_for_free"])   # ausente no payload
    assert not any("persona" in column or "avatar" in column or "hardware" in column for column in reviews.columns)
    # campos que o GetAppReviews não envia não viram colunas sempre vazias
    assert not {"author_num_games_owned", "app_release_date", "reactions_total"} & set(reviews.columns)


def test_flatten_accepts_weighted_vote_score_as_number_or_text():
    raw_reviews, raw_games, raw_states = raw_tables()
    payloads = [json.loads(payload) for payload in raw_reviews["payload_json"]]
    payloads[0]["weighted_vote_score"] = 0.75          # GetAppReviews: número
    payloads[0]["language"] = "brazilian"
    raw_reviews["payload_json"] = [json.dumps(payload) for payload in payloads]

    reviews, _ = flatten.run(raw_reviews, raw_games, raw_states, languages=["brazilian"])

    assert reviews.iloc[0]["weighted_vote_score"] == pytest.approx(0.75)


def test_flatten_games_uses_latest_collection_state_and_detects_ptbr():
    _, games = flatten.run(*raw_tables(), languages=["brazilian"])

    game = games.iloc[0]
    assert len(games) == 1
    assert game["name"] == "Counter-Strike 2" and game["genres"] == ["Ação"]
    assert bool(game["has_ptbr"]) is True
    assert game["steam_review_score_desc"] == "Mixed"
    assert game["collection_status"] == "complete"


# ------------------------------------------------------------------ cleaner

@pytest.mark.parametrize("raw, expected", [
    ("[h1]Ótimo jogo[/h1] [b]recomendo[/b]", "Ótimo jogo recomendo"),
    ("veja https://steamcommunity.com/x?id=1 aqui", "veja aqui"),
    ("Bom dms ⣿⣿⣿⠀⠀ ░▓█ so entendi q morre", "Bom dms so entendi q morre"),
    ("𝐎 𝐦𝐞𝐥𝐡𝐨𝐫 𝐣𝐨𝐠𝐨", "O melhor jogo"),
    ("linha 1\r\n\r\n\r\n   linha 2   ", "linha 1\nlinha 2"),
    ("pala​vra", "palavra"),
    ("muitoooo BOM 😂 PQP!!!", "muitoooo BOM 😂 PQP!!!"),
    ("é muito goat ❤️‍🩹", "é muito goat ❤️‍🩹"),
    ("----<Gameplay>----", "----<Gameplay>----"),
])
def test_clean_text(raw, expected):
    assert cleaner.clean_text(raw) == expected


def test_cleaner_keeps_original_and_counts_words():
    reviews = make_reviews(["[b]um dois[/b] três", "intacto"])

    assert list(reviews["review"]) == ["um dois três", "intacto"]
    assert list(reviews["review_raw"]) == ["[b]um dois[/b] três", "intacto"]
    assert list(reviews["word_count"]) == [3, 1]
    assert cleaner.describe_changes(reviews) == {
        "text_changed": 1, "had_bbcode": 1, "had_url": 0, "had_art_characters": 0, "had_invisible_characters": 0}


# ------------------------------------------------------------------ filters

def test_filters_remove_empty_and_short_reviews_in_order():
    reviews = make_reviews(["!!! 👍👍", "", "ééé ççç", "um dois três quatro", "um dois três quatro cinco",
                            "😂 😂 😂 😂 😂"])

    kept, discarded = filters.run(reviews, min_words=5)

    assert list(kept["review"]) == ["um dois três quatro cinco"]
    reasons = dict(zip(discarded["review_raw"], discarded["discard_reason"]))
    assert reasons["!!! 👍👍"] == reasons[""] == reasons["😂 😂 😂 😂 😂"] == filters.REASON_NO_LETTER_OR_DIGIT
    assert reasons["ééé ççç"] == reasons["um dois três quatro"] == filters.REASON_TOO_SHORT   # acento conta como letra
    assert len(kept) + len(discarded) == len(reviews)


# ------------------------------------------------------------------ language

LANGUAGE_PARAMETERS = {
    "expected_language": "portuguese",
    "candidate_languages": ["portuguese", "english", "spanish"],
    "min_confidence_to_discard": 0.9,
    "min_words_for_detection": 5,
    "max_non_latin_letter_fraction": 0.5,
}


def test_language_discards_confident_foreign_text_and_keeps_portuguese_slang():
    reviews = make_reviews([
        "This game is absolutely amazing and I recommend it to everyone",
        "Este juego es muy divertido y lo recomiendo mucho a todos mis amigos",
        "Esse é o GOAT dos roguelikes",            # lingua: inglês com 0,79
        "jogo muito bom recomendo demais pra todo mundo",
        "Очень хорошая игра всем советую",
    ])

    kept, discarded = language.run(reviews, **LANGUAGE_PARAMETERS)

    assert list(kept["review"]) == ["Esse é o GOAT dos roguelikes", "jogo muito bom recomendo demais pra todo mundo"]
    reasons = list(discarded["discard_reason"])
    assert reasons.count(language.REASON_FOREIGN_LANGUAGE) == 2
    assert reasons.count(language.REASON_NON_LATIN_SCRIPT) == 1
    assert set(kept["detected_language"]) <= {"portuguese", "english"}
    assert kept["language_confidence"].notna().all()


def test_short_texts_are_marked_undetermined_and_kept():
    reviews = make_reviews(["This game is amazing really", "jogo muito bom recomendo demais pra todo mundo"])

    kept, discarded = language.run(reviews, **{**LANGUAGE_PARAMETERS, "min_words_for_detection": 6})

    assert len(discarded) == 0
    assert list(kept["detected_language"])[0] == language.UNDETERMINED
    assert pd.isna(kept["language_confidence"].iloc[0])


def test_non_latin_letter_fraction():
    assert language.non_latin_letter_fraction("ação é ótima") == 0
    assert language.non_latin_letter_fraction("Очень хорошо") == 1
    assert language.non_latin_letter_fraction("123 !!!") == 0


# ------------------------------------------------------------ deduplication

def test_duplicates_ignore_case_and_punctuation_and_keep_oldest():
    reviews = make_reviews(["Muito bom, recomendo!!!", "outro texto qualquer", "muito bom recomendo", "MUITO BOM... RECOMENDO"])
    reviews["timestamp_created"] = pd.to_datetime([300, 100, 200, 400], unit="s", utc=True)

    kept, discarded = deduplication.run(reviews)

    assert list(kept["recommendationid"]) == ["1", "2"]   # "2" é o mais antigo dos três iguais
    assert list(discarded["recommendationid"]) == ["0", "3"]
    assert set(discarded["duplicate_of"]) == {"2"}
    assert set(discarded["discard_reason"]) == {deduplication.REASON_DUPLICATE}


def test_accented_words_are_not_treated_as_punctuation():
    reviews = make_reviews(["não é bom", "nao e bom"])

    kept, discarded = deduplication.run(reviews)

    assert len(kept) == 2 and len(discarded) == 0
