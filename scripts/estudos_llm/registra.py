"""Calcula e grava os três estudos sobre o LLM em results/llm_study/<AAAAMMDD-HHMMSS>/.

O que faz, a partir das saídas de rotula.py, mede.py e fewshot.py em data/estudos_llm:
    1. rotulador × prompt: Qwen2.5-7B e Claude Opus 5.5, cada um com o prompt antigo e com o
       vigente, contra o ouro antes e depois da revisão (separa o ganho do modelo do ganho das
       regras e do ouro revisado);
    2. custo da rotulação: tokens, custo em preço de API, tempo, energia e falhas dos dois
       modelos no ouro (medidos); o Qwen medido em 3.000 reviews de prata e comparado, review a
       review, com o rótulo do Opus; e a estimativa do Opus para a prata de 12.000 (as rodadas
       originais não guardaram o uso);
    3. LLM que só lê a prata: os dois modelos classificando o ouro sem as regras do guia, com
       as 20 reviews da prata mais parecidas como exemplos, ao lado das outras abordagens.

uso (da raiz do projeto): python scripts/estudos_llm/registra.py
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score, f1_score

from steam_nlp import cli
from steam_nlp.annotation import taxonomy
from steam_nlp.config import ANNOTATIONS_DATA_DIR, RESULTS_DIR
from steam_nlp.experiments.aspects import evaluate
from steam_nlp.storage import export as snapshots

DATA = Path("data/estudos_llm")
SNAPSHOT = "20261109-205719_v1"
GOLD = ANNOTATIONS_DATA_DIR / SNAPSHOT / "ouro"
GOLD_IMPORTS = {"before_review": "imports/20261117-204350", "current": "imports/20261122-164224"}
OFFICIAL_LLM = {"qwen_old_prompt": "llm/qwen2.5-7b_20261110-231038", "opus_current_prompt": "llm/claude-opus-5-5_20261122-162418"}
SILVER_STAGES_MEASURED = ["prata", "prata_extra"]
ASPECTS_RUN = RESULTS_DIR / "aspects" / "20261124-215317"
# preço de API do Claude Opus 5.5 implícito no custo devolvido pelo `claude -p` (US$ por milhão de tokens)
PRICES = {"input": 4.0, "cache_write": 8.0, "cache_read": 0.2, "output": 20.0}
SILVER_REVIEWS = 12000

CONFIG = cli.load_config("aspects")
EXPERIMENTS = cli.load_config("experiments")
CODES = list(CONFIG["aspects"])
COLUMNS = [f"aspect_{c}" for c in CODES]


def r(value, digits=4):
    return None if value is None or pd.isna(value) else round(float(value), digits)


def read_lines(name):
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line]


def raw_labels(name):
    """Uma linha por review (a última gravada), com as colunas da resposta bruta."""
    return pd.DataFrame(list({row["recommendationid"]: row for row in read_lines(name)}.values()))


def merged(raw):
    keep = ["recommendationid", "irony"] + [c for c in raw.columns if c.startswith("aspect_")]
    return taxonomy.merge_aspects(raw[keep], CONFIG).set_index("recommendationid")


def official(path):
    return taxonomy.merge_aspects(pd.read_parquet(path / "annotations.parquet"), CONFIG).set_index("recommendationid")


def quality(human, predicted):
    """Menção, polaridade e ironia de um rotulador contra uma referência (mesmas reviews)."""
    predicted = predicted.reindex(human.index)
    y, p = human[COLUMNS].notna().values, predicted[COLUMNS].notna().values
    both = y & p
    equal = human[COLUMNS].values[both] == predicted[COLUMNS].values[both]
    human_irony = human["irony"].fillna(False).astype(bool)
    predicted_irony = predicted["irony"].fillna(False).astype(bool)
    return {"mention_f1_macro": r(np.mean([f1_score(y[:, i], p[:, i], zero_division=0) for i in range(len(CODES))])),
            "mention_kappa_mean": r(np.mean([cohen_kappa_score(y[:, i], p[:, i]) for i in range(len(CODES))])),
            "mention_precision": r(both.sum() / p.sum()), "mention_recall": r(both.sum() / y.sum()),
            "polarity_accuracy": r(equal.mean()), "both_mentioned": int(both.sum()),
            "aspects_per_review": r(p.sum() / len(human)),
            "same_aspect_set": r((y == p).all(axis=1).mean()),
            "same_labels": r((human[COLUMNS].fillna("-").values == predicted[COLUMNS].fillna("-").values).all(axis=1).mean()),
            "irony_kappa": r(cohen_kappa_score(human_irony, predicted_irony)),
            "irony_marked": int(predicted_irony.sum()), "irony_marked_by_both": int((human_irony & predicted_irony).sum())}


def reliability(raw):
    row = {"reviews": len(raw), "failed_reviews": int(raw["error"].notna().sum()),
           "retried_reviews": int((raw["attempts"] > 1).sum())}
    if "discarded_without_evidence" in raw:
        row["aspects_discarded_without_evidence"] = int(raw["discarded_without_evidence"].map(len).sum())
        row["reviews_with_discarded_aspects"] = int((raw["discarded_without_evidence"].map(len) > 0).sum())
    return row


def qwen_usage(prefix, with_gpu=True):
    usage = read_lines(f"{prefix}_uso.jsonl")
    row = {"calls": len(usage), "input_tokens": sum(u.get("input_tokens") or 0 for u in usage),
           "output_tokens": sum(u.get("output_tokens") or 0 for u in usage),
           "max_input_tokens_in_a_call": max(u.get("input_tokens") or 0 for u in usage),
           "responses_cut_at_token_limit": sum(u.get("done_reason") == "length" for u in usage),
           "call_seconds": r(sum(u["seconds"] for u in usage), 0)}
    if with_gpu:
        gpu = pd.read_csv(DATA / f"{prefix}_gpu.csv", header=None, names=["t", "watts", "util", "mem"])
        seconds = gpu["t"].max() - gpu["t"].min()
        row |= {"clock_seconds": int(seconds), "gpu_mean_watts": r(gpu["watts"].mean(), 1),
                "gpu_energy_wh": r(gpu["watts"].mean() * seconds / 3600, 1), "gpu_memory_mib": int(gpu["mem"].max())}
    return row


def opus_usage(name):
    usage = read_lines(name)
    ok = [u for u in usage if u.get("usage")]
    total = lambda key: sum(u["usage"][key] for u in ok)
    costs = pd.Series([u["total_cost_usd"] for u in ok])
    return {"calls": len(usage), "calls_with_error": len(usage) - len(ok) + sum(bool(u.get("is_error")) for u in ok),
            "input_tokens_uncached": total("input_tokens"), "cache_write_tokens": total("cache_creation_input_tokens"),
            "cache_read_tokens": total("cache_read_input_tokens"), "output_tokens": total("output_tokens"),
            "thinking_tokens": sum((u["usage"].get("output_tokens_details") or {}).get("thinking_tokens", 0) for u in ok),
            "api_cost_usd": r(costs.sum(), 2), "api_cost_usd_per_call_median": r(costs.median()),
            "api_cost_usd_per_call_p95": r(costs.quantile(0.95)), "call_seconds": r(sum(u["seconds"] for u in usage), 0)}


def table_of(raw):
    table = raw.drop(columns=["raw_response"], errors="ignore").copy()
    if "discarded_without_evidence" in table:
        table["discarded_without_evidence"] = table["discarded_without_evidence"].map(len)
    return table


gold = {name: official(GOLD / path) for name, path in GOLD_IMPORTS.items()}
tables, results = {}, {"gold_reviews": len(gold["current"]),
                       "human_aspects_per_review": {name: r(g[COLUMNS].notna().values.sum() / len(g)) for name, g in gold.items()}}

# ---------------------------------------------------------------- 1. rotulador × prompt
raws = {"qwen_current_prompt": raw_labels("qwen_novo.jsonl"), "opus_old_prompt": raw_labels("opus_antigo.jsonl")}
cells = {"qwen_old_prompt": (official(GOLD / OFFICIAL_LLM["qwen_old_prompt"]), 0),
         "qwen_current_prompt": (merged(raws["qwen_current_prompt"]), int(raws["qwen_current_prompt"]["error"].notna().sum())),
         "opus_old_prompt": (merged(raws["opus_old_prompt"]), int(raws["opus_old_prompt"]["error"].notna().sum())),
         "opus_current_prompt": (official(GOLD / OFFICIAL_LLM["opus_current_prompt"]), 0)}
results["labeler_by_prompt"] = {
    cell: {"failed_reviews": failed, **{f"gold_{name}": quality(human, labels) for name, human in gold.items()},
           "mention_f1_per_aspect_gold_current": {
               c: r(f1_score(gold["current"][f"aspect_{c}"].notna(),
                             labels.reindex(gold["current"].index)[f"aspect_{c}"].notna(), zero_division=0)) for c in CODES}}
    for cell, (labels, failed) in cells.items()}
for name, raw in raws.items():
    tables[f"labels_gold_{name}"] = table_of(raw)

# ---------------------------------------------------------------- 2. custo da rotulação
qwen_gold, opus_gold = raw_labels("qwen_medido.jsonl"), raw_labels("opus_medido.jsonl")
tables["labels_gold_qwen_measured"], tables["labels_gold_opus_measured"] = table_of(qwen_gold), table_of(opus_gold)
first, second = cells["opus_current_prompt"][0], merged(opus_gold).reindex(cells["opus_current_prompt"][0].index)
same = first[COLUMNS].fillna("-").values == second[COLUMNS].fillna("-").values
cost = {"gold": {
    "qwen": {**reliability(qwen_gold), **qwen_usage("qwen"),
             **{f"gold_{name}": quality(human, merged(qwen_gold)) for name, human in gold.items()}},
    "opus": {**reliability(opus_gold), **opus_usage("opus_uso.jsonl"),
             **{f"gold_{name}": quality(human, merged(opus_gold)) for name, human in gold.items()}},
    "opus_two_runs_same_prompt": {"same_markings": r(same.mean()), "identical_reviews": r(same.all(axis=1).mean())}}}

qwen_silver = raw_labels("qwen_prata_medido.jsonl")
tables["labels_silver_qwen_measured"] = table_of(qwen_silver)
opus_silver_dirs = {stage: sorted(p for p in (ANNOTATIONS_DATA_DIR / SNAPSHOT / stage / "llm").glob("claude-opus-5-5_*") if p.is_dir())[-1]
                    for stage in EXPERIMENTS["silver_stages"]}
opus_silver = pd.concat([official(opus_silver_dirs[stage]) for stage in SILVER_STAGES_MEASURED])
qwen_silver_labels = merged(qwen_silver)
failed = set(qwen_silver.loc[qwen_silver["error"].notna(), "recommendationid"])
answered = [i for i in opus_silver.index if i not in failed]
errors = qwen_silver["error"].dropna()
cost["silver_qwen_measured"] = {
    "stages": SILVER_STAGES_MEASURED, **reliability(qwen_silver), **qwen_usage("qwen_prata"),
    "failures_invalid_json": int(errors.str.startswith("resposta não é JSON").sum()),
    "failures_server_error": int(errors.str.startswith("erro do servidor").sum()),
    "opus_aspects_per_review_in_failed_reviews": r(opus_silver.loc[list(failed), COLUMNS].notna().values.sum() / len(failed), 2),
    "agreement_with_opus_all": quality(opus_silver, qwen_silver_labels),
    "agreement_with_opus_answered": quality(opus_silver.loc[answered], qwen_silver_labels),
    "opus_aspects_per_review": r(opus_silver[COLUMNS].notna().values.sum() / len(opus_silver)),
    "per_aspect": {c: {"opus_mentions": int(opus_silver[f"aspect_{c}"].notna().sum()),
                       "qwen_mentions": int(qwen_silver_labels[f"aspect_{c}"].notna().sum()),
                       "mention_f1": r(f1_score(opus_silver[f"aspect_{c}"].notna(),
                                                qwen_silver_labels.reindex(opus_silver.index)[f"aspect_{c}"].notna()))}
                   for c in CODES}}

# Estimativa do Opus na prata de 12.000: o uso por chamada vem da rodada medida no ouro. O registro de uso
# não tem o id da review; como não houve nova tentativa (uma chamada por review), os tokens gravados em
# cache são pareados com o tamanho da review pela ordem (a maior chamada com a maior review). Supõe que
# todas as chamadas da prata leem o prompt de sistema do cache (no ouro, 498 de 500).
usage = [u for u in read_lines("opus_uso.jsonl") if u.get("usage")]
gold_sample = pd.read_parquet(GOLD / "sample.parquet").set_index("recommendationid")
# As primeiras chamadas, com o cache frio, gravam também o prompt de sistema; essa parte é descontada.
cache_read = np.mean([u["usage"]["cache_read_input_tokens"] for u in usage if u["usage"]["cache_read_input_tokens"]])
write = np.sort([u["usage"]["cache_creation_input_tokens"] - (0 if u["usage"]["cache_read_input_tokens"] else cache_read)
                 for u in usage])
chars = np.sort(gold_sample["review"].str.len().to_numpy())
slope, intercept = np.polyfit(chars, write, 1)
thinking = np.mean([(u["usage"].get("output_tokens_details") or {}).get("thinking_tokens", 0) for u in usage])
visible = sum(u["usage"]["output_tokens"] for u in usage) - thinking * len(usage)
tokens_per_response_char = visible / opus_gold["raw_response"].str.len().sum()
uncached = np.mean([u["usage"]["input_tokens"] for u in usage])


def opus_estimate(review_chars, response_chars, reviews):
    tokens = {"cache_write": intercept * reviews + slope * review_chars, "cache_read": cache_read * reviews,
              "input": uncached * reviews, "output": tokens_per_response_char * response_chars + thinking * reviews}
    cost_usd = sum(tokens[key] * PRICES[key] for key in tokens) / 1e6
    return {"reviews": reviews, **{f"{key}_tokens": int(round(value)) for key, value in tokens.items()},
            "thinking_tokens_in_output": int(round(thinking * reviews)), "total_tokens": int(round(sum(tokens.values()))),
            "api_cost_usd": r(cost_usd, 2), "api_cost_usd_per_review": r(cost_usd / reviews)}


def silver_sizes(stages):
    review_chars = sum(pd.read_parquet(ANNOTATIONS_DATA_DIR / SNAPSHOT / stage / "sample.parquet")["review"].str.len().sum()
                       for stage in stages)
    response_chars, reviews, failures = 0, 0, 0
    for stage in stages:
        for line in (opus_silver_dirs[stage] / "responses.jsonl").read_text(encoding="utf-8").splitlines():
            if line:
                row = json.loads(line)
                reviews += 1
                failures += row.get("error") is not None
                response_chars += len(row.get("raw_response") or "")
    return int(review_chars), response_chars, reviews, failures


all_sizes, first_sizes = silver_sizes(EXPERIMENTS["silver_stages"]), silver_sizes(SILVER_STAGES_MEASURED)
cost["silver_opus_estimate"] = {
    "method": {"cache_write_tokens_per_call": {"intercept": r(intercept, 1), "per_review_char": r(slope),
                                               "correlation": r(np.corrcoef(chars, write)[0, 1])},
               "visible_output_tokens_per_response_char": r(tokens_per_response_char),
               "thinking_tokens_per_review": r(thinking, 1), "cache_read_tokens_per_call": r(cache_read, 0),
               "prices_usd_per_million_tokens": PRICES},
    "check_on_gold": {**opus_estimate(int(chars.sum()), int(opus_gold["raw_response"].str.len().sum()), len(usage)),
                      "measured_api_cost_usd": cost["gold"]["opus"]["api_cost_usd"]},
    "silver_12000": {**opus_estimate(*all_sizes[:3]), "failed_reviews_in_original_runs": all_sizes[3]},
    "silver_3000": opus_estimate(*first_sizes[:3]),
    "labels": {stage: path.name for stage, path in opus_silver_dirs.items()}}
qwen_measured = cost["silver_qwen_measured"]
scale = SILVER_REVIEWS / qwen_measured["reviews"]
cost["silver_qwen_extrapolated_12000"] = {
    "failed_reviews": int(round(qwen_measured["failed_reviews"] * scale)),
    "input_tokens": int(qwen_measured["input_tokens"] * scale), "output_tokens": int(qwen_measured["output_tokens"] * scale),
    "clock_hours": r(qwen_measured["clock_seconds"] * scale / 3600, 1),
    "gpu_energy_kwh": r(qwen_measured["gpu_energy_wh"] * scale / 1000, 2)}
results["labeling_cost"] = cost

# ---------------------------------------------------------------- 3. LLM que só lê a prata
predictions = pd.read_parquet(ASPECTS_RUN / "predictions.parquet").set_index("recommendationid")
human = predictions[[f"human_{c}" for c in COLUMNS] + ["human_irony"]].rename(columns=lambda c: c[6:])
irony = human["irony"].fillna(False).astype(bool)
approaches = {name: predictions[[f"{name}_{c}" for c in COLUMNS]].rename(columns=lambda c, n=name: c[len(n) + 1:])
              for name in ("keywords", "tfidf_silver", "e5_logistic_regression", "bertimbau_silver")}
approaches["opus_with_guide_rules"] = cells["opus_current_prompt"][0].reindex(human.index)
approaches["qwen_with_guide_rules"] = merged(qwen_gold).reindex(human.index)
fewshot_raw = {name: raw_labels(f"fewshot_{name}_rotulos.jsonl") for name in ("qwen", "opus")}
for name, raw in fewshot_raw.items():
    approaches[f"{name}_silver_examples_only"] = merged(raw).reindex(human.index)
    tables[f"labels_gold_{name}_silver_examples_only"] = table_of(raw)
fair = {"examples_per_review": 20, "example_retrieval": "e5_embeddings, cosseno, entre as 12.000 reviews da prata",
        "silver_labels": {stage: path.name for stage, path in opus_silver_dirs.items()},
        "compared_with": ASPECTS_RUN.relative_to(RESULTS_DIR).as_posix(), "approaches": {}}
for name, predicted in approaches.items():
    polarity = name != "keywords"
    everything = evaluate(human, predicted, CODES, polarity)
    y, p = human[COLUMNS].notna().values, predicted[COLUMNS].notna().values
    both = y & p
    row = {"mention_f1_macro": everything["mention_f1_macro"],
           "mention_f1_macro_irony_reviews": evaluate(human[irony], predicted[irony], CODES, False)["mention_f1_macro"],
           "mention_f1_macro_non_irony_reviews": evaluate(human[~irony], predicted[~irony], CODES, False)["mention_f1_macro"],
           "mention_precision": r(both.sum() / p.sum()), "mention_recall": r(both.sum() / y.sum()),
           "aspects_per_review": r(p.sum() / len(human)),
           "mention_f1_per_aspect": {row["aspect"]: row["mention_f1"] for row in everything["per_aspect"]}}
    if polarity:
        ironic = both & irony.values[:, None]
        row |= {"polarity_accuracy": r((human[COLUMNS].values[both] == predicted[COLUMNS].values[both]).mean()),
                "both_mentioned": int(both.sum()),
                "polarity_accuracy_irony_reviews": r((human[COLUMNS].values[ironic] == predicted[COLUMNS].values[ironic]).mean()),
                "both_mentioned_irony_reviews": int(ironic.sum()),
                "same_aspect_set": r((y == p).all(axis=1).mean()),
                "same_labels": r((human[COLUMNS].fillna("-").values == predicted[COLUMNS].fillna("-").values).all(axis=1).mean())}
    if "irony" in predicted:
        row["irony_kappa"] = r(cohen_kappa_score(irony, predicted["irony"].fillna(False).astype(bool)))
    fair["approaches"][name] = row
fair["usage"] = {"qwen": {**reliability(fewshot_raw["qwen"]), **qwen_usage("fewshot_qwen", with_gpu=False)},
                 "opus": {**reliability(fewshot_raw["opus"]), **opus_usage("fewshot_opus_uso.jsonl")}}
results["silver_only_classification"] = fair

timestamp = datetime.now(timezone.utc).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
with snapshots.create_snapshot_dir(RESULTS_DIR / "llm_study", timestamp) as output_dir:
    snapshots.write_json(results, output_dir, "metrics")
    for name, table in tables.items():
        snapshots.write_table(table, output_dir, name)
    for name in ("qwen_novo.prompt.txt", "opus_antigo.prompt.txt"):   # prompts de sistema, sem texto de review
        (output_dir / name).write_text((DATA / name).read_text(encoding="utf-8"), encoding="utf-8")
    snapshots.write_manifest(output_dir, {
        "experiment": "llm_study", "scripts": "scripts/estudos_llm",
        "input": {"gold": {name: f"{SNAPSHOT}/ouro/{path}" for name, path in GOLD_IMPORTS.items()},
                  "official_llm_labels": {name: f"{SNAPSHOT}/ouro/{path}" for name, path in OFFICIAL_LLM.items()},
                  "silver": {stage: f"{SNAPSHOT}/{stage}/llm/{path.name}" for stage, path in opus_silver_dirs.items()},
                  "aspects_run": ASPECTS_RUN.relative_to(RESULTS_DIR).as_posix(),
                  "study_files": {path.name: snapshots.describe_file(path) for path in sorted(DATA.iterdir()) if path.is_file()}},
        "models": {"qwen": cli.load_config("annotation")["llm"], "opus": cli.load_config("annotation")["claude_code"]},
        "aspects_version": CONFIG["version"]})
print(RESULTS_DIR / "llm_study" / timestamp)
