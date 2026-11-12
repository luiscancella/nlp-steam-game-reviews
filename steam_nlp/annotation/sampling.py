"""Seleção das amostras de anotação.

O que faz:
    Monta uma amostra de reviews para anotar, em duas partes (PROJETO.md D015):
      1. cota: uma fração (`quota_share`) dividida igualmente entre categorias de
         temas raros, encontradas pelas palavras-chave do configs/aspects.yaml
         (ex.: LOCALIZACAO), e, se configurado, reviews com votos de "engraçada"
         (exemplos de linguagem não literal). O que faltar numa categoria vai para
         o sorteio;
      2. sorteio: o restante, proporcional a jogo × voted_up entre as reviews que
         sobraram.
    Reviews com mais de `max_words` palavras ficam de fora. A amostra final é
    embaralhada, para que as categorias da cota não apareçam em blocos.
    `select_subset` sorteia parte de uma amostra (reanotação cega).

    As palavras-chave só escolhem candidatos: não são rótulos. O voted_up e os
    votos de "engraçada" são usados na seleção, mas não vão para a amostra, para a
    anotação ficar cega.

O que espera:
    Reviews processadas de uma parte da divisão (recommendationid, appid,
    game_name, review, word_count, voted_up, votes_funny), o dicionário de
    aspectos do configs/aspects.yaml e os parâmetros do configs/annotation.yaml.

O que produz:
    (amostra, estratos): a amostra com recommendationid, appid, game_name,
    review, stratum e order; e, por estrato, quantas reviews foram escolhidas e
    quantas estavam disponíveis (para corrigir o desvio da cota ao estimar a
    frequência de aspectos).
"""

import re
import unicodedata

import numpy as np
import pandas as pd

RANDOM_STRATUM = "aleatoria"
FUNNY_STRATUM = "cota_votos_engracada"
SAMPLE_COLUMNS = ["recommendationid", "appid", "game_name", "review", "stratum", "order"]


def normalize_text(text: str) -> str:
    """Minúsculas, sem acento, pontuação vira espaço; com espaço nas pontas para casar início de palavra."""
    text = "".join(c for c in unicodedata.normalize("NFKD", str(text).lower()) if not unicodedata.combining(c))
    return " " + re.sub(r"[^\w ]", " ", text) + " "


def keyword_matches(texts: pd.Series, keywords: list[str]) -> pd.Series:
    """True para os textos com alguma palavra-chave (prefixo no início de palavra)."""
    pattern = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, keywords)) + ")")
    return texts.map(lambda text: pattern.search(normalize_text(text)) is not None)


def proportional_allocation(sizes: pd.Series, total: int) -> pd.Series:
    """Divide `total` entre os grupos na proporção dos tamanhos (maiores restos), sem passar do tamanho de cada um."""
    if total > sizes.sum():
        raise ValueError(f"não há reviews suficientes: pedidas {total}, disponíveis {sizes.sum()}")
    exact = sizes / sizes.sum() * total
    allocation = np.floor(exact).astype(int)
    for group in (exact - allocation).sort_values(ascending=False, kind="stable").index:
        if allocation.sum() == total:
            break
        if allocation[group] < sizes[group]:
            allocation[group] += 1
    return allocation


def select(reviews: pd.DataFrame, aspects: dict, size: int, quota_share: float, quota_aspects: list[str],
           quota_funny_votes: bool, max_words: int, seed: int) -> tuple[pd.DataFrame, list[dict]]:
    unknown = [code for code in quota_aspects if code not in aspects]
    if unknown:
        raise ValueError(f"aspectos da cota fora de configs/aspects.yaml: {unknown}")
    pool = reviews[reviews["word_count"] <= max_words].reset_index(drop=True)
    if len(pool) < size:
        raise ValueError(f"só {len(pool)} reviews com até {max_words} palavras para uma amostra de {size}")
    generator = np.random.default_rng(seed)

    categories = {f"cota_{code}": keyword_matches(pool["review"], aspects[code]["keywords"]) for code in quota_aspects}
    if quota_funny_votes:
        categories[FUNNY_STRATUM] = pool["votes_funny"].astype(float) >= 1
    quota_total = round(size * quota_share) if categories else 0
    base, extra = divmod(quota_total, max(len(categories), 1))
    per_category = {name: base + (1 if position < extra else 0) for position, name in enumerate(categories)}

    stratum = pd.Series(pd.NA, index=pool.index, dtype="string")
    strata = []
    for name, mask in categories.items():
        candidates = pool.index[mask & stratum.isna()]
        chosen = generator.choice(candidates, size=min(int(per_category[name]), len(candidates)), replace=False)
        stratum[chosen] = name
        strata.append({"stratum": name, "selected": len(chosen), "available": int(mask.sum())})

    remaining = pool[stratum.isna()]
    groups = remaining.groupby([remaining["game_name"], remaining["voted_up"].astype(bool)])
    allocation = proportional_allocation(groups.size(), size - int(stratum.notna().sum()))
    for key, rows in groups:
        if allocation[key]:
            stratum[generator.choice(rows.index, size=int(allocation[key]), replace=False)] = RANDOM_STRATUM
    strata.append({"stratum": RANDOM_STRATUM, "selected": int(allocation.sum()), "available": len(remaining)})

    sample = pool[stratum.notna()].assign(stratum=stratum[stratum.notna()].astype(str))
    sample = sample.iloc[generator.permutation(len(sample))].reset_index(drop=True)
    sample["order"] = np.arange(1, len(sample) + 1)
    return sample[SAMPLE_COLUMNS], strata


def select_subset(sample: pd.DataFrame, size: int, seed: int) -> pd.DataFrame:
    """Sorteia `size` reviews de uma amostra, em ordem nova (reanotação cega)."""
    if size > len(sample):
        raise ValueError(f"a amostra de origem tem {len(sample)} reviews; pedidas {size}")
    subset = sample.sample(n=size, random_state=seed).reset_index(drop=True)
    subset["order"] = np.arange(1, len(subset) + 1)
    return subset[SAMPLE_COLUMNS]
