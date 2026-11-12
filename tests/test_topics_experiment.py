import copy
import shutil
from datetime import datetime, timezone

import pandas as pd
import pytest

from steam_nlp.experiments import topics
from steam_nlp.storage import export as snapshots

THEMES = {
    "Jogo Lento": "fps trava otimização placa travamento queda",
    "Jogo Caro": "preço caro promoção reais dlc desconto",
}


def write_processed(processed_dir, reviews):
    with snapshots.create_snapshot_dir(processed_dir, "20261109-000000_v1") as output_dir:
        snapshots.write_table(reviews, output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})


@pytest.fixture
def directories(tmp_path):
    processed_dir = tmp_path / "processed"
    rows = []
    for appid, (game, words) in enumerate(THEMES.items(), start=1):
        vocabulary = words.split()
        for index in range(30):
            rows.append({"recommendationid": f"{appid}-{index}", "appid": appid, "game_name": game,
                         "voted_up": index % 3 != 0, "split": "train" if index < 24 else "test",
                         "review": " ".join(vocabulary[(index + offset) % len(vocabulary)] for offset in range(4))
                                   + " jogo muito"})
    write_processed(processed_dir, pd.DataFrame(rows))
    stopwords = tmp_path / "stopwords.txt"
    stopwords.write_text("# teste\njogo\nmuito\n", encoding="utf-8")
    return {"processed": processed_dir, "features": tmp_path / "features", "results": tmp_path / "results",
            "stopwords": stopwords}


@pytest.fixture
def config(directories):
    vocabulary = {"representation": "counts", "lowercase": True, "strip_accents": True,
                  "token_pattern": r"(?u)\b[^\W\d_]{2,}\b", "stopword_files": [str(directories["stopwords"])],
                  "ngram_range": [1, 1], "min_df": 1, "max_df": 1.0}
    return {
        "seed": 42,
        "feature_sets": {"topics_counts": vocabulary, "topics_tfidf": {**vocabulary, "representation": "tfidf"}},
        "topic_modeling": {"split": "train", "lda_features": "topics_counts", "nmf_features": "topics_tfidf",
                           "numbers_of_topics": [2, 3], "top_words": 5, "coherence_top_words": 4,
                           "diversity_top_words": 4, "example_reviews": 2, "top_games": 2,
                           "lda_max_iter": 50, "nmf_max_iter": 400},
    }


def run(config, directories, now=datetime(2026, 11, 10, tzinfo=timezone.utc)):
    return topics.run(config, processed_dir=directories["processed"], features_dir=directories["features"],
                      results_dir=directories["results"], now=now)


def test_experiment_writes_metrics_topics_and_manifest(config, directories):
    output_dir = run(config, directories)

    assert output_dir == directories["results"] / "topic_modeling" / "20261110-000000"
    names = sorted(path.name for path in output_dir.iterdir())
    assert names == ["manifest.json", "metrics.json",
                     "topicos_lda_k2.md", "topicos_lda_k3.md", "topicos_nmf_k2.md", "topicos_nmf_k3.md",
                     "topics_lda_k2.json", "topics_lda_k3.json", "topics_nmf_k2.json", "topics_nmf_k3.json"]
    metrics = snapshots.read_json(output_dir, "metrics")
    assert [(row["method"], row["number_of_topics"]) for row in metrics] == [
        ("lda", 2), ("lda", 3), ("nmf", 2), ("nmf", 3)]
    manifest = snapshots.read_manifest(output_dir)
    assert manifest["input"]["processed_snapshot"] == "20261109-000000_v1"
    assert manifest["input"]["features"]["lda"]["dir"] == "20261109-000000_v1/topics_counts"
    snapshots.verify_snapshot(output_dir)


def test_topics_use_only_train_and_identify_the_game_behind_each_topic(config, directories):
    output_dir = run(config, directories)

    for topic in snapshots.read_json(output_dir, "topics_nmf_k2"):
        assert topic["top_games"][0]["share_of_topic"] == 1.0     # cada tema vem de um só jogo
        words = {word["word"] for word in topic["top_words"]}
        assert "jogo" not in words and "muito" not in words       # stopwords aplicadas
        assert all(int(example["recommendationid"].split("-")[1]) < 24 for example in topic["examples"])
    markdown = (output_dir / "topicos_nmf_k2.md").read_text(encoding="utf-8")
    assert "**Classificação:** _a preencher_" in markdown and "Jogos que mais contribuem" in markdown


def test_feature_sets_are_saved_once_and_reused(config, directories):
    run(config, directories)
    feature_dir = directories["features"] / "20261109-000000_v1" / "topics_counts"
    manifest = snapshots.read_manifest(feature_dir)

    run(config, directories, now=datetime(2026, 11, 11, tzinfo=timezone.utc))

    assert snapshots.read_manifest(feature_dir)["created_at"] == manifest["created_at"]
    assert manifest["shapes"]["train"][0] == 48 and manifest["shapes"]["test"][0] == 12


def test_changed_parameters_or_stopwords_require_a_new_feature_set_name(config, directories):
    run(config, directories)

    changed = copy.deepcopy(config)
    changed["feature_sets"]["topics_counts"]["min_df"] = 2
    with pytest.raises(ValueError, match="outro nome"):
        run(changed, directories, now=datetime(2026, 11, 12, tzinfo=timezone.utc))

    directories["stopwords"].write_text("jogo\n", encoding="utf-8")
    with pytest.raises(ValueError, match="outro nome"):
        run(config, directories, now=datetime(2026, 11, 13, tzinfo=timezone.utc))


def test_unknown_feature_set_is_rejected(config, directories):
    config["topic_modeling"]["lda_features"] = "inexistente"

    with pytest.raises(ValueError, match="inexistente"):
        run(config, directories)


def test_examples_skip_reviews_that_repeat_a_phrase(config, directories):
    processed = directories["processed"] / "20261109-000000_v1"
    reviews = snapshots.read_table(processed, "reviews")
    reviews.loc[0, "review"] = " ".join(["fps"] * 40)          # repetição pura, peso máximo no tema
    shutil.rmtree(processed)
    write_processed(directories["processed"], reviews)

    output_dir = run(config, directories)

    lda_topics = snapshots.read_json(output_dir, "topics_lda_k2")
    assert "1-0" not in [example["recommendationid"] for topic in lda_topics for example in topic["examples"]]
    assert all(len(topic["examples"]) == 2 for topic in lda_topics)


def test_distinct_word_ratio():
    assert topics.distinct_word_ratio("lixo lixo lixo lixo") == 0.25
    assert topics.distinct_word_ratio("roda liso no meu pc") == 1.0
    assert topics.distinct_word_ratio("") == 1.0
