"""Limpeza do texto das reviews.

O que faz:
    Aplica ao texto, nesta ordem:
      1. NFKC: "fontes" Unicode (𝐎 𝐦𝐞𝐥𝐡𝐨𝐫), letras fullwidth (ＡＢＣ) e sobrescritos
         viram caracteres comuns;
      2. quebras de linha \\r\\n e \\r viram \\n;
      3. remoção de caracteres invisíveis e de controle (espaço de largura zero,
         marcas de direção, BOM). O \\u200d (ZWJ) é mantido porque compõe emojis
         (❤️‍🩹), e emoji carrega polaridade;
      4. remoção da marcação BBCode da Steam ([h1], [b], [url=...]), mantendo o
         texto entre as tags;
      5. remoção de URLs;
      6. remoção de caracteres de arte: blocos (░▓█), box-drawing (╔═╗), braille
         (⠀⣿) e formas geométricas (■◆); o texto ao redor da arte é mantido;
      7. espaços e tabulações repetidos viram um espaço, linhas são aparadas e
         linhas em branco repetidas viram uma quebra.

    Não faz, de propósito (PROJETO.md D005):
      - não converte para minúsculas: o modelo principal (BERTimbau) é *cased* e
        caixa alta é sinal de intensidade e ironia; o TF-IDF converte sozinho;
      - não normaliza alongamento ("muitoooo"), sinal de ironia;
      - não remove emoji, pontuação nem palavrão;
      - não remove HTML: reviews da Steam não trazem HTML (na base antiga, os
        174 casos de "<...>" eram títulos de checklist como ----<Gameplay>----);
      - não faz stemming, lematização nem remoção de stopwords.

O que espera:
    Tabela de reviews com a coluna `review_raw` (texto original).

O que produz:
    A mesma tabela com `review` (texto limpo) e `word_count` (palavras do texto
    limpo). `review_raw` fica intacto.
"""

import re
import unicodedata

import pandas as pd

RE_INVISIBLE = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f​‎‏⁠﻿]")
RE_BBCODE = re.compile(
    r"\[/?(?:h[1-3]|b|i|u|s|strike|spoiler|noparse|hr|url|list|olist|\*|quote|code|table|tr|th|td|img|p|previewyoutube)"
    r"(?:=[^\]]*)?\]",
    re.IGNORECASE,
)
RE_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
RE_ART = re.compile("[─-▟⠀-⣿■-◿]")
RE_REPEATED_SPACES = re.compile(r"[ \t\f\v]+")
RE_REPEATED_BLANK_LINES = re.compile(r"\n\s*\n+")


def clean_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = RE_INVISIBLE.sub("", text)
    text = RE_BBCODE.sub(" ", text)
    text = RE_URL.sub(" ", text)
    text = RE_ART.sub(" ", text)
    text = RE_REPEATED_SPACES.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = RE_REPEATED_BLANK_LINES.sub("\n", text)
    return text.strip()


def count_words(text: str) -> int:
    return len(text.split())


def run(reviews: pd.DataFrame) -> pd.DataFrame:
    cleaned = reviews.copy()
    # Funções Python em vez de .str: com pandas 3 o regex de .str roda em RE2,
    # onde \w é só ASCII (bug observado no projeto antigo, D003).
    cleaned["review"] = cleaned["review_raw"].map(clean_text)
    cleaned["word_count"] = cleaned["review"].map(count_words).astype("int64")
    return cleaned


def describe_changes(reviews: pd.DataFrame) -> dict:
    """Quantas reviews cada tipo de limpeza afetou (para o relatório)."""
    raw = reviews["review_raw"]
    return {
        "text_changed": int((reviews["review"] != raw.str.strip()).sum()),
        "had_bbcode": int(raw.map(lambda text: RE_BBCODE.search(text) is not None).sum()),
        "had_url": int(raw.map(lambda text: RE_URL.search(text) is not None).sum()),
        "had_art_characters": int(raw.map(lambda text: RE_ART.search(text) is not None).sum()),
        "had_invisible_characters": int(raw.map(lambda text: RE_INVISIBLE.search(text) is not None).sum()),
    }
