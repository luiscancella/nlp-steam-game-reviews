"""Fine-tuning de um BERT (BERTimbau) para aspectos: menção e polaridade.

O que faz:
    - menção: uma saída por aspecto (multirrótulo, sigmoide). Perda BCE com
      `pos_weight` por aspecto (negativos / positivos no treino, elevado a
      `loss_weight_power`), para que aspectos raros não sejam ignorados. Um aspecto
      é previsto quando a probabilidade passa do limiar dele: `mention_threshold`
      para todos, ou um limiar por aspecto escolhido na validação (choose_thresholds);
    - polaridade: o par (nome do aspecto, review) entra como duas sentenças e o
      modelo escolhe NEG, NEU ou POS. Perda com peso por classe (inverso da
      frequência, elevado a `loss_weight_power`), porque NEU é rara. Com potência 1
      os pesos são os inteiros; 0,5 usa a raiz (pesos suavizados); 0 desliga os pesos;
    - treina `epochs` épocas com AdamW e taxa com aquecimento e queda lineares, e
      volta ao estado da época com maior F1 macro na validação. O estado fica em
      memória: nada é gravado em disco;
    - dispositivo: GPU NVIDIA ("cuda") se houver, senão a GPU do Mac ("mps"), senão
      "cpu". Com `mixed_precision: true` e "cuda", treino e previsão rodam em
      bfloat16 (autocast) e a perda em float32; nos outros dispositivos a opção é
      ignorada e tudo roda em float32.
    A ordem dos exemplos é embaralhada com a seed. Não sabe de onde vêm os rótulos
    nem carrega o modelo: recebe modelo e tokenizer prontos.

O que espera:
    Modelo de classificação de sequência e tokenizer do Hugging Face, textos,
    rótulos, o dicionário `bertimbau` do configs/experiments.yaml, a seed e o
    dispositivo ("cuda", "mps" ou "cpu").

O que produz:
    fit_*: (modelo no melhor estado, histórico por época, melhor época).
    mention_probabilities: matriz de probabilidades (reviews × aspectos).
    choose_thresholds: um limiar por aspecto.
    predict_polarity: lista de polaridades.
"""

import contextlib
import math

import numpy as np
import torch
from sklearn.metrics import f1_score
from transformers import get_linear_schedule_with_warmup

POLARITIES = ["NEG", "NEU", "POS"]


def device_for() -> str:
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def uses_mixed_precision(settings: dict, device: str) -> bool:
    return bool(settings["mixed_precision"]) and device == "cuda"


def _autocast(settings: dict, device: str):
    if uses_mixed_precision(settings, device):
        return torch.autocast(device_type="cuda", dtype=torch.bfloat16)
    return contextlib.nullcontext()


def fit_mention(model, tokenizer, texts: list[str], labels: np.ndarray, validation_texts: list[str],
                validation_labels: np.ndarray, settings: dict, seed: int, device: str):
    labels = np.asarray(labels, dtype=bool)
    positives = labels.sum(axis=0)
    ratio = (len(labels) - positives) / np.maximum(positives, 1)
    pos_weight = torch.tensor(ratio ** settings["loss_weight_power"], dtype=torch.float32)
    loss_function = torch.nn.BCEWithLogitsLoss(pos_weight=pos_weight.to(device))
    targets = torch.tensor(labels, dtype=torch.float32)

    def score(logits):
        predicted = _sigmoid(logits) > settings["mention_threshold"]
        return f1_score(validation_labels, predicted, average="macro", zero_division=0)

    return _train(model, tokenizer, texts, None, targets, loss_function,
                  (validation_texts, None), score, settings, seed, device)


def mention_probabilities(model, tokenizer, texts: list[str], settings: dict, device: str) -> np.ndarray:
    return _sigmoid(_logits(model, tokenizer, texts, None, settings, device))


