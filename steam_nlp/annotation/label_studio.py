"""Conversão entre o projeto e o formato do Label Studio.

O que faz:
    - label_config: gera a interface de anotação (XML do Label Studio) a partir do
      configs/aspects.yaml: aspectos mencionados (múltipla escolha), a polaridade
      de cada aspecto marcado (POS, NEG ou NEU, visível só quando o aspecto é
      marcado), ironia (sim ou não) e um campo livre para o comentário que não
      coube em nenhum aspecto (sinal para rever a taxonomia, D013).
    - tasks: converte uma amostra em tarefas para importar no Label Studio.
    - parse_export: lê a exportação JSON do Label Studio e devolve uma linha por
      review anotada, com a polaridade de cada aspecto, e a lista de problemas
      encontrados (aspecto marcado sem polaridade, tarefa sem anotação etc.).

O que espera:
    O dicionário de aspectos do configs/aspects.yaml, a amostra (sampling.select)
    ou a exportação JSON do Label Studio (lista de tarefas com "annotations").

O que produz:
    Texto XML, lista de tarefas (dicionários) ou (tabela de anotações, problemas).
    As tarefas não levam voted_up nem votos de "engraçada": a anotação é cega.
"""

from xml.sax.saxutils import quoteattr

import pandas as pd

TEXT_TAG = "review"
ASPECTS_TAG = "aspectos"
IRONY_TAG = "ironia"
UNCOVERED_TAG = "nao_coube"
POLARITIES = ("POS", "NEG", "NEU")
MISSING_POLARITY = "SEM_POLARIDADE"


def polarity_tag(code: str) -> str:
    return f"polaridade_{code}"


def label_config(aspects: dict) -> str:
    lines = [
        "<View>",
        '  <Header value="Jogo: $game"/>',
        f'  <Text name="{TEXT_TAG}" value="${TEXT_TAG}"/>',
        '  <Header value="Aspectos mencionados (marque todos; nenhum também é válido)"/>',
        f'  <Choices name="{ASPECTS_TAG}" toName="{TEXT_TAG}" choice="multiple" showInline="false">',
    ]
    for code, aspect in aspects.items():
        lines.append(f"    <Choice value={quoteattr(f'{code}: {aspect['name']}')} alias={quoteattr(code)}"
                     f" hint={quoteattr(aspect['covers'])}/>")
    lines.append("  </Choices>")
    for code in aspects:
        lines += [
            f'  <View visibleWhen="choice-selected" whenTagName="{ASPECTS_TAG}" whenChoiceValue={quoteattr(code)}>',
            f'    <Header value={quoteattr(f"Polaridade de {code}")}/>',
            f'    <Choices name="{polarity_tag(code)}" toName="{TEXT_TAG}" choice="single" showInline="true">',
            *[f'      <Choice value="{polarity}"/>' for polarity in POLARITIES],
            "    </Choices>",
            "  </View>",
        ]
    lines += [
        '  <Header value="Linguagem não literal (ironia, sarcasmo, hipérbole)"/>',
        f'  <Choices name="{IRONY_TAG}" toName="{TEXT_TAG}" choice="single" showInline="true" required="true">',
        '    <Choice value="sim"/>',
        '    <Choice value="nao"/>',
        "  </Choices>",
        '  <Header value="Comentário que não coube em nenhum aspecto (opcional)"/>',
        f'  <TextArea name="{UNCOVERED_TAG}" toName="{TEXT_TAG}" rows="2" editable="true" maxSubmissions="1"/>',
        "</View>",
    ]
    return "\n".join(lines) + "\n"


def tasks(sample: pd.DataFrame) -> list[dict]:
    return [{"data": {"recommendationid": row.recommendationid, "game": row.game_name, TEXT_TAG: row.review,
                      "order": int(row.order)}}
            for row in sample.itertuples(index=False)]


def parse_export(export: list[dict], aspects: dict) -> tuple[pd.DataFrame, list[str]]:
    """Uma linha por review anotada e a lista de problemas encontrados.

    Colunas: recommendationid, annotator, annotated_at, irony (True, False ou vazio),
    uncovered_comment e aspect_<CÓDIGO> com POS, NEG, NEU, SEM_POLARIDADE (aspecto
    marcado sem polaridade) ou vazio (aspecto não mencionado). Tarefas puladas
    (`was_cancelled`) não entram. Se uma tarefa tiver mais de uma anotação, vale a
    mais recente.
    """
    rows, problems = [], []
    for task in export:
        recommendation_id = str(task["data"]["recommendationid"])
        annotations = [item for item in task.get("annotations", []) if not item.get("was_cancelled")]
        if not annotations:
            problems.append(f"{recommendation_id}: sem anotação (pulada ou vazia)")
            continue
        if len(annotations) > 1:
            problems.append(f"{recommendation_id}: {len(annotations)} anotações; usada a mais recente")
        annotation = max(annotations, key=lambda item: item.get("updated_at") or item.get("created_at") or "")
        rows.append(_parse_annotation(recommendation_id, annotation, aspects, problems))
    columns = (["recommendationid", "annotator", "annotated_at", "irony", "uncovered_comment"]
               + [f"aspect_{code}" for code in aspects])
    return pd.DataFrame(rows, columns=columns), problems


def _parse_annotation(recommendation_id: str, annotation: dict, aspects: dict, problems: list[str]) -> dict:
    values = {item["from_name"]: item.get("value", {}) for item in annotation.get("result", [])}
    selected = {_aspect_code(choice, aspects) for choice in values.get(ASPECTS_TAG, {}).get("choices", [])}
    unknown = selected - set(aspects)
    if unknown:
        problems.append(f"{recommendation_id}: aspectos desconhecidos {sorted(unknown)}")

    row = {
        "recommendationid": recommendation_id,
        "annotator": str(annotation.get("completed_by")),
        "annotated_at": annotation.get("updated_at") or annotation.get("created_at"),
        "irony": None,
        "uncovered_comment": " ".join(values.get(UNCOVERED_TAG, {}).get("text", [])).strip() or None,
    }
    irony = values.get(IRONY_TAG, {}).get("choices", [])
    if irony:
        row["irony"] = irony[0] == "sim"
    else:
        problems.append(f"{recommendation_id}: ironia não marcada")

    for code in aspects:
        polarity = values.get(polarity_tag(code), {}).get("choices", [])
        if code in selected:
            if polarity:
                row[f"aspect_{code}"] = polarity[0]
            else:
                row[f"aspect_{code}"] = MISSING_POLARITY
                problems.append(f"{recommendation_id}: {code} marcado sem polaridade")
        else:
            row[f"aspect_{code}"] = None
            if polarity:   # sobra de um aspecto marcado e depois desmarcado; a polaridade é ignorada
                problems.append(f"{recommendation_id}: polaridade de {code} sem o aspecto marcado (ignorada)")
    return row


def _aspect_code(choice: str, aspects: dict) -> str:
    """Código do aspecto, seja o valor gravado o código ("DESEMPENHO") ou o texto exibido."""
    prefix = choice.split(":", 1)[0].strip()
    return prefix if prefix in aspects else choice
