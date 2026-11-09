"""Testes de integração: rodam contra o MongoDB local, num banco separado.

São pulados se o MongoDB não estiver no ar
(docker compose -f docker/docker-compose.yaml --env-file .env up -d).
"""

import pytest

from steam_nlp.storage.mongodb import MongoStorage

TEST_DATABASE = "steam_nlp_test"


@pytest.fixture
def storage():
    try:
        storage = MongoStorage(database_name=TEST_DATABASE)
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"MongoDB indisponível: {error}")
    storage.client.drop_database(TEST_DATABASE)
    storage = MongoStorage(database_name=TEST_DATABASE)   # recria os índices
    yield storage
    storage.client.drop_database(TEST_DATABASE)
    storage.close()


def api_review(recommendation_id, votes_funny=0):
    """Formato de uma review como vem da API, com campos aninhados e tipos variados."""
    return {
        "recommendationid": recommendation_id,
        "author": {"steamid": "765", "playtime_at_review": 120, "num_reviews": 3},
        "language": "brazilian",
        "review": "jogo horrível, 300 horas, recomendo",
        "voted_up": True,
        "votes_funny": votes_funny,
        "weighted_vote_score": "0.523",
        "timestamp_created": 1700000000,
        "reactions": [{"reaction_type": 3, "count": 1}],
    }


def test_new_reviews_are_stored_with_payload_exactly_as_received(storage):
    received = [api_review("1"), api_review("2")]

    new = storage.upsert_reviews(730, "brazilian", received)

    assert new == 2
    document = storage.reviews.find_one({"_id": "1"})
    assert document["payload"] == api_review("1")
    assert list(document["payload"]) == list(api_review("1"))   # ordem das chaves preservada
    assert document["appid"] == 730 and document["language"] == "brazilian"
    assert document["first_collected_at"] == document["last_collected_at"]


def test_collecting_again_replaces_payload_and_keeps_first_collection_date(storage):
    storage.upsert_reviews(730, "brazilian", [api_review("1", votes_funny=0)])
    first = storage.reviews.find_one({"_id": "1"})

    new = storage.upsert_reviews(730, "brazilian", [api_review("1", votes_funny=5)])

    again = storage.reviews.find_one({"_id": "1"})
    assert new == 0
    assert again["payload"]["votes_funny"] == 5
    assert again["first_collected_at"] == first["first_collected_at"]
    assert again["last_collected_at"] >= first["last_collected_at"]
    assert storage.count_reviews(730, "brazilian") == 1


def test_reviews_without_id_are_ignored_and_repeated_ids_in_a_page_count_once(storage):
    new = storage.upsert_reviews(730, "brazilian", [api_review("1"), api_review("1"), {"review": "sem id"}])

    assert new == 1
    assert storage.count_reviews(730, "brazilian") == 1


def test_count_reviews_by_game_separates_games_and_languages(storage):
    storage.upsert_reviews(730, "brazilian", [api_review("1"), api_review("2")])
    storage.upsert_reviews(570, "brazilian", [api_review("3")])
    storage.upsert_reviews(570, "english", [api_review("4")])

    assert storage.count_reviews_by_game("brazilian") == {730: 2, 570: 1}


def test_game_payload_is_stored_and_replaced(storage):
    storage.upsert_game(730, {"name": "Counter-Strike 2", "steam_appid": 730})
    storage.upsert_game(730, {"name": "Counter-Strike 2 (novo)", "steam_appid": 730})

    assert storage.get_game_names() == {730: "Counter-Strike 2 (novo)"}
    assert storage.games.count_documents({}) == 1


def test_collection_state_is_merged_per_game_language_and_filter(storage):
    assert storage.get_collection_state(730, "brazilian", "recent") == {}

    storage.save_collection_state(730, "brazilian", "recent", deep_cursor="abc", status="target_reached")
    storage.save_collection_state(730, "brazilian", "recent", status="complete")
    storage.save_collection_state(730, "english", "recent", status="interrupted")

    state = storage.get_collection_state(730, "brazilian", "recent")
    assert state["deep_cursor"] == "abc"
    assert state["status"] == "complete"
    assert (state["appid"], state["language"], state["review_filter"]) == (730, "brazilian", "recent")
    assert storage.get_collection_state(730, "english", "recent")["status"] == "interrupted"


def test_numeric_recommendation_id_uses_text_key_and_keeps_payload_as_received(storage):
    review = {**api_review("ignorado"), "recommendationid": 239320484}

    storage.upsert_reviews(730, "brazilian", [review])
    storage.upsert_reviews(730, "brazilian", [{**review, "recommendationid": "239320484"}])

    document = storage.reviews.find_one({"_id": "239320484"})
    assert storage.count_reviews(730, "brazilian") == 1
    assert document["payload"]["recommendationid"] == "239320484"   # a última versão recebida
