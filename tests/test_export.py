import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from steam_nlp.storage import export

COLLECTED_AT = datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc)
EXPORT_TIME = datetime(2026, 11, 4, 15, 30, 0, tzinfo=timezone.utc)


def api_review(recommendation_id):
    return {
        "recommendationid": recommendation_id,
        "author": {"steamid": "765", "playtime_at_review": 120},
        "review": "Ótimo 👍 [b]muitoooo[/b] bom",
        "voted_up": True,
        "weighted_vote_score": "0.523",
        "hardware": {"os": "Windows", "system_ram": 16384},
    }


class FakeStorage:
    def __init__(self, reviews, games=(), states=(), fail_on_games=False):
        self.database = SimpleNamespace(name="banco_falso")
        self._reviews = list(reviews)
        self._games = list(games)
        self._states = list(states)
        self.fail_on_games = fail_on_games

    def iter_reviews(self):
        return iter(self._reviews)

    def iter_games(self):
        if self.fail_on_games:
            raise RuntimeError("falha simulada")
        return iter(self._games)

    def iter_collection_states(self):
        return iter(self._states)


def mongo_review(recommendation_id, appid=730, language="brazilian"):
    return {"_id": recommendation_id, "appid": appid, "language": language,
            "first_collected_at": COLLECTED_AT, "last_collected_at": COLLECTED_AT,
            "payload": api_review(recommendation_id)}


@pytest.fixture
def storage():
    return FakeStorage(
        reviews=[mongo_review("1"), mongo_review("2"), mongo_review("3", appid=570)],
        games=[{"_id": 730, "collected_at": COLLECTED_AT, "payload": {"name": "Counter-Strike 2"}}],
        states=[{"appid": 730, "language": "brazilian", "review_filter": "recent", "status": "complete",
                 "updated_at": COLLECTED_AT, "query_summary": {"total_reviews": 2, "review_score_desc": "Mixed"}},
                {"appid": 570, "language": "brazilian", "review_filter": "recent", "status": "interrupted",
                 "updated_at": COLLECTED_AT}],
    )


def test_export_creates_named_snapshot_with_all_tables(tmp_path, storage):
    snapshot_dir = export.export_raw_snapshot(storage, raw_dir=tmp_path, now=EXPORT_TIME)

    assert snapshot_dir == tmp_path / "20261104-153000"
    assert sorted(path.name for path in snapshot_dir.iterdir()) == [
        "collection_state.parquet", "games.parquet", "manifest.json", "reviews.parquet"]


def test_exported_payload_is_identical_to_the_stored_document(tmp_path, storage):
    snapshot_dir = export.export_raw_snapshot(storage, raw_dir=tmp_path, now=EXPORT_TIME)

    reviews = export.read_table(snapshot_dir, "reviews")

    assert list(reviews["recommendationid"]) == ["1", "2", "3"]
    first = reviews.iloc[0]
    assert json.loads(first["payload_json"]) == api_review("1")
    assert list(json.loads(first["payload_json"])) == list(api_review("1"))   # ordem das chaves
    assert first["appid"] == 730 and first["language"] == "brazilian"
    assert first["first_collected_at"] == COLLECTED_AT


def test_games_and_collection_state_are_exported(tmp_path, storage):
    snapshot_dir = export.export_raw_snapshot(storage, raw_dir=tmp_path, now=EXPORT_TIME)

    games = export.read_table(snapshot_dir, "games")
    states = export.read_table(snapshot_dir, "collection_state")

    assert json.loads(games.iloc[0]["payload_json"]) == {"name": "Counter-Strike 2"}
    assert json.loads(states.iloc[0]["query_summary_json"])["total_reviews"] == 2
    assert pd.isna(states.iloc[1]["query_summary_json"])


