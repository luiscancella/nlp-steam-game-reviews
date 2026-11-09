"""Filtros de conteúdo mínimo das reviews.

O que faz:
    Descarta, nesta ordem (cada regra só vê o que sobrou da anterior, para que o
    relatório por regra some ao total removido):
      1. sem_letra_nem_digito: texto limpo vazio ou sem nenhuma letra ou dígito
         (só pontuação, emoji ou arte);
      2. curta: menos de `min_words` palavras no texto limpo.

O que espera:
    Tabela de reviews com `review` e `word_count` (saída do cleaner) e o número
    mínimo de palavras.

O que produz:
    (mantidas, descartadas). As descartadas têm a coluna `discard_reason`.
"""

import re

import pandas as pd

REASON_NO_LETTER_OR_DIGIT = "sem_letra_nem_digito"
REASON_TOO_SHORT = "curta"

# Letra ou dígito em qualquer alfabeto. Usado com o `re` do Python: no RE2 do
# pandas 3, \w é só ASCII e "é" não contaria como letra (D003 antiga).
RE_LETTER_OR_DIGIT = re.compile(r"[^\W_]")


def run(reviews: pd.DataFrame, min_words: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    has_letter_or_digit = reviews["review"].map(lambda text: RE_LETTER_OR_DIGIT.search(text) is not None)
    without_content = reviews[~has_letter_or_digit].assign(discard_reason=REASON_NO_LETTER_OR_DIGIT)
    remaining = reviews[has_letter_or_digit]

    too_short = remaining["word_count"] < min_words
    short = remaining[too_short].assign(discard_reason=REASON_TOO_SHORT)
    kept = remaining[~too_short]

    return kept, pd.concat([without_content, short])
