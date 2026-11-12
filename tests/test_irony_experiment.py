from datetime import datetime, timezone

import pandas as pd
import pytest

from steam_nlp.experiments import irony
from steam_nlp.storage import export as snapshots

SETTINGS = {"sentiment_model": "modelo/falso", "model_revision": "abc", "max_length": 128, "batch_size": 8,
            "split": "test"}
NOW = datetime(2026, 11, 10, tzinfo=timezone.utc)


def fake_scorer(texts, model_name, revision, max_length, batch_size):
    """Lê o texto literalmente: 'horrível' é negativo, o resto é positivo (não entende ironia)."""
    negative = [("horrível" in text) for text in texts]
    return pd.DataFrame({"sentiment_label": ["negativa" if n else "positiva" for n in negative],
                         "score_negativa": [0.9 if n else 0.1 for n in negative],
                         "score_neutra": [0.0] * len(texts),
                         "score_positiva": [0.1 if n else 0.9 for n in negative]})


@pytest.fixture
def setup(tmp_path):
    rows = [
        # (id, texto, voted_up, votos de engraçada, previsão do baseline)
        ("1", "jogo horrível, 300 horas, recomendo", True, 5, "positiva"),    # irônica: fora do domínio erra
        ("2", "jogo ótimo", True, 0, "positiva"),
        ("3", "horrível de verdade", False, 0, "negativa"),
        ("4", "ótimo jogo, adorei", True, 0, "positiva"),
    ]
    reviews = pd.DataFrame([{"recommendationid": r[0], "review": r[1], "voted_up": r[2], "votes_funny": r[3],
                             "game_name": "Jogo", "word_count": len(r[1].split()), "split": "test"} for r in rows])
    processed_dir = tmp_path / "processed"
    with snapshots.create_snapshot_dir(processed_dir, "20261109-000000_v1") as output_dir:
        snapshots.write_table(reviews, output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    results_dir = tmp_path / "results"
    with snapshots.create_snapshot_dir(results_dir / "sentiment_baseline", "20261110-000000") as output_dir:
        snapshots.write_table(pd.DataFrame({"recommendationid": [r[0] for r in rows],
                                            "logistic_regression": [r[4] for r in rows]}), output_dir, "predictions")
        snapshots.write_manifest(output_dir, {"input": {"processed_snapshot": "20261109-000000_v1"}})
    return {"processed_dir": processed_dir, "features_dir": tmp_path / "features",
            "annotations_dir": tmp_path / "annotations", "results_dir": results_dir}


def run(setup, scorer=fake_scorer, now=NOW):
    return irony.run({"irony": SETTINGS}, scorer=scorer, now=now, **setup)


def test_part_a_measures_disagreement_against_voted_up(setup):
    output_dir = run(setup)

    results = snapshots.read_json(output_dir, "metrics")
    part_a = results["part_a"]
    assert part_a["reviews"] == 4
    assert part_a["disagreement"]["out_of_domain"] == 0.25          # só a review irônica
    assert part_a["disagreement"]["in_domain"] == 0.0
    assert part_a["disagreement"]["out_of_domain_positive_reviews_read_as_negative"] == round(1 / 3, 4)
    funny = {row["funny_votes"]: row["out_of_domain"] for row in part_a["disagreement_by_funny_votes"]}
    assert funny == {"0": 0.0, "2 a 5": 1.0}
    assert results["part_b"] is None                                # sem ouro importado
    predictions = snapshots.read_table(output_dir, "predictions").set_index("recommendationid")
    assert bool(predictions.loc["1", "disagreement_out_of_domain"]) is True


def test_scores_are_computed_once_and_reused(setup):
    run(setup)
    calls = []

    def counting_scorer(*args):
        calls.append(args)
        return fake_scorer(*args)

    run(setup, scorer=counting_scorer, now=datetime(2026, 11, 11, tzinfo=timezone.utc))

    assert calls == []


def test_part_b_compares_disagreement_with_annotated_irony(setup):
    stage_dir = setup["annotations_dir"] / "20261109-000000_v1" / "ouro"
    with snapshots.create_snapshot_dir(stage_dir.parent, "ouro") as output_dir:
        snapshots.write_table(pd.DataFrame({"recommendationid": ["1", "2", "3", "4"]}), output_dir, "sample")
        snapshots.write_manifest(output_dir, {"layer": "annotations"})
    with snapshots.create_snapshot_dir(stage_dir / "imports", "20261110-120000") as output_dir:
        snapshots.write_table(pd.DataFrame({"recommendationid": ["1", "2", "3", "4"],
                                            "irony": [True, False, False, False]}), output_dir, "annotations")
        snapshots.write_manifest(output_dir, {"layer": "annotations"})

    part_b = snapshots.read_json(run(setup), "metrics")["part_b"]

    assert part_b["annotated_reviews"] == 4 and part_b["irony_reviews"] == 1
    assert part_b["out_of_domain"]["irony_share_when_disagreeing"] == 1.0
    assert part_b["out_of_domain"]["irony_share_when_agreeing"] == 0.0
    assert part_b["out_of_domain"]["irony_reviews"]["accuracy"] == 0.0     # erra a irônica
    assert part_b["in_domain"]["irony_reviews"]["accuracy"] == 1.0


def test_missing_baseline_is_reported(setup):
    import shutil
    shutil.rmtree(setup["results_dir"] / "sentiment_baseline")

    with pytest.raises(FileNotFoundError, match="sentiment-baseline"):
        run(setup)
