"""Polaridade de sentimento por um modelo pré-treinado fora do domínio.

O que faz:
    Aplica um classificador de sentimento já treinado em outro domínio (por
    padrão, tweets em português: pysentimiento/bertweet-pt-sentiment) às reviews e
    devolve a polaridade prevista e as probabilidades de cada classe. Não é
    ajustado às reviews de jogos, de propósito: o experimento de ironia mede quanto
    um modelo de outro domínio discorda do voted_up (PROJETO.md D017).
    O modelo é carregado numa revisão fixa (commit do Hugging Face), para que o
    resultado seja reproduzível. Textos são truncados em `max_length` tokens.

O que espera:
    Lista de textos, nome e revisão do modelo, max_length e tamanho do lote.

O que produz:
    Tabela com sentiment_label (negativa, neutra ou positiva) e
    score_negativa, score_neutra, score_positiva, na ordem dos textos.
"""

import numpy as np
import pandas as pd

LABEL_NAMES = {"NEG": "negativa", "NEU": "neutra", "POS": "positiva"}


def run(texts: list[str], model_name: str, revision: str, max_length: int, batch_size: int,
        device: str | None = None) -> pd.DataFrame:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    device = device or ("mps" if torch.backends.mps.is_available() else "cpu")
    tokenizer = AutoTokenizer.from_pretrained(model_name, revision=revision)
    model = AutoModelForSequenceClassification.from_pretrained(
        model_name, revision=revision, use_safetensors=True).eval().to(device)
    names = [LABEL_NAMES[model.config.id2label[index]] for index in range(model.config.num_labels)]

    probabilities = []
    with torch.no_grad():
        for start in range(0, len(texts), batch_size):
            batch = tokenizer(texts[start:start + batch_size], truncation=True, max_length=max_length,
                              padding=True, return_tensors="pt").to(device)
            probabilities.append(model(**batch).logits.softmax(dim=-1).cpu().numpy())
    probabilities = np.concatenate(probabilities) if probabilities else np.zeros((0, len(names)))

    table = pd.DataFrame(probabilities, columns=[f"score_{name}" for name in names])
    table.insert(0, "sentiment_label", [names[index] for index in probabilities.argmax(axis=1)])
    return table
