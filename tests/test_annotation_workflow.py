import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from steam_nlp.annotation import workflow
from steam_nlp.storage import export as snapshots

ASPECTS_CONFIG = {"version": 2, "aspects": {
    "BUGS": {"name": "Defeitos", "covers": "crash", "boundaries": "-", "keywords": ["bug", "crash"]},
    "PRECO": {"name": "Custo-benefício", "covers": "preço", "boundaries": "-", "keywords": ["preco", "caro"]},
}}
CONFIG = {
    "seed": 42, "max_words": 300, "quota_share": 0.4, "quota_aspects": ["BUGS"], "quota_funny_votes": True,
    "stages": {"piloto": {"split": "validation", "size": 10}, "ouro": {"split": "test", "size": 20},
               "reanotacao": {"source_stage": "ouro", "size": 5},
               "outra": {"split": "test", "size": 15, "exclude_stages": ["ouro"]}},
}


@pytest.fixture
def directories(tmp_path):
    rows = []
    for index in range(80):
        split = "test" if index < 40 else "validation"
        rows.append({"recommendationid": str(index), "appid": index % 2, "game_name": f"Jogo {index % 2}",
                     "review": "muito bug no jogo" if index % 5 == 0 else "jogo caro demais",
                     "word_count": 4, "voted_up": index % 3 != 0, "votes_funny": 1 if index % 7 == 0 else 0,
                     "split": split})
    processed_dir = tmp_path / "processed"
    with snapshots.create_snapshot_dir(processed_dir, "20261109-000000_v1") as output_dir:
        snapshots.write_table(pd.DataFrame(rows), output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    aspects_file = tmp_path / "aspects.yaml"
    aspects_file.write_text("versão de teste\n", encoding="utf-8")
    return {"processed_dir": processed_dir, "annotations_dir": tmp_path / "annotations",
            "results_dir": tmp_path / "results", "aspects_file": aspects_file, "tmp": tmp_path}


def create(stage, directories):
    return workflow.create_sample(CONFIG, ASPECTS_CONFIG, stage, processed_dir=directories["processed_dir"],
                                  annotations_dir=directories["annotations_dir"],
                                  aspects_file=directories["aspects_file"])


def write_export(directories, sample_dir, recommendation_ids, polarity="NEG", name="export.json"):
    """Exportação no formato do Label Studio para as reviews indicadas."""
    tasks = json.loads((sample_dir / "tasks.json").read_text(encoding="utf-8"))
    export = [{"data": item["data"], "annotations": [{
        "completed_by": 1, "was_cancelled": False, "updated_at": "2026-11-10T10:00:00Z",
        "result": [
            {"from_name": "aspectos", "type": "choices", "value": {"choices": ["BUGS"]}},
            {"from_name": "polaridade_BUGS", "type": "choices", "value": {"choices": [polarity]}},
            {"from_name": "ironia", "type": "choices", "value": {"choices": ["nao"]}},
        ]}]} for item in tasks if item["data"]["recommendationid"] in recommendation_ids]
    path = directories["tmp"] / name
    path.write_text(json.dumps(export), encoding="utf-8")
    return path


def import_file(directories, stage, path, now):
    return workflow.import_annotations(ASPECTS_CONFIG, stage, path, processed_dir=directories["processed_dir"],
                                       annotations_dir=directories["annotations_dir"],
                                       aspects_file=directories["aspects_file"], now=now)


def test_samples_are_written_with_label_studio_files_and_never_overwritten(directories):
    pilot_dir = create("piloto", directories)
    gold_dir = create("ouro", directories)

    assert pilot_dir == directories["annotations_dir"] / "20261109-000000_v1" / "piloto"
    assert sorted(path.name for path in gold_dir.iterdir()) == ["label_config.xml", "manifest.json",
                                                                "sample.parquet", "tasks.json"]
    pilot = snapshots.read_table(pilot_dir, "sample")
    gold = snapshots.read_table(gold_dir, "sample")
    assert len(pilot) == 10 and len(gold) == 20
    assert pilot["recommendationid"].astype(int).min() >= 40                # piloto só da validação
    assert gold["recommendationid"].astype(int).max() < 40                 # ouro só do teste
    manifest = snapshots.read_manifest(gold_dir)
    assert manifest["aspects"]["version"] == 2 and manifest["stage"] == "ouro"
    assert sum(stratum["selected"] for stratum in manifest["strata"]) == 20
    with pytest.raises(FileExistsError):
        create("ouro", directories)


def test_reannotation_needs_the_gold_sample_and_is_a_subset_of_it(directories):
    with pytest.raises(FileNotFoundError, match="ouro"):
        create("reanotacao", directories)

    gold = snapshots.read_table(create("ouro", directories), "sample")
    subset = snapshots.read_table(create("reanotacao", directories), "sample")

    assert len(subset) == 5 and set(subset["recommendationid"]) <= set(gold["recommendationid"])


def test_import_keeps_raw_export_reports_missing_and_outside_reviews(directories):
    gold_dir = create("ouro", directories)
    gold_ids = snapshots.read_table(gold_dir, "sample")["recommendationid"].tolist()
    export_path = write_export(directories, gold_dir, set(gold_ids[:15]))
    data = json.loads(export_path.read_text())
    data.append({"data": {"recommendationid": "999"}, "annotations": data[0]["annotations"]})
    export_path.write_text(json.dumps(data), encoding="utf-8")

    import_dir = import_file(directories, "ouro", export_path, datetime(2026, 11, 10, tzinfo=timezone.utc))

    assert import_dir == gold_dir / "imports" / "20261110-000000"
    assert (import_dir / "export.json").read_bytes() == export_path.read_bytes()     # cópia exata
    report = snapshots.read_json(import_dir, "report")
    assert (report["sample_size"], report["annotated"], report["missing"]) == (20, 15, 5)
    assert any("fora da amostra" in problem for problem in report["problems"])
    annotations = snapshots.read_table(import_dir, "annotations")
    assert set(annotations["aspect_BUGS"]) == {"NEG"} and len(annotations) == 15
    snapshots.verify_snapshot(gold_dir)          # a importação não altera a amostra


def test_import_warns_when_taxonomy_changed_since_the_sample(directories):
    gold_dir = create("ouro", directories)
    directories["aspects_file"].write_text("taxonomia mudou\n", encoding="utf-8")

    import_dir = import_file(directories, "ouro", write_export(directories, gold_dir, set()),
                             datetime(2026, 11, 10, tzinfo=timezone.utc))

    assert any("aspects.yaml mudou" in problem for problem in snapshots.read_json(import_dir, "report")["problems"])


def test_agreement_between_gold_and_reannotation(directories):
    gold_dir = create("ouro", directories)
    reannotation_dir = create("reanotacao", directories)
    subset_ids = set(snapshots.read_table(reannotation_dir, "sample")["recommendationid"])
    gold_ids = set(snapshots.read_table(gold_dir, "sample")["recommendationid"])
    import_file(directories, "ouro", write_export(directories, gold_dir, gold_ids, "NEG", "ouro.json"),
                datetime(2026, 11, 10, tzinfo=timezone.utc))
    import_file(directories, "reanotacao",
                write_export(directories, reannotation_dir, subset_ids, "NEG", "reanotacao.json"),
                datetime(2026, 11, 17, tzinfo=timezone.utc))

    result_dir = workflow.agreement(ASPECTS_CONFIG, "ouro", "reanotacao", processed_dir=directories["processed_dir"],
                                    annotations_dir=directories["annotations_dir"],
                                    results_dir=directories["results_dir"], now=datetime(2026, 11, 18, tzinfo=timezone.utc))

    result = snapshots.read_json(result_dir, "agreement")
    assert result["summary"]["reviews_in_common"] == 5
    bugs = next(row for row in result["aspects"] if row["aspect"] == "BUGS")
    assert bugs["both_mentioned"] == 5 and bugs["polarity_agreement"] == 1.0


def test_unknown_stage_and_missing_import_are_reported(directories):
    with pytest.raises(ValueError, match="inexistente"):
        create("inexistente", directories)
    create("ouro", directories)
    create("reanotacao", directories)
    with pytest.raises(FileNotFoundError, match="annotation-import"):
        workflow.agreement(ASPECTS_CONFIG, "ouro", "reanotacao", processed_dir=directories["processed_dir"],
                           annotations_dir=directories["annotations_dir"], results_dir=directories["results_dir"])


def test_excluded_stages_stay_out_of_the_new_sample(directories):
    gold = set(snapshots.read_table(create("ouro", directories), "sample")["recommendationid"])

    other = set(snapshots.read_table(create("outra", directories), "sample")["recommendationid"])

    assert len(other) == 15 and not other & gold          # 40 do teste: 20 no ouro, 15 dos 20 restantes


def test_silver_labels_join_stages_and_reject_repeated_reviews(directories):
    for stage, ids in (("ouro", ["1", "2"]), ("outra", ["3"])):
        create(stage, directories)
        stage_dir = directories["annotations_dir"] / "20261109-000000_v1" / stage
        with snapshots.create_snapshot_dir(stage_dir / "llm", "modelo_20261110-000000") as output_dir:
            snapshots.write_table(pd.DataFrame({"recommendationid": ids, "irony": False}), output_dir, "annotations")
            snapshots.write_manifest(output_dir, {"layer": "annotations"})
    arguments = (directories["processed_dir"], directories["annotations_dir"])

    labels, sources = workflow.silver_labels(["ouro", "outra"], None, *arguments)

    assert sorted(labels["recommendationid"]) == ["1", "2", "3"] and [s.parent.parent.name for s in sources] == ["ouro", "outra"]
    with pytest.raises(ValueError, match="mais de uma etapa"):
        workflow.silver_labels(["ouro", "ouro"], None, *arguments)
