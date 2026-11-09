"""Identificação e filtragem do idioma das reviews.

O que faz:
    O filtro `language=brazilian` da Steam é declarado pelo autor e vem sujo
    (inglês, espanhol, cirílico). Para cada review:
      1. textos com menos de `min_words_for_detection` palavras não passam pelo
         detector e recebem idioma "undetermined"; não são descartados, porque em
         textos curtos a detecção não é confiável;
      2. os demais passam pela lingua, restrita a `candidate_languages`, que
         devolve o idioma mais provável e a confiança;
      3. descarta, nesta ordem:
         - escrita_nao_latina: mais de `max_non_latin_letter_fraction` das letras
           fora do alfabeto latino (cirílico, árabe, CJK), que o detector restrito
           não reconhece;
         - idioma_estrangeiro: idioma detectado diferente de `expected_language`
           com confiança >= `min_confidence_to_discard`.
    O limiar alto é intencional: abaixo de 0,9 a lingua marca como inglês ou
    espanhol muito português com gíria ("Esse é o GOAT dos roguelikes": inglês,
    0,79); acima, só inglês e espanhol de fato (D003 antiga).

O que espera:
    Tabela de reviews com `review` e `word_count` e os parâmetros de
    `language_detection` do configs/preprocessing.yaml.

O que produz:
    (mantidas, descartadas), ambas com `detected_language` (nome do idioma em
    minúsculas, ou "undetermined") e `language_confidence` (vazia quando
    "undetermined"). As descartadas têm `discard_reason`.
"""

import re

import pandas as pd
from lingua import Language, LanguageDetectorBuilder

UNDETERMINED = "undetermined"
REASON_NON_LATIN_SCRIPT = "escrita_nao_latina"
REASON_FOREIGN_LANGUAGE = "idioma_estrangeiro"

# Latim básico, Latin-1, Latin Extended A/B e Latin Extended Additional.
RE_LATIN_LETTER = re.compile("[A-Za-zÀ-ɏḀ-ỿ]")


def non_latin_letter_fraction(text: str) -> float:
    letters = [character for character in text if character.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for letter in letters if not RE_LATIN_LETTER.match(letter)) / len(letters)


def detect(texts: list[str], candidate_languages: list[str]) -> list[tuple[str, float]]:
    """(idioma mais provável, confiança) para cada texto."""
    languages = [Language.from_str(name) for name in candidate_languages]
    detector = LanguageDetectorBuilder.from_languages(*languages).build()
    results = []
    for confidence_values in detector.compute_language_confidence_values_in_parallel(texts):
        best = confidence_values[0]
        results.append((best.language.name.lower(), best.value))
    return results


def run(reviews: pd.DataFrame, expected_language: str, candidate_languages: list[str],
        min_confidence_to_discard: float, min_words_for_detection: int,
        max_non_latin_letter_fraction: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    reviews = reviews.copy()
    detectable = reviews["word_count"] >= min_words_for_detection
    reviews["detected_language"] = UNDETERMINED
    reviews["language_confidence"] = pd.Series(pd.NA, index=reviews.index, dtype="Float64")
    if detectable.any():
        detected = detect(reviews.loc[detectable, "review"].tolist(), candidate_languages)
        reviews.loc[detectable, "detected_language"] = [language for language, _ in detected]
        reviews.loc[detectable, "language_confidence"] = [confidence for _, confidence in detected]

    non_latin = reviews["review"].map(non_latin_letter_fraction) > max_non_latin_letter_fraction
    foreign = (
        detectable
        & (reviews["detected_language"] != expected_language)
        & (reviews["language_confidence"] >= min_confidence_to_discard).fillna(False)
        & ~non_latin
    )
    discarded = pd.concat([
        reviews[non_latin].assign(discard_reason=REASON_NON_LATIN_SCRIPT),
        reviews[foreign].assign(discard_reason=REASON_FOREIGN_LANGUAGE),
    ])
    return reviews[~non_latin & ~foreign], discarded
