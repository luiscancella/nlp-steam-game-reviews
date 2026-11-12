"""Concordância entre duas anotações das mesmas reviews.

O que faz:
    Compara duas tabelas de anotação nas reviews em comum:
      - por aspecto, se foi mencionado: concordância e Kappa de Cohen (sim/não);
      - por aspecto, nas reviews em que as duas marcaram o aspecto: concordância e
        Kappa da polaridade;
      - a marca de ironia: concordância e Kappa.
    Serve para a reanotação cega (Kappa intra-anotador, PROJETO.md D015) e, depois,
    para comparar humano × LLM ou anotadores diferentes. O Kappa fica vazio quando
    não está definido (menos de duas categorias nas duas anotações).

O que espera:
    Duas tabelas no formato de annotation.label_studio.parse_export
    (recommendationid, irony e aspect_<CÓDIGO>) e os códigos dos aspectos.

O que produz:
    (tabela por aspecto, resumo com reviews em comum, ironia e Kappa médio de menção).
"""

import pandas as pd
from sklearn.metrics import cohen_kappa_score


def kappa(first, second) -> float | None:
    first, second = list(first), list(second)
    if not first or len(set(first) | set(second)) < 2:
        return None
    return round(float(cohen_kappa_score(first, second)), 3)


def share_equal(first: pd.Series, second: pd.Series) -> float | None:
    return round(float((first.to_numpy() == second.to_numpy()).mean()), 3) if len(first) else None


def compare(first: pd.DataFrame, second: pd.DataFrame, aspect_codes: list[str]) -> tuple[pd.DataFrame, dict]:
    merged = first.merge(second, on="recommendationid", suffixes=("_first", "_second"))
    rows = []
    for code in aspect_codes:
        labels_first, labels_second = merged[f"aspect_{code}_first"], merged[f"aspect_{code}_second"]
        mentioned_first, mentioned_second = labels_first.notna(), labels_second.notna()
        both = mentioned_first & mentioned_second
        rows.append({
            "aspect": code,
            "mentioned_first": int(mentioned_first.sum()),
            "mentioned_second": int(mentioned_second.sum()),
            "mention_agreement": share_equal(mentioned_first, mentioned_second),
            "mention_kappa": kappa(mentioned_first, mentioned_second),
            "both_mentioned": int(both.sum()),
            "polarity_agreement": share_equal(labels_first[both], labels_second[both]),
            "polarity_kappa": kappa(labels_first[both], labels_second[both]),
        })
    table = pd.DataFrame(rows)

    irony = merged[["irony_first", "irony_second"]].dropna()
    defined_kappas = table["mention_kappa"].dropna()
    summary = {
        "reviews_in_common": len(merged),
        "irony_agreement": share_equal(irony["irony_first"], irony["irony_second"]),
        "irony_kappa": kappa(irony["irony_first"], irony["irony_second"]),
        "mean_mention_kappa": round(float(defined_kappas.mean()), 3) if len(defined_kappas) else None,
    }
    return table, summary
