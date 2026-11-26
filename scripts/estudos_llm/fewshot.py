"""LLM como classificador que só lê a prata: sem as regras do guia nem a descrição dos aspectos.

Para cada review do ouro, o prompt traz as K reviews da prata mais parecidas (cosseno dos
embeddings E5 já gravados), com o rótulo da prata, e pede o rótulo da review nova. O modelo
recebe só os códigos dos aspectos e das polaridades (o mesmo que os classificadores recebem).

uso: fewshot.py <qwen|opus> [limite]
Saídas em data/estudos_llm: fewshot_<nome>_rotulos.jsonl, fewshot_<nome>_uso.jsonl, fewshot_<nome>_prompt_exemplo.txt
"""
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from steam_nlp import cli
from steam_nlp.annotation import taxonomy
from steam_nlp.annotation import workflow as annotation_workflow
from steam_nlp.config import ANNOTATIONS_DATA_DIR, FEATURES_DATA_DIR, PROCESSED_DATA_DIR
from steam_nlp.experiments import feature_sets

HERE = Path("data/estudos_llm")
K = 20
NUM_CTX = 16384
POLARITIES = ("POS", "NEG", "NEU")
name = sys.argv[1]
limit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
annotation, aspects_config, experiments = (cli.load_config(n) for n in ("annotation", "aspects", "experiments"))

silver, silver_dirs = annotation_workflow.silver_labels(experiments["silver_stages"], None, PROCESSED_DATA_DIR,
                                                        ANNOTATIONS_DATA_DIR)
silver = taxonomy.merge_aspects(silver, aspects_config)
silver = silver[silver["irony"].notna()].set_index("recommendationid")
CODES = [c[7:] for c in silver.columns if c.startswith("aspect_")]
snapshot = silver_dirs[0].parents[2].name
texts = pd.concat([pd.read_parquet(ANNOTATIONS_DATA_DIR / snapshot / stage / "sample.parquet")
                   for stage in experiments["silver_stages"]]).set_index("recommendationid")["review"]
gold = pd.read_parquet(ANNOTATIONS_DATA_DIR / snapshot / "ouro" / "sample.parquet").sort_values("order")

feature_dir = FEATURES_DATA_DIR / snapshot / "e5_embeddings"
train_matrix, train_ids, _ = feature_sets.load(feature_dir, "train")
test_matrix, test_ids, _ = feature_sets.load(feature_dir, "test")
train_rows, test_rows = pd.Series(range(len(train_ids)), index=train_ids), pd.Series(range(len(test_ids)), index=test_ids)
silver_vectors = np.asarray(train_matrix[train_rows.loc[silver.index].to_numpy()], dtype=np.float32)
gold_vectors = np.asarray(test_matrix[test_rows.loc[gold["recommendationid"]].to_numpy()], dtype=np.float32)
silver_vectors /= np.linalg.norm(silver_vectors, axis=1, keepdims=True)
gold_vectors /= np.linalg.norm(gold_vectors, axis=1, keepdims=True)
# os K mais parecidos, do menos para o mais parecido (o mais parecido fica junto da review nova)
neighbours = np.argsort(-(gold_vectors @ silver_vectors.T), axis=1)[:, :K][:, ::-1]

SYSTEM = (f"Você classifica reviews de jogos da Steam escritas em português do Brasil. Para cada review, liste os "
          f"aspectos mencionados (códigos: {', '.join(CODES)}), a polaridade de cada um ({', '.join(POLARITIES)}) e se a "
          f"review é irônica. Aprenda o critério apenas pelos exemplos já classificados. Responda só com JSON no formato "
          f"dos exemplos.")
SCHEMA = {"type": "object",
          "properties": {"aspectos": {"type": "array", "items": {
              "type": "object",
              "properties": {"codigo": {"type": "string", "enum": CODES},
                             "polaridade": {"type": "string", "enum": list(POLARITIES)}},
              "required": ["codigo", "polaridade"]}},
              "ironia": {"type": "boolean"}},
          "required": ["aspectos", "ironia"]}


def question(review):
    return f'Review:\n"""\n{review}\n"""'


def answer(row):
    return json.dumps({"aspectos": [{"codigo": c, "polaridade": row[f"aspect_{c}"]} for c in CODES
                                    if row[f"aspect_{c}"] is not None and not pd.isna(row[f"aspect_{c}"])],
                       "ironia": bool(row["irony"])}, ensure_ascii=False)


def examples_for(position):
    ids = silver.index[neighbours[position]]
    return [(question(texts.loc[i]), answer(silver.loc[i])) for i in ids]


usage_path = HERE / f"fewshot_{name}_uso.jsonl"
lock = threading.Lock()


def record(row):
    with lock, usage_path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(row, ensure_ascii=False) + "\n")


class Failure(Exception):
    pass


class Stopped(RuntimeError):
    pass


def ask_qwen(examples, review, rid):
    settings = annotation["llm"]
    messages = [{"role": "system", "content": SYSTEM}]
    for q, a in examples:
        messages += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    messages.append({"role": "user", "content": question(review)})
    started = time.monotonic()
    try:
        response = requests.post(f"{settings['url']}/api/chat", timeout=settings["timeout_seconds"], json={
            "model": settings["model"], "messages": messages, "format": SCHEMA, "stream": False, "keep_alive": "30m",
            "options": {"temperature": settings["temperature"], "seed": settings["seed"],
                        "num_predict": settings["max_response_tokens"], "num_ctx": NUM_CTX}})
        response.raise_for_status()
    except (requests.Timeout, requests.HTTPError) as error:
        record({"recommendationid": rid, "seconds": time.monotonic() - started, "error": str(error)[:200]})
        raise Failure(str(error)[:200]) from error
    body = response.json()
    record({"recommendationid": rid, "seconds": time.monotonic() - started, "input_tokens": body.get("prompt_eval_count"),
            "output_tokens": body.get("eval_count"), "done_reason": body.get("done_reason")})
    return body["message"]["content"]


