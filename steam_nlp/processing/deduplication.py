"""Remoção de reviews duplicadas.

O que faz:
    Duas reviews são duplicatas exatas quando o texto limpo é igual depois de
    converter para minúsculas, trocar pontuação e símbolos por espaço e juntar
    espaços repetidos ("Muito bom!!!" e "muito bom" são iguais). A comparação vale
    para a base inteira, entre jogos diferentes, porque copypasta circula entre
    jogos e vazaria entre treino e teste. Fica a ocorrência mais antiga
    (timestamp_created; empate por recommendationid).

    A chave de comparação só é usada aqui: o texto da review não é alterado.
    Quase-duplicatas (templates que variam em poucos caracteres) não são tratadas;
    MinHash fica para quando a duplicata exata estiver medida (PROJETO.md D005).

O que espera:
    Tabela de reviews com `review`, `timestamp_created` e `recommendationid`.

O que produz:
    (mantidas, descartadas), na ordem original. As descartadas têm
    `discard_reason` e `duplicate_of` (recommendationid da ocorrência mantida).
"""

import re

import pandas as pd

REASON_DUPLICATE = "duplicata"

RE_NON_WORD = re.compile(r"[\W_]+")   # `re` do Python: \W reconhece letras acentuadas


def duplicate_key(text: str) -> str:
    return RE_NON_WORD.sub(" ", text.lower()).strip()


def run(reviews: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    keys = reviews["review"].map(duplicate_key)
    oldest_first = reviews.assign(_key=keys).sort_values(
        ["timestamp_created", "recommendationid"], kind="stable")
    is_duplicate = oldest_first["_key"].duplicated(keep="first")
    first_by_key = (oldest_first[~is_duplicate].set_index("_key")["recommendationid"])

    duplicates = oldest_first[is_duplicate]
    discarded = duplicates.drop(columns="_key").assign(
        discard_reason=REASON_DUPLICATE,
        duplicate_of=duplicates["_key"].map(first_by_key).to_numpy(),
    )
    kept = reviews.drop(index=duplicates.index)
    return kept, discarded.sort_index()
