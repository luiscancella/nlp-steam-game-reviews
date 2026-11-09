import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from steam_nlp.config import load_config
from steam_nlp.processing import pipeline
from steam_nlp.storage import export as snapshots

COLLECTED_AT = datetime(2026, 11, 4, tzinfo=timezone.utc)

TEXTS_GAME_1 = [
    "O jogo é muito bom, recomendo para todo mundo",       # mantida
    "o jogo é MUITO bom recomendo para todo mundo!!!",      # duplicata da anterior
    "top",                                                  # curta
    "👍👍👍",                                                # sem letra nem dígito
    "This game is absolutely amazing and I recommend it to everyone",   # idioma estrangeiro
]
TEXTS_GAME_2 = [
    "Очень хорошая игра всем советую друзья",               # escrita não latina
    "Roda liso no meu PC fraco, otimização excelente",     # mantida
    "[h1]Narrativa[/h1] incrível e trilha sonora linda demais",   # mantida
]
# Jogos 3 a 9 só com reviews válidas: a divisão em 7 partes exige pelo menos 7 jogos.
FILLER_GAMES = {appid: [f"Partida {appid}{index} foi divertida e o jogo é bem feito" for index in range(3)]
                for appid in range(3, 10)}
TEXTS_BY_GAME = {1: TEXTS_GAME_1, 2: TEXTS_GAME_2, **FILLER_GAMES}


class FakeStorage:
    def __init__(self):
        self.database = SimpleNamespace(name="banco_falso")
        self.reviews = []
        for appid, texts in TEXTS_BY_GAME.items():
            for index, text in enumerate(texts):
                recommendation_id = f"{appid}{index:02d}"
                self.reviews.append({
                    "_id": recommendation_id, "appid": appid, "language": "brazilian",
                    "first_collected_at": COLLECTED_AT, "last_collected_at": COLLECTED_AT,
                    "payload": {"recommendationid": recommendation_id, "review": text, "voted_up": index % 2 == 0,
                                "timestamp_created": 1_700_000_000 + index, "author": {"steamid": "7"}},
                })

    def iter_reviews(self):
        return iter(self.reviews)

    def iter_games(self):
        return iter([{"_id": appid, "collected_at": COLLECTED_AT, "payload": {"name": f"Jogo {appid}"}}
                     for appid in TEXTS_BY_GAME])

    def iter_collection_states(self):
        return iter([{"appid": appid, "language": "brazilian", "review_filter": "recent", "status": "complete",
                      "updated_at": COLLECTED_AT, "query_summary": {"total_reviews": 5}} for appid in TEXTS_BY_GAME])


@pytest.fixture
def directories(tmp_path):
    raw_dir, processed_dir = tmp_path / "raw", tmp_path / "processed"
    snapshots.export_raw_snapshot(FakeStorage(), raw_dir=raw_dir, now=COLLECTED_AT)
    return raw_dir, processed_dir


@pytest.fixture
def config():
    return load_config("preprocessing")


def test_pipeline_writes_processed_snapshot_named_after_raw_and_version(directories, config):
    raw_dir, processed_dir = directories

    output_dir = pipeline.run(config, raw_dir=raw_dir, processed_dir=processed_dir)

    assert output_dir == processed_dir / f"20261104-000000_{config['version']}"
    assert sorted(path.name for path in output_dir.iterdir()) == [
        "discarded.parquet", "games.parquet", "manifest.json", "report.json", "reviews.parquet"]
    snapshots.verify_snapshot(output_dir)


def test_every_input_review_is_either_kept_or_discarded_with_reason(directories, config):
    output_dir = pipeline.run(config, raw_dir=directories[0], processed_dir=directories[1])

    kept = snapshots.read_table(output_dir, "reviews")
    discarded = snapshots.read_table(output_dir, "discarded")

    assert sorted(kept.loc[kept["appid"] <= 2, "recommendationid"]) == ["100", "201", "202"]
    assert len(kept) == 3 + 7 * 3
    assert dict(zip(discarded["recommendationid"], discarded["discard_reason"])) == {
        "101": "duplicata", "102": "curta", "103": "sem_letra_nem_digito",
        "104": "idioma_estrangeiro", "200": "escrita_nao_latina"}
    assert kept.loc[kept["recommendationid"] == "202", "review"].item() == \
        "Narrativa incrível e trilha sonora linda demais"
    assert kept.loc[kept["recommendationid"] == "202", "review_raw"].item() == TEXTS_GAME_2[2]


def test_report_counts_add_up_and_manifest_points_to_raw_snapshot(directories, config):
    output_dir = pipeline.run(config, raw_dir=directories[0], processed_dir=directories[1])

    report = json.loads((output_dir / "report.json").read_text())
    manifest = snapshots.read_manifest(output_dir)

    assert report["input_reviews"] == 29
    assert [rule["reason"] for rule in report["rules"]] == pipeline.RULES_IN_ORDER
    assert sum(rule["removed"] for rule in report["rules"]) + report["kept"]["reviews"] == 29
    retention = {row["appid"]: row["after"] for row in report["retention_by_game"]}
    assert retention[1] == 1 and retention[2] == 2
    assert [part["split"] for part in report["split"]] == ["train", "validation", "test"]
    assert sum(part["games"] for part in report["split"]) == 9
    assert manifest["input"]["snapshot"] == "20261104-000000"
    assert "reviews.parquet" in manifest["input"]["files"]
    assert manifest["preprocessing_config"] == config
    assert manifest["counts"] == {"input_reviews": 29, "kept": 24, "discarded": 5}


def test_division_is_by_game_and_shared_by_reviews_discarded_and_games(directories, config):
    output_dir = pipeline.run(config, raw_dir=directories[0], processed_dir=directories[1])

    kept = snapshots.read_table(output_dir, "reviews")
    discarded = snapshots.read_table(output_dir, "discarded")
    games = snapshots.read_table(output_dir, "games")

    split_of_game = kept.groupby("appid")["split"].agg(set)
    assert (split_of_game.map(len) == 1).all()
    game_to_split = {appid: next(iter(splits)) for appid, splits in split_of_game.items()}
    assert dict(zip(games["appid"], games["split"])) == game_to_split
    assert all(game_to_split[appid] == split_name
               for appid, split_name in zip(discarded["appid"], discarded["split"]))
    assert set(kept["split"]) == {"train", "validation", "test"}


def test_processed_snapshot_is_never_overwritten(directories, config):
    pipeline.run(config, raw_dir=directories[0], processed_dir=directories[1])

    with pytest.raises(FileExistsError, match="version"):
        pipeline.run(config, raw_dir=directories[0], processed_dir=directories[1])


def test_modified_raw_snapshot_is_rejected(directories, config):
    raw_dir, processed_dir = directories
    with (raw_dir / "20261104-000000" / "reviews.parquet").open("ab") as file:
        file.write(b"alterado")

    with pytest.raises(ValueError, match="reviews.parquet"):
        pipeline.run(config, raw_dir=raw_dir, processed_dir=processed_dir)
    assert not processed_dir.exists() or list(processed_dir.iterdir()) == []
