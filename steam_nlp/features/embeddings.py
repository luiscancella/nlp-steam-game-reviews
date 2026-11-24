"""Embeddings de um encoder pré-treinado congelado (sem fine-tuning).

O que faz:
    Passa cada texto por um encoder do Hugging Face (por padrão o BERTimbau, o mesmo
    modelo e a mesma revisão do fine-tuning) sem ajustar nenhum peso e devolve um
    vetor por texto: a média dos vetores dos tokens (`pooling: mean`, ignorando o
    preenchimento) ou o vetor do token [CLS] (`pooling: cls`). Como o encoder não é
    treinado, os vetores não dependem dos rótulos: são calculados uma vez e servem de
    entrada fixa para vários classificadores.
    Serve também para encoders de sentença (treinados para que o vetor do texto inteiro
    seja útil, como o multilingual-e5): `prefix` é o texto que o modelo espera antes de
    cada entrada ("query: " no E5) e `safetensors: true` carrega os pesos nesse formato.
    Textos são truncados em `max_length` tokens. Para rodar mais rápido, os textos
    são processados em ordem de tamanho; a saída volta na ordem de entrada.
    Dispositivo: GPU NVIDIA ("cuda") se houver, senão a GPU do Mac ("mps"), senão "cpu".

O que espera:
    Lista de textos e o dicionário do conjunto de features (model, model_revision,
    max_length, batch_size, pooling e, opcionais, prefix e safetensors).

O que produz:
    Matriz float32 (textos × dimensão do encoder), na ordem dos textos.
"""

import numpy as np

POOLINGS = ("mean", "cls")


def run(texts: list[str], parameters: dict, device: str | None = None) -> np.ndarray:
    import torch
    from transformers import AutoModel, AutoTokenizer

    if parameters["pooling"] not in POOLINGS:
        raise ValueError(f"pooling deve ser um de {POOLINGS}")
    if device is None:
        device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(parameters["model"], revision=parameters["model_revision"])
    model = AutoModel.from_pretrained(parameters["model"], revision=parameters["model_revision"],
                                      use_safetensors=bool(parameters.get("safetensors"))).eval().to(device)
    texts = [parameters.get("prefix", "") + text for text in texts]

    order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
    vectors = np.zeros((len(texts), model.config.hidden_size), dtype=np.float32)
    with torch.no_grad():
        for start in range(0, len(order), parameters["batch_size"]):
            rows = order[start:start + parameters["batch_size"]]
            batch = tokenizer([texts[index] for index in rows], truncation=True, max_length=parameters["max_length"],
                              padding=True, return_tensors="pt").to(device)
            hidden = model(**batch).last_hidden_state
            vectors[rows] = pool(hidden, batch["attention_mask"], parameters["pooling"]).float().cpu().numpy()
    return vectors


def pool(hidden, attention_mask, pooling: str):
    """Um vetor por texto a partir dos vetores dos tokens (lote × tokens × dimensão)."""
    if pooling == "cls":
        return hidden[:, 0]
    mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
    return (hidden * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1)
