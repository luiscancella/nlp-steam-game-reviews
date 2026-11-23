"""Aspectos absorvidos por outro na taxonomia atual (configs/aspects.yaml, campo `merged`).

O que faz:
    Na versão 3 da taxonomia, BUGS foi absorvido por DESEMPENHO (PROJETO.md D022). As
    anotações feitas com a interface antiga continuam guardadas como foram feitas, com
    aspect_BUGS; a junção é aplicada na leitura, por `merge_aspects`. Polaridade do
    aspecto juntado: a única polaridade com julgamento (POS ou NEG) entre as partes;
    elogio e crítica juntos viram NEU (guia de anotação, regra 4); só NEU fica NEU;
    aspecto marcado sem polaridade só vale se nenhuma parte tiver polaridade.

O que espera:
    Uma tabela com colunas aspect_<CÓDIGO> e a configuração de aspectos.

O que produz:
    A mesma tabela com as colunas absorvidas removidas e o aspecto de destino
    combinado. Tabela sem as colunas absorvidas (rótulos novos) volta sem mudança.
"""

import pandas as pd

from steam_nlp.annotation.label_studio import MISSING_POLARITY


def annotation_aspects(aspects_config: dict) -> dict:
    """Aspectos atuais mais os absorvidos, para ler exportações feitas com a interface antiga."""
    merged = aspects_config.get("merged", {})
    return {**aspects_config["aspects"], **{old: {"name": old} for old in merged}}


def merge_polarity(values: list) -> str | None:
    present = [value for value in values if value is not None and not pd.isna(value)]
    if not present:
        return None
    judged = {value for value in present if value in ("POS", "NEG")}
    if len(judged) == 1:
        return judged.pop()
    if judged or "NEU" in present:
        return "NEU"
    return MISSING_POLARITY


def merge_aspects(table: pd.DataFrame, aspects_config: dict) -> pd.DataFrame:
    merged = aspects_config.get("merged", {})
    sources = {old: new for old, new in merged.items() if f"aspect_{old}" in table.columns}
    if not sources:
        return table
    table = table.copy()
    for new in set(sources.values()):
        columns = [f"aspect_{new}"] + [f"aspect_{old}" for old, target in sources.items() if target == new]
        table[f"aspect_{new}"] = [merge_polarity(list(values)) for values in table[columns].itertuples(index=False)]
    return table.drop(columns=[f"aspect_{old}" for old in sources])