def choose_thresholds(probabilities: np.ndarray, labels: np.ndarray, candidates: list[float],
                      default: float) -> np.ndarray:
    """Por aspecto, o candidato de maior F1; empate fica com o mais próximo de `default`.
    Aspecto sem nenhuma menção nos rótulos fica com `default`."""
    labels = np.asarray(labels, dtype=bool)
    thresholds = np.full(labels.shape[1], default, dtype=float)
    for column in range(labels.shape[1]):
        if not labels[:, column].any():
            continue
        scores = [f1_score(labels[:, column], probabilities[:, column] > candidate, zero_division=0)
                  for candidate in candidates]
        best = max(scores)
        thresholds[column] = min((c for c, s in zip(candidates, scores) if s == best),
                                 key=lambda candidate: abs(candidate - default))
    return thresholds


def fit_polarity(model, tokenizer, aspect_names: list[str], texts: list[str], labels: list[str],
                 validation: tuple[list[str], list[str], list[str]], settings: dict, seed: int, device: str):
    indices = np.array([POLARITIES.index(label) for label in labels])
    counts = np.bincount(indices, minlength=len(POLARITIES))
    balanced = len(indices) / (len(POLARITIES) * np.maximum(counts, 1))
    weights = torch.tensor(balanced ** settings["loss_weight_power"], dtype=torch.float32)
    loss_function = torch.nn.CrossEntropyLoss(weight=weights.to(device))
    validation_names, validation_texts, validation_labels = validation

    def score(logits):
        predicted = [POLARITIES[index] for index in logits.argmax(axis=1)]
        return f1_score(validation_labels, predicted, average="macro", zero_division=0)

    return _train(model, tokenizer, aspect_names, texts, torch.tensor(indices), loss_function,
                  (validation_names, validation_texts), score, settings, seed, device)


def predict_polarity(model, tokenizer, aspect_names: list[str], texts: list[str], settings: dict,
                     device: str) -> list[str]:
    logits = _logits(model, tokenizer, aspect_names, texts, settings, device)
    return [POLARITIES[index] for index in logits.argmax(axis=1)]


def _sigmoid(logits: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-logits))


def _encode(tokenizer, first: list[str], second: list[str] | None, settings: dict):
    return tokenizer(first, second, truncation="only_second" if second is not None else True,
                     max_length=settings["max_length"], padding=True, return_tensors="pt")


def _logits(model, tokenizer, first: list[str], second: list[str] | None, settings: dict, device: str) -> np.ndarray:
    model.to(device).eval()
    outputs = []
    with torch.no_grad(), _autocast(settings, device):
        for start in range(0, len(first), settings["batch_size"] * 2):
            end = start + settings["batch_size"] * 2
            batch = _encode(tokenizer, first[start:end], second[start:end] if second is not None else None, settings)
            outputs.append(model(**batch.to(device)).logits.float().cpu().numpy())
    return np.concatenate(outputs) if outputs else np.zeros((0, model.config.num_labels))


def _train(model, tokenizer, first, second, targets, loss_function, validation_inputs, score, settings, seed, device):
    generator = torch.Generator().manual_seed(seed)
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=settings["learning_rate"])
    steps = settings["epochs"] * math.ceil(len(first) / settings["batch_size"])
    scheduler = get_linear_schedule_with_warmup(optimizer, int(steps * settings["warmup_share"]), steps)

    history, best = [], None
    for epoch in range(1, settings["epochs"] + 1):
        model.train()
        losses = []
        order = torch.randperm(len(first), generator=generator).tolist()
        for start in range(0, len(order), settings["batch_size"]):
            rows = order[start:start + settings["batch_size"]]
            batch = _encode(tokenizer, [first[i] for i in rows],
                            [second[i] for i in rows] if second is not None else None, settings)
            with _autocast(settings, device):
                logits = model(**batch.to(device)).logits
            loss = loss_function(logits.float(), targets[rows].to(device))
            loss.backward()
            optimizer.step()
            scheduler.step()
            optimizer.zero_grad()
            losses.append(loss.item())
        validation_score = float(score(_logits(model, tokenizer, *validation_inputs, settings, device)))
        history.append({"epoch": epoch, "train_loss": round(float(np.mean(losses)), 4),
                        "validation_f1_macro": round(validation_score, 4)})
        if best is None or validation_score > best[0]:
            best = (validation_score, epoch, {name: value.detach().cpu().clone()
                                              for name, value in model.state_dict().items()})
    model.load_state_dict(best[2])
    return model, history, best[1]
