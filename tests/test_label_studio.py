import copy
import json
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pandas as pd
import pytest

from steam_nlp.annotation import label_studio, taxonomy
from steam_nlp.config import load_config

ASPECTS = load_config("aspects")["aspects"]
# exportações feitas com a interface da versão 2 ainda trazem BUGS
ANNOTATION_ASPECTS = taxonomy.annotation_aspects(load_config("aspects"))
# Exportação real do Label Studio 1.23.2 (projeto de teste, textos fictícios).
REAL_EXPORT = json.loads((Path(__file__).parent / "fixtures" / "label_studio_export.json").read_text(encoding="utf-8"))


def choice(name, values):
    return {"from_name": name, "to_name": "review", "type": "choices", "value": {"choices": values}}


def task(recommendation_id, results, cancelled=False, updated_at="2026-11-10T10:00:00Z"):
    return {"data": {"recommendationid": recommendation_id},
            "annotations": [{"completed_by": 1, "result": results, "was_cancelled": cancelled, "updated_at": updated_at}]}


def test_label_config_is_valid_xml_with_every_aspect_and_its_polarity():
    root = ElementTree.fromstring(label_studio.label_config(ASPECTS))

    aspect_choices = root.find("Choices[@name='aspectos']")
    assert [item.get("alias") for item in aspect_choices] == list(ASPECTS)
    assert aspect_choices.get("choice") == "multiple"
    for code in ASPECTS:
        view = root.find(f"View[@whenChoiceValue='{code}']")
        assert view.get("visibleWhen") == "choice-selected"
        assert [item.get("value") for item in view.find("Choices")] == ["POS", "NEG", "NEU"]
    assert root.find("Choices[@name='ironia']").get("required") == "true"
    assert root.find("TextArea[@name='nao_coube']") is not None


def test_tasks_carry_text_and_game_but_not_labels():
    sample = pd.DataFrame([{"recommendationid": "9", "appid": 1, "game_name": "Hades", "review": "texto",
                            "stratum": "aleatoria", "order": 1}])

    assert label_studio.tasks(sample) == [
        {"data": {"recommendationid": "9", "game": "Hades", "review": "texto", "order": 1}}]


def test_parse_real_export():
    table, problems = label_studio.parse_export(REAL_EXPORT, ANNOTATION_ASPECTS)

    assert problems == []
    first, second = table.set_index("recommendationid").loc[["111", "222"]].to_dict("records")
    assert (first["aspect_DESEMPENHO"], first["aspect_SUPORTE"], first["irony"]) == ("POS", "NEG", False)
    assert second["aspect_LOCALIZACAO"] == "NEG" and second["irony"] is True
    assert second["uncovered_comment"] == "nota irônica"
    assert pd.isna(first["aspect_BUGS"])


def test_problems_are_reported_without_losing_the_annotation():
    export = [
        task("1", [choice("aspectos", ["BUGS"]), choice("ironia", ["nao"])]),                        # sem polaridade
        task("2", [choice("aspectos", []), choice("polaridade_PRECO", ["POS"]), choice("ironia", ["nao"])]),  # sobra
        task("3", [choice("aspectos", ["PRECO"]), choice("polaridade_PRECO", ["POS"])]),               # sem ironia
        task("4", [choice("ironia", ["sim"])], cancelled=True),                                         # pulada
    ]

    table, problems = label_studio.parse_export(export, ANNOTATION_ASPECTS)
    rows = table.set_index("recommendationid")

    assert rows.loc["1", "aspect_BUGS"] == label_studio.MISSING_POLARITY
    assert pd.isna(rows.loc["2", "aspect_PRECO"])
    assert pd.isna(rows.loc["3", "irony"])
    assert "4" not in rows.index
    assert problems == ["1: BUGS marcado sem polaridade",
                        "2: polaridade de PRECO sem o aspecto marcado (ignorada)",
                        "3: ironia não marcada",
                        "4: sem anotação (pulada ou vazia)"]


def test_latest_annotation_wins_and_display_text_is_mapped_to_code():
    export = [task("1", [choice("aspectos", ["ARTE: Visual e som"]), choice("polaridade_ARTE", ["NEG"]),
                         choice("ironia", ["nao"])], updated_at="2026-11-10T09:00:00Z")]
    newer = copy.deepcopy(export[0]["annotations"][0])
    newer["result"][1] = choice("polaridade_ARTE", ["POS"])
    newer["updated_at"] = "2026-11-10T11:00:00Z"
    export[0]["annotations"].append(newer)

    table, problems = label_studio.parse_export(export, ANNOTATION_ASPECTS)

    assert table.loc[0, "aspect_ARTE"] == "POS"
    assert problems == ["1: 2 anotações; usada a mais recente"]


def test_unknown_aspect_is_reported():
    _, problems = label_studio.parse_export([task("1", [choice("aspectos", ["XYZ"]), choice("ironia", ["nao"])])], ASPECTS)

    assert problems == ["1: aspectos desconhecidos ['XYZ']"]
