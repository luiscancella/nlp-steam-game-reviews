import pytest

from steam_nlp.config import load_config


def test_load_config_returns_yaml_mapping(tmp_path):
    (tmp_path / "example.yaml").write_text("seed: 42\nlanguages: [brazilian]\n", encoding="utf-8")

    config = load_config("example", configs_dir=tmp_path)

    assert config == {"seed": 42, "languages": ["brazilian"]}


def test_load_config_reports_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError, match="missing.yaml"):
        load_config("missing", configs_dir=tmp_path)


@pytest.mark.parametrize("content", ["", "- a\n- b\n", "apenas texto\n"])
def test_load_config_rejects_non_mapping_content(tmp_path, content):
    (tmp_path / "invalid.yaml").write_text(content, encoding="utf-8")

    with pytest.raises(ValueError, match="mapeamento"):
        load_config("invalid", configs_dir=tmp_path)


def test_project_scraping_config_has_unique_games():
    config = load_config("scraping")

    appids = [game["appid"] for game in config["games"]]

    assert len(appids) == 42
    assert len(appids) == len(set(appids)), "appid repetido em configs/scraping.yaml"
    assert all(isinstance(appid, int) and appid > 0 for appid in appids)