def test_manifest_records_counts_hashes_and_config(tmp_path, storage):
    snapshot_dir = export.export_raw_snapshot(storage, raw_dir=tmp_path, scraping_config={"max_reviews_per_game": 3000},
                                              now=EXPORT_TIME)

    manifest = export.read_manifest(snapshot_dir)

    assert manifest["layer"] == "raw" and manifest["snapshot"] == "20261104-153000"
    assert manifest["source"] == {"mongodb_database": "banco_falso"}
    assert manifest["reviews_by_game_and_language"] == {"570:brazilian": 1, "730:brazilian": 2}
    assert manifest["files"]["reviews.parquet"]["rows"] == 3
    assert len(manifest["files"]["reviews.parquet"]["sha256"]) == 64
    assert manifest["scraping_config"] == {"max_reviews_per_game": 3000}
    assert set(manifest["code"]) == {"git_commit", "uncommitted_changes"}


def test_existing_snapshot_is_never_overwritten(tmp_path, storage):
    export.export_raw_snapshot(storage, raw_dir=tmp_path, now=EXPORT_TIME)

    with pytest.raises(FileExistsError):
        export.export_raw_snapshot(storage, raw_dir=tmp_path, now=EXPORT_TIME)


def test_failed_export_leaves_no_snapshot_behind(tmp_path):
    with pytest.raises(RuntimeError):
        export.export_raw_snapshot(FakeStorage([mongo_review("1")], fail_on_games=True), raw_dir=tmp_path)
    with pytest.raises(ValueError, match="não tem reviews"):
        export.export_raw_snapshot(FakeStorage([]), raw_dir=tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_resolve_snapshot_picks_latest_complete_one(tmp_path, storage):
    export.export_raw_snapshot(storage, raw_dir=tmp_path, now=EXPORT_TIME)
    export.export_raw_snapshot(storage, raw_dir=tmp_path, now=datetime(2026, 11, 5, tzinfo=timezone.utc))
    (tmp_path / ".20261106-000000.incompleto").mkdir()
    (tmp_path / "20261107-000000").mkdir()   # sem manifest: incompleto

    assert export.list_snapshots(tmp_path) == ["20261104-153000", "20261105-000000"]
    assert export.resolve_snapshot_dir(tmp_path) == tmp_path / "20261105-000000"
    assert export.resolve_snapshot_dir(tmp_path, "20261104-153000") == tmp_path / "20261104-153000"
    with pytest.raises(FileNotFoundError, match="20991231"):
        export.resolve_snapshot_dir(tmp_path, "20991231-000000")


def test_resolve_snapshot_fails_when_layer_is_empty(tmp_path):
    with pytest.raises(FileNotFoundError, match="nenhum snapshot"):
        export.resolve_snapshot_dir(tmp_path / "raw")


def test_verify_snapshot_detects_modified_file(tmp_path, storage):
    snapshot_dir = export.export_raw_snapshot(storage, raw_dir=tmp_path, now=EXPORT_TIME)
    export.verify_snapshot(snapshot_dir)

    with (snapshot_dir / "games.parquet").open("ab") as file:
        file.write(b"alterado")

    with pytest.raises(ValueError, match="games.parquet"):
        export.verify_snapshot(snapshot_dir)


def test_export_round_trip_with_real_mongodb(tmp_path):
    from steam_nlp.storage.mongodb import MongoStorage

    try:
        mongo = MongoStorage(database_name="steam_nlp_test_export")
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"MongoDB indisponível: {error}")
    try:
        mongo.upsert_reviews(730, "brazilian", [api_review("20"), api_review("10")])
        mongo.upsert_game(730, {"name": "Counter-Strike 2", "steam_appid": 730})
        mongo.save_collection_state(730, "brazilian", "recent", status="complete",
                                    query_summary={"total_reviews": 2})

        snapshot_dir = export.export_raw_snapshot(mongo, raw_dir=tmp_path)
        reviews = export.read_table(snapshot_dir, "reviews")

        assert list(reviews["recommendationid"]) == ["10", "20"]   # ordem fixa
        assert [json.loads(p) for p in reviews["payload_json"]] == [api_review("10"), api_review("20")]
        assert export.read_manifest(snapshot_dir)["source"] == {"mongodb_database": "steam_nlp_test_export"}
    finally:
        mongo.client.drop_database("steam_nlp_test_export")
        mongo.close()
