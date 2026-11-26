"""Rotula o ouro (ou as etapas dadas) com o prompt vigente registrando tokens, custo e tempo de cada chamada.

uso: mede.py <qwen|opus> [limite] [etapas separadas por vírgula]
Saídas em data/estudos_llm: <nome>_medido.jsonl (rótulos), <nome>_uso.jsonl (uma linha por chamada)
e, no qwen, <nome>_gpu.csv (potência da GPU a cada 2 s).
"""
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import requests

from steam_nlp import cli
from steam_nlp.annotation import llm_labeler

HERE = Path("data/estudos_llm")
name = sys.argv[1]
stages = sys.argv[3].split(",") if len(sys.argv) > 3 else ["ouro"]
tag = name if stages == ["ouro"] else f"{name}_{stages[0]}"
annotation = cli.load_config("annotation")
aspects = cli.load_config("aspects")["aspects"]
usage_path = HERE / f"{tag}_uso.jsonl"
lock = threading.Lock()


def record(row):
    with lock, usage_path.open("a", encoding="utf-8") as output:
        output.write(json.dumps(row, ensure_ascii=False) + "\n")


class MeteredOllama(llm_labeler.OllamaClient):
    def chat(self, messages, schema):
        started = time.monotonic()
        response = requests.post(f"{self.url}/api/chat", timeout=self.timeout_seconds, json={
            "model": self.model, "messages": messages, "format": schema, "stream": False,
            "options": self.options, "keep_alive": "30m"})
        response.raise_for_status()
        body = response.json()
        record({"seconds": time.monotonic() - started, "input_tokens": body.get("prompt_eval_count"),
                "output_tokens": body.get("eval_count"), "done_reason": body.get("done_reason"),
                "eval_seconds": (body.get("eval_duration") or 0) / 1e9,
                "prompt_seconds": (body.get("prompt_eval_duration") or 0) / 1e9})
        return body["message"]["content"]


class MeteredClaude(llm_labeler.ClaudeCodeClient):
    def chat(self, messages, schema):
        system, prompt = llm_labeler.single_prompt(messages)
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as empty_dir:
            try:
                finished = subprocess.run(self.command(system, prompt, schema), cwd=empty_dir, capture_output=True,
                                          text=True, encoding="utf-8", timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired as timeout:
                record({"seconds": time.monotonic() - started, "timeout": True})
                raise llm_labeler.LabelerError(f"tempo esgotado: {timeout}") from timeout
        try:
            result = json.loads(finished.stdout)
        except json.JSONDecodeError as error:
            record({"seconds": time.monotonic() - started, "invalid_output": True})
            raise llm_labeler.LabelerError(f"saída do claude não é JSON: {(finished.stderr or finished.stdout)[:200]}") from error
        record({"seconds": time.monotonic() - started, "usage": result.get("usage"), "model_usage": result.get("modelUsage"),
                "total_cost_usd": result.get("total_cost_usd"), "duration_ms": result.get("duration_ms"),
                "duration_api_ms": result.get("duration_api_ms"), "num_turns": result.get("num_turns"),
                "is_error": result.get("is_error"), "subtype": result.get("subtype")})
        if result.get("is_error"):
            message = str(result.get("result", ""))[:200]
            if result.get("api_error_status") == 429 or "limit" in message.lower():
                raise llm_labeler.LabelerStopped(f"limite de uso do Claude: {message}")
            raise llm_labeler.LabelerError(f"erro do claude: {result.get('subtype')} {message}".strip())
        if result.get("structured_output") is None:
            raise llm_labeler.LabelerError(f"resposta sem saída estruturada: {str(result.get('result', ''))[:200]}")
        return json.dumps(result["structured_output"], ensure_ascii=False)


stop_gpu = threading.Event()


def watch_gpu():
    with (HERE / f"{tag}_gpu.csv").open("a", encoding="utf-8") as output:
        while not stop_gpu.is_set():
            reading = subprocess.run(["nvidia-smi", "--query-gpu=power.draw,utilization.gpu,memory.used",
                                      "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.strip()
            output.write(f"{time.time():.0f},{reading}\n")
            output.flush()
            stop_gpu.wait(2)


if name == "qwen":
    settings = annotation["llm"]
    client, workers = MeteredOllama.from_config(settings), 1
    threading.Thread(target=watch_gpu, daemon=True).start()
else:
    settings = annotation["claude_code"]
    client, workers = MeteredClaude.from_config(settings), settings["workers"]

sample = pd.concat([pd.read_parquet(f"data/annotations/20261109-205719_v1/{stage}/sample.parquet").sort_values("order")
                    for stage in stages])
progress_path = HERE / f"{tag}_medido.jsonl"
done = set()
if progress_path.exists():
    done = {json.loads(line)["recommendationid"] for line in progress_path.read_text(encoding="utf-8").splitlines() if line}
pending = sample[~sample["recommendationid"].isin(done)]
if len(sys.argv) > 2 and int(sys.argv[2]):
    pending = pending.head(int(sys.argv[2]))
print(f"{name}: {len(done)} prontas, {len(pending)} a rotular", flush=True)

started = time.monotonic()
pool = ThreadPoolExecutor(max_workers=workers)
try:
    with progress_path.open("a", encoding="utf-8") as progress:
        futures = [pool.submit(llm_labeler.label_review, client, aspects, row.recommendationid, row.game_name, row.review,
                               settings["max_attempts"]) for row in pending.itertuples(index=False)]
        for count, future in enumerate(as_completed(futures), start=1):
            progress.write(json.dumps(future.result(), ensure_ascii=False) + "\n")
            progress.flush()
            if count % 50 == 0 or count == len(pending):
                print(f"{count} de {len(pending)} ({(time.monotonic() - started) / count:.1f} s por review)", flush=True)
finally:
    pool.shutdown(wait=False, cancel_futures=True)
    stop_gpu.set()
print(f"tempo total: {time.monotonic() - started:.0f} s", flush=True)