def ask_opus(examples, review, rid):
    settings = annotation["claude_code"]
    rendered = "\n\n".join(f"{q}\nResposta: {a}" for q, a in examples)
    prompt = f"# Exemplos já classificados\n\n{rendered}\n\n# Review a classificar\n\n{question(review)}"
    command = ["claude", "-p", "--safe-mode", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
               "--model", settings["model"], "--effort", settings["effort"], "--output-format", "json",
               "--system-prompt", SYSTEM, "--json-schema", json.dumps(SCHEMA, ensure_ascii=False)]
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as empty_dir:
        try:
            finished = subprocess.run(command, input=prompt, cwd=empty_dir, capture_output=True, text=True,
                                      encoding="utf-8", timeout=settings["timeout_seconds"])
        except subprocess.TimeoutExpired as timeout:
            record({"recommendationid": rid, "seconds": time.monotonic() - started, "timeout": True})
            raise Failure("tempo esgotado") from timeout
    try:
        result = json.loads(finished.stdout)
    except json.JSONDecodeError as error:
        record({"recommendationid": rid, "seconds": time.monotonic() - started, "invalid_output": True})
        raise Failure(f"saída do claude não é JSON: {(finished.stderr or finished.stdout)[:200]}") from error
    record({"recommendationid": rid, "seconds": time.monotonic() - started, "usage": result.get("usage"),
            "total_cost_usd": result.get("total_cost_usd"), "is_error": result.get("is_error")})
    if result.get("is_error"):
        message = str(result.get("result", ""))[:200]
        if result.get("api_error_status") == 429 or "limit" in message.lower():
            raise Stopped(f"limite de uso do Claude: {message}")
        raise Failure(f"erro do claude: {message}")
    if result.get("structured_output") is None:
        raise Failure(f"resposta sem saída estruturada: {str(result.get('result', ''))[:200]}")
    return json.dumps(result["structured_output"], ensure_ascii=False)


def parse(text):
    try:
        reply = json.loads(text)
    except json.JSONDecodeError as error:
        raise Failure(f"resposta não é JSON: {error}") from error
    if not isinstance(reply, dict) or not isinstance(reply.get("aspectos"), list) or not isinstance(reply.get("ironia"), bool):
        raise Failure("resposta sem 'aspectos' ou 'ironia'")
    labels = {}
    for item in reply["aspectos"]:
        if not isinstance(item, dict) or item.get("codigo") not in CODES or item.get("polaridade") not in POLARITIES:
            raise Failure(f"item inválido: {item}")
        labels.setdefault(item["codigo"], item["polaridade"])
    return {"irony": reply["ironia"], **{f"aspect_{c}": labels.get(c) for c in CODES}}


def label(position, rid, review, ask, max_attempts):
    examples, error, raw = examples_for(position), None, None
    for attempt in range(1, max_attempts + 1):
        try:
            raw = ask(examples, review, rid)
            return {"recommendationid": rid, **parse(raw), "raw_response": raw, "attempts": attempt, "error": None}
        except Failure as failure:
            error = str(failure)
    return {"recommendationid": rid, "irony": None, **{f"aspect_{c}": None for c in CODES}, "raw_response": raw,
            "attempts": max_attempts, "error": error}


ask, settings = (ask_qwen, annotation["llm"]) if name == "qwen" else (ask_opus, annotation["claude_code"])
workers = settings.get("workers", 1)
progress_path = HERE / f"fewshot_{name}_rotulos.jsonl"
done = set()
if progress_path.exists():
    done = {json.loads(line)["recommendationid"] for line in progress_path.read_text(encoding="utf-8").splitlines() if line}
pending = [(position, row.recommendationid, row.review) for position, row in enumerate(gold.itertuples(index=False))
           if row.recommendationid not in done]
if limit:
    pending = pending[:limit]
first = examples_for(0)
(HERE / f"fewshot_{name}_prompt_exemplo.txt").write_text(
    SYSTEM + "\n\n" + "\n\n".join(f"{q}\nResposta: {a}" for q, a in first) + "\n\n" + question(gold.iloc[0]["review"]),
    encoding="utf-8")
print(f"{name}: prata {len(silver)} de {[d.parent.parent.name + '/' + d.name for d in silver_dirs]}", flush=True)
print(f"{len(done)} prontas, {len(pending)} a classificar, K={K}", flush=True)

started = time.monotonic()
pool = ThreadPoolExecutor(max_workers=workers)
try:
    with progress_path.open("a", encoding="utf-8") as progress:
        futures = [pool.submit(label, position, rid, review, ask, settings["max_attempts"]) for position, rid, review in pending]
        for count, future in enumerate(as_completed(futures), start=1):
            progress.write(json.dumps(future.result(), ensure_ascii=False) + "\n")
            progress.flush()
            if count % 50 == 0 or count == len(pending):
                print(f"{count} de {len(pending)} ({(time.monotonic() - started) / count:.1f} s por review)", flush=True)
finally:
    pool.shutdown(wait=False, cancel_futures=True)
print(f"tempo total: {time.monotonic() - started:.0f} s", flush=True)
