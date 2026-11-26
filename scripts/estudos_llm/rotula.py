"""Rotula o ouro com uma combinação de rotulador e prompt, fora das pastas oficiais de rótulos.

uso: rotula.py <qwen|opus> <novo|antigo>
Progresso em data/estudos_llm/<rotulador>_<prompt>.jsonl (retoma de onde parou).
"""
import importlib.util
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd
import yaml

from steam_nlp import cli
from steam_nlp.annotation import llm_labeler

HERE, CODE = Path("data/estudos_llm"), Path(__file__).parent
labeler, prompt_version = sys.argv[1], sys.argv[2]
annotation = cli.load_config("annotation")

if prompt_version == "novo":
    module, aspects = llm_labeler, cli.load_config("aspects")["aspects"]
else:
    spec = importlib.util.spec_from_file_location("llm_labeler_antigo", CODE / "llm_labeler_antigo.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    aspects = yaml.safe_load((CODE / "aspects_v2.yaml").read_text(encoding="utf-8"))["aspects"]

if labeler == "qwen":
    settings = annotation["llm"]
    client, workers = llm_labeler.OllamaClient.from_config(settings), 1
else:
    settings = annotation["claude_code"]
    client, workers = llm_labeler.ClaudeCodeClient.from_config(settings), settings["workers"]

sample = pd.read_parquet("data/annotations/20261109-205719_v1/ouro/sample.parquet").sort_values("order")
progress_path = HERE / f"{labeler}_{prompt_version}.jsonl"
done = set()
if progress_path.exists():
    done = {json.loads(line)["recommendationid"] for line in progress_path.read_text(encoding="utf-8").splitlines() if line}
pending = sample[~sample["recommendationid"].isin(done)]
if len(sys.argv) > 3:
    pending = pending.head(int(sys.argv[3]))
(HERE / f"{labeler}_{prompt_version}.prompt.txt").write_text(module.system_prompt(aspects), encoding="utf-8")
print(f"{labeler} {prompt_version}: {len(done)} prontas, {len(pending)} a rotular, {len(aspects)} aspectos", flush=True)

started = time.monotonic()
pool = ThreadPoolExecutor(max_workers=workers)
try:
    with progress_path.open("a", encoding="utf-8") as progress:
        futures = [pool.submit(module.label_review, client, aspects, row.recommendationid, row.game_name, row.review,
                               settings["max_attempts"]) for row in pending.itertuples(index=False)]
        for count, future in enumerate(as_completed(futures), start=1):
            progress.write(json.dumps(future.result(), ensure_ascii=False) + "\n")
            progress.flush()
            if count % 50 == 0 or count == len(pending):
                print(f"{count} de {len(pending)} ({(time.monotonic() - started) / count:.1f} s por review)", flush=True)
finally:
    pool.shutdown(wait=False, cancel_futures=True)
