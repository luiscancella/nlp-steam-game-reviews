"""Treina o BERTimbau na prata do Qwen2.5-7B com o prompt vigente (3.000 reviews) e compara, no ouro,
com o BERTimbau treinado nas mesmas reviews rotuladas pelo Opus.

O que faz:
    Monta em data/estudos_llm/annotations uma cópia das etapas `prata` e `prata_extra` em que o único
    rótulo de LLM é o do Qwen medido por mede.py (qwen_prata_medido.jsonl), para o experimento
    `bertimbau` ler essa prata sem tocar nas pastas oficiais. Treina com a mesma configuração da
    rodada do Opus com 3.000 reviews (results/bertimbau/20261123-203218: pesos suavizados e limiar
    de menção escolhido na validação) e grava em results/llm_study/bertimbau/<AAAAMMDD-HHMMSS>/.
    Depois avalia as duas rodadas no ouro vigente, com o limiar escolhido e com o limiar fixo em 0,5
    (calculado das probabilidades gravadas), e grava a comparação em comparison.json na mesma pasta.

uso (da raiz do projeto): python scripts/estudos_llm/bertimbau_qwen.py
"""
import json
import logging
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from steam_nlp import cli
from steam_nlp.annotation import taxonomy
from steam_nlp.config import ANNOTATIONS_DATA_DIR, RESULTS_DIR
from steam_nlp.experiments import bertimbau as bertimbau_experiment
from steam_nlp.experiments.aspects import evaluate
from steam_nlp.storage import export as snapshots

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
DATA = Path("data/estudos_llm")
SNAPSHOT = "20261109-205719_v1"
STAGES = ["prata", "prata_extra"]
OPUS_RUN = RESULTS_DIR / "bertimbau" / "20261123-203218"
ASPECTS_RUN = RESULTS_DIR / "aspects" / "20261124-215317"      # rótulos do anotador (ouro vigente)
LABELS_NAME = "qwen2.5-7b_20261126-000000"

config, aspects_config = cli.load_config("experiments"), cli.load_config("aspects")
codes = list(aspects_config["aspects"])
columns = [f"aspect_{c}" for c in codes]

# ---------------------------------------------------------------- prata do Qwen fora das pastas oficiais
raw = pd.DataFrame(list({row["recommendationid"]: row for row in map(json.loads, filter(None, (
    DATA / "qwen_prata_medido.jsonl").read_text(encoding="utf-8").splitlines()))}.values())).set_index("recommendationid")
annotations_dir = DATA / "annotations"
for stage in STAGES:
    source, target = ANNOTATIONS_DATA_DIR / SNAPSHOT / stage, annotations_dir / SNAPSHOT / stage
    labels_dir = target / "llm" / LABELS_NAME
    if labels_dir.exists():
        continue
    target.mkdir(parents=True, exist_ok=True)
    for path in source.iterdir():
        if path.is_file():
            shutil.copy2(path, target / path.name)
    sample = snapshots.read_table(source, "sample").sort_values("order")
    labels = raw.loc[sample["recommendationid"]].reset_index()
    table = labels[["recommendationid", "irony"] + [c for c in labels.columns if c.startswith("aspect_")]]
    (target / "llm").mkdir(exist_ok=True)
    with snapshots.create_snapshot_dir(target / "llm", LABELS_NAME) as output_dir:
        snapshots.write_table(table, output_dir, "annotations")
        snapshots.write_manifest(output_dir, {"layer": "annotations", "stage": stage, "labeler": "llm",
                                              "llm": cli.load_config("annotation")["llm"],
                                              "source": "data/estudos_llm/qwen_prata_medido.jsonl",
                                              "errors": int(labels["error"].notna().sum())})

# ---------------------------------------------------------------- treino
opus_manifest = snapshots.read_manifest(OPUS_RUN)
config["silver_stages"] = STAGES
config["bertimbau"] = opus_manifest["bertimbau_config"]          # mesma configuração da rodada do Opus
assert config["seed"] == opus_manifest["seed"]
results_dir = RESULTS_DIR / "llm_study"
existing = snapshots.list_snapshots(results_dir / "bertimbau")
qwen_run = (results_dir / "bertimbau" / existing[-1] if existing else
            bertimbau_experiment.run(config, aspects_config, annotations_dir=annotations_dir, results_dir=results_dir))

# ---------------------------------------------------------------- comparação no ouro vigente
gold = pd.read_parquet(ASPECTS_RUN / "predictions.parquet").set_index("recommendationid")
human = gold[[f"human_{c}" for c in columns] + ["human_irony"]].rename(columns=lambda c: c[6:])


def summary(run_dir):
    predicted = taxonomy.merge_aspects(snapshots.read_table(run_dir, "predictions"), aspects_config
                                       ).set_index("recommendationid").loc[human.index]
    probabilities = snapshots.read_table(run_dir, "mention_probabilities").set_index("recommendationid").loc[human.index]
    metrics = snapshots.read_json(run_dir, "metrics")
    everything = evaluate(human, predicted, codes, polarity=True)
    y, p = human[columns].notna().values, predicted[columns].notna().values
    both = y & p
    fixed = pd.DataFrame(np.where(probabilities[[f"probability_{c}" for c in codes]].values > 0.5, "menciona", None),
                         index=human.index, columns=columns)
    fixed_result = evaluate(human, fixed, codes, polarity=False)
    return {"run": run_dir.relative_to(RESULTS_DIR).as_posix(), "silver_reviews": metrics["silver_reviews"],
            "fit_reviews": metrics["fit_reviews"], "mention_best_epoch": metrics["mention"]["best_epoch"],
            "polarity_best_epoch": metrics["polarity"]["best_epoch"],
            "mention_f1_macro_tuned_threshold": everything["mention_f1_macro"],
            "mention_f1_macro_fixed_threshold": fixed_result["mention_f1_macro"],
            "mention_precision": round(float(both.sum() / p.sum()), 4), "mention_recall": round(float(both.sum() / y.sum()), 4),
            "aspects_per_review": round(float(p.sum() / len(human)), 3),
            "aspects_per_review_fixed_threshold": round(float(fixed.notna().values.sum() / len(human)), 3),
            "polarity_accuracy": round(float((human[columns].values[both] == predicted[columns].values[both]).mean()), 4),
            "both_mentioned": int(both.sum()),
            "same_labels": round(float((human[columns].fillna("-").values == predicted[columns].fillna("-").values).all(axis=1).mean()), 4),
            "mention_f1_per_aspect_tuned": {row["aspect"]: row["mention_f1"] for row in everything["per_aspect"]},
            "mention_f1_per_aspect_fixed": {row["aspect"]: row["mention_f1"] for row in fixed_result["per_aspect"]}}


comparison = {"gold_reviews": len(human), "gold": ASPECTS_RUN.relative_to(RESULTS_DIR).as_posix(),
              "bertimbau_on_qwen_silver": summary(qwen_run), "bertimbau_on_opus_silver": summary(OPUS_RUN)}
(qwen_run / "comparison.json").write_text(json.dumps(comparison, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
for name, row in comparison.items():
    if isinstance(row, dict):
        print(name, json.dumps({k: v for k, v in row.items() if "per_aspect" not in k}, ensure_ascii=False))
print(pd.DataFrame({name: row["mention_f1_per_aspect_fixed"] for name, row in comparison.items() if isinstance(row, dict)}).to_string())
