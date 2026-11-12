"""Métricas de classificação.

O que faz:
    - report: acurácia, F1 macro, precisão, revocação e F1 por classe e matriz de
      confusão de um conjunto de previsões;
    - by_group: as mesmas métricas resumidas por grupo (ex.: por jogo), para
      detectar se o modelo vai bem só em alguns jogos.

O que espera:
    Rótulos verdadeiros e previstos (listas ou Series), a ordem das classes e,
    para by_group, o grupo de cada exemplo.

O que produz:
    Dicionários prontos para gravar em JSON.
"""

import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, precision_recall_fscore_support


def report(true_labels, predicted_labels, labels: list) -> dict:
    precision, recall, f1, support = precision_recall_fscore_support(
        true_labels, predicted_labels, labels=labels, zero_division=0)
    return {
        "examples": len(true_labels),
        "accuracy": round(float(accuracy_score(true_labels, predicted_labels)), 4),
        "f1_macro": round(float(f1_score(true_labels, predicted_labels, labels=labels, average="macro",
                                         zero_division=0)), 4),
        "per_class": {str(label): {"precision": round(float(p), 4), "recall": round(float(r), 4),
                                   "f1": round(float(f), 4), "support": int(s)}
                      for label, p, r, f, s in zip(labels, precision, recall, f1, support)},
        "confusion_matrix": {"labels": [str(label) for label in labels],
                             "rows_true_columns_predicted": confusion_matrix(
                                 true_labels, predicted_labels, labels=labels).tolist()},
    }


def by_group(true_labels, predicted_labels, groups, labels: list) -> list[dict]:
    frame = pd.DataFrame({"true": list(true_labels), "predicted": list(predicted_labels), "group": list(groups)})
    rows = []
    for group, part in frame.groupby("group", sort=True):
        result = report(part["true"], part["predicted"], labels)
        rows.append({"group": str(group), "examples": result["examples"], "accuracy": result["accuracy"],
                     "f1_macro": result["f1_macro"],
                     **{f"recall_{label}": result["per_class"][str(label)]["recall"] for label in labels}})
    return rows
