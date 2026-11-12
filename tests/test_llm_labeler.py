import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from steam_nlp.annotation import llm_labeler, workflow
from steam_nlp.config import load_config
from steam_nlp.storage import export as snapshots

ASPECTS = load_config("aspects")["aspects"]


def answer(aspects, irony=False):
    return json.dumps({"aspectos": [{"codigo": c, "polaridade": p, "trecho": t} for c, p, t in aspects],
                       "ironia": irony}, ensure_ascii=False)


class FakeClient:
    """Devolve as respostas na ordem e guarda as mensagens recebidas."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def chat(self, messages, schema):
        self.calls.append((messages, schema))
        return self.responses.pop(0)


def test_prompt_lists_every_aspect_and_examples_are_fictitious_pairs():
    messages = llm_labeler.messages_for(ASPECTS, "Hades", "texto da review")

    assert messages[0]["role"] == "system"
    assert all(f"- {code} (" in messages[0]["content"] for code in ASPECTS)
    assert len(messages) == 1 + 2 * len(llm_labeler.EXAMPLES) + 1
    assert messages[-1]["content"] == 'Jogo: Hades\nReview:\n"""\ntexto da review\n"""'
    for _, review, example in llm_labeler.EXAMPLES:    # os próprios exemplos respeitam a regra da evidência
        assert all(llm_labeler.has_evidence(item["trecho"], review) for item in example["aspectos"])


def test_schema_restricts_codes_and_polarities():
    item = llm_labeler.response_schema(ASPECTS)["properties"]["aspectos"]["items"]["properties"]

    assert item["codigo"]["enum"] == list(ASPECTS)
    assert item["polaridade"]["enum"] == ["POS", "NEG", "NEU"]


def test_aspects_without_evidence_in_the_review_are_discarded():
    review = "Roda liso no PC, mas a dublagem em português é péssima."

    parsed = llm_labeler.parse_response(answer([
        ("DESEMPENHO", "POS", "roda liso no pc"),               # caixa e pontuação diferentes: vale
        ("LOCALIZACAO", "NEG", "a dublagem em portugues"),      # sem acento: vale
        ("PRECO", "NEU", "vale cada centavo"),                  # não está no texto: descartado
    ]), ASPECTS, review)

    assert parsed["aspect_DESEMPENHO"] == "POS" and parsed["aspect_LOCALIZACAO"] == "NEG"
    assert parsed["aspect_PRECO"] is None
    assert parsed["discarded_without_evidence"] == ["PRECO"]
    assert parsed["irony"] is False


@pytest.mark.parametrize("text, message", [
    ("não é json", "não é JSON"),
    ('{"aspectos": {}, "ironia": false}', "lista"),
    ('{"aspectos": [{"codigo": "XYZ", "polaridade": "POS", "trecho": "a"}], "ironia": false}', "inválido"),
])
def test_invalid_responses_raise(text, message):
    with pytest.raises(ValueError, match=message):
        llm_labeler.parse_response(text, ASPECTS, "a")


def test_invalid_response_is_retried_and_then_recorded_as_error():
    client = FakeClient(["lixo", answer([("BUGS", "NEG", "crash")])])

    result = llm_labeler.label_review(client, ASPECTS, "1", "Jogo", "só crash", max_attempts=3)

    assert result["aspect_BUGS"] == "NEG" and result["attempts"] == 2 and result["error"] is None
    failed = llm_labeler.label_review(FakeClient(["x", "y"]), ASPECTS, "2", "Jogo", "texto", max_attempts=2)
    assert failed["error"] and failed["attempts"] == 2 and failed["aspect_BUGS"] is None


def test_label_with_llm_resumes_from_progress_and_writes_final_labels(tmp_path):
    processed_dir = tmp_path / "processed"
    with snapshots.create_snapshot_dir(processed_dir, "20261109-000000_v1") as output_dir:
        snapshots.write_table(pd.DataFrame({"recommendationid": ["x"]}), output_dir, "reviews")
        snapshots.write_manifest(output_dir, {"layer": "processed"})
    stage_dir = tmp_path / "annotations" / "20261109-000000_v1" / "ouro"
    sample = pd.DataFrame({"recommendationid": ["1", "2", "3"], "appid": [1, 1, 1], "game_name": ["J"] * 3,
                           "review": ["muito crash", "preço alto", "lindo"], "stratum": ["aleatoria"] * 3,
                           "order": [1, 2, 3]})
    with snapshots.create_snapshot_dir(stage_dir.parent, "ouro") as output_dir:
        snapshots.write_table(sample, output_dir, "sample")
        snapshots.write_manifest(output_dir, {"layer": "annotations"})
    aspects_file = tmp_path / "aspects.yaml"
    aspects_file.write_text("teste\n", encoding="utf-8")
    config = {"llm": {"model": "modelo:teste", "url": "-", "temperature": 0, "seed": 1, "timeout_seconds": 1,
                      "max_attempts": 2}}
    aspects_config = {"version": 2, "aspects": ASPECTS}
    arguments = dict(processed_dir=processed_dir, annotations_dir=tmp_path / "annotations", aspects_file=aspects_file)

    first = FakeClient([answer([("BUGS", "NEG", "muito crash")])])
    assert workflow.label_with_llm(config, aspects_config, "ouro", client=first, limit=1, **arguments) is None

    second = FakeClient([answer([("PRECO", "NEG", "preço alto")]), answer([], irony=True)])
    output_dir = workflow.label_with_llm(config, aspects_config, "ouro", client=second,
                                         now=datetime(2026, 11, 10, tzinfo=timezone.utc), **arguments)

    assert len(second.calls) == 2                                     # a review 1 não foi pedida de novo
    assert output_dir == stage_dir / "llm" / "modelo-teste_20261110-000000"
    labels = snapshots.read_table(output_dir, "annotations").set_index("recommendationid")
    assert labels.loc["1", "aspect_BUGS"] == "NEG" and labels.loc["2", "aspect_PRECO"] == "NEG"
    assert bool(labels.loc["3", "irony"])
    assert set(labels["annotator"]) == {"modelo:teste"}
    report = snapshots.read_json(output_dir, "report")
    assert report["labeled"] == 3 and report["errors"] == 0
    assert (output_dir / "prompt.txt").read_text(encoding="utf-8").startswith("Você anota reviews")
    assert workflow.latest_llm_labels(stage_dir) == output_dir


def test_timeout_counts_as_failed_attempt():
    import requests

    class TimingOutClient(FakeClient):
        def chat(self, messages, schema):
            if not self.calls:
                self.calls.append(None)
                raise requests.Timeout("lento")
            return super().chat(messages, schema)

    result = llm_labeler.label_review(TimingOutClient([answer([("BUGS", "NEG", "crash")])]), ASPECTS, "1", "J",
                                      "crash", max_attempts=2)

    assert result["aspect_BUGS"] == "NEG" and result["attempts"] == 2


def test_server_error_counts_as_failed_attempt():
    import requests

    class AbortingClient(FakeClient):
        def chat(self, messages, schema):
            self.calls.append(None)
            response = requests.Response()
            response.status_code, response._content = 500, b'{"error":"token repeat limit reached"}'
            raise requests.HTTPError("500 Server Error", response=response)

    result = llm_labeler.label_review(AbortingClient([]), ASPECTS, "1", "J", "crash", max_attempts=2)

    assert result["irony"] is None and result["attempts"] == 2
    assert "token repeat limit reached" in result["error"]


def test_client_sends_response_token_limit():
    client = llm_labeler.OllamaClient.from_config(load_config("annotation")["llm"])

    assert client.options["num_predict"] == load_config("annotation")["llm"]["max_response_tokens"]
