"""Coordenação da anotação: amostras, arquivos do Label Studio, importação e concordância.

O que faz:
    - create_sample: monta a amostra de uma etapa do configs/annotation.yaml
      (piloto, ouro, reanotacao, prata...) a partir do snapshot processado, usando
      sampling, e grava os arquivos para o Label Studio. Com `exclude_stages`, as
      reviews das etapas indicadas ficam de fora do sorteio.
    - import_annotations: lê a exportação JSON do Label Studio, confere com a
      amostra da etapa e grava as anotações em formato tabular. A exportação é
      guardada exatamente como recebida.
    - agreement: compara as importações mais recentes de duas etapas nas reviews
      em comum (evaluation.agreement), por exemplo ouro × reanotação.
    - label_with_llm: rotula a amostra de uma etapa com o LLM local (llm_labeler),
      gravando cada resposta assim que chega; se for interrompido, continua de onde
      parou na próxima execução.
    - silver_labels: junta os rótulos do LLM mais recentes de várias etapas (a prata
      usada no treino).
    Não implementa a amostragem, a conversão nem o cálculo: só os coordena e grava.

O que espera:
    Os dicionários do configs/annotation.yaml e do configs/aspects.yaml, o nome da
    etapa e, para importar, o caminho do arquivo exportado do Label Studio.

O que produz:
    data/annotations/<snapshot processado>/<etapa>/
        sample.parquet     reviews da amostra (sem voted_up nem votos de "engraçada")
        tasks.json         tarefas para importar no Label Studio
        label_config.xml   interface de anotação, para colar no projeto do Label Studio
        manifest.json      snapshot de origem, configs usadas, estratos e contagens
        imports/<AAAAMMDD-HHMMSS>/
            export.json        exportação do Label Studio, sem alteração
            annotations.parquet  uma linha por review anotada
            report.json        anotadas, faltantes e problemas encontrados
            manifest.json
        llm/<modelo>.progress.jsonl   respostas do LLM, uma por linha, durante a execução
        llm/<modelo>_<AAAAMMDD-HHMMSS>/  annotations.parquet, responses.jsonl, prompt.txt,
                                         report.json e manifest.json, quando todas terminam
    results/annotation_agreement/<AAAAMMDD-HHMMSS>/   agreement.json e manifest.json
    Nada é sobrescrito: para gerar de novo a amostra de uma etapa (antes de anotar),
    apague o diretório dela.
"""

import hashlib
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from steam_nlp.annotation import label_studio, llm_labeler, sampling, taxonomy
from steam_nlp.config import ANNOTATIONS_DATA_DIR, CONFIGS_DIR, PROCESSED_DATA_DIR, RESULTS_DIR
from steam_nlp.evaluation import agreement as agreement_metrics
from steam_nlp.storage import export as snapshots

logger = logging.getLogger(__name__)

ASPECTS_FILE = CONFIGS_DIR / "aspects.yaml"


def create_sample(config: dict, aspects_config: dict, stage: str, processed_snapshot: str | None = None,
                  processed_dir: Path = PROCESSED_DATA_DIR, annotations_dir: Path = ANNOTATIONS_DATA_DIR,
                  aspects_file: Path = ASPECTS_FILE) -> Path:
    stage_config = _stage_config(config, stage)
    processed_snapshot_dir = snapshots.resolve_snapshot_dir(processed_dir, processed_snapshot)
    snapshots.verify_snapshot(processed_snapshot_dir)
    aspects = aspects_config["aspects"]

    if "source_stage" in stage_config:
        source_dir = annotations_dir / processed_snapshot_dir.name / stage_config["source_stage"]
        if not (source_dir / snapshots.MANIFEST_FILE).exists():
            raise FileNotFoundError(f"a etapa {stage!r} sai da amostra {stage_config['source_stage']!r}, "
                                    f"que ainda não existe em {source_dir}")
        snapshots.verify_snapshot(source_dir)
        sample = sampling.select_subset(snapshots.read_table(source_dir, "sample"), stage_config["size"], config["seed"])
        strata = [{"stratum": f"subconjunto de {stage_config['source_stage']}", "selected": len(sample),
                   "available": len(snapshots.read_table(source_dir, "sample"))}]
    else:
        reviews = snapshots.read_table(processed_snapshot_dir, "reviews")
        part = reviews[reviews["split"] == stage_config["split"]]
        excluded = set()
        for other in stage_config.get("exclude_stages", []):
            other_dir = find_stage_dir(other, processed_snapshot, processed_dir, annotations_dir)
            excluded |= set(snapshots.read_table(other_dir, "sample")["recommendationid"])
        part = part[~part["recommendationid"].isin(excluded)]
        sample, strata = sampling.select(
            part, aspects, stage_config["size"], config["quota_share"], config["quota_aspects"],
            config["quota_funny_votes"], config["max_words"], config["seed"])

    with snapshots.create_snapshot_dir(annotations_dir / processed_snapshot_dir.name, stage) as output_dir:
        snapshots.write_table(sample, output_dir, "sample")
        snapshots.write_json(label_studio.tasks(sample), output_dir, "tasks")
        (output_dir / "label_config.xml").write_text(label_studio.label_config(aspects), encoding="utf-8")
        snapshots.write_manifest(output_dir, {
            "layer": "annotations",
            "stage": stage,
            "input": {"layer": "processed", "snapshot": processed_snapshot_dir.name,
                      "files": snapshots.read_manifest(processed_snapshot_dir)["files"]},
            "annotation_config": config,
            "aspects": {"version": aspects_config["version"], "sha256": snapshots.describe_file(aspects_file)["sha256"]},
            "strata": strata,
            "reviews_by_game": {game: int(count) for game, count in sample["game_name"].value_counts().items()},
        })
    output_dir = annotations_dir / processed_snapshot_dir.name / stage
    logger.info("amostra %s: %d reviews -> %s", stage, len(sample), output_dir)
    return output_dir


def import_annotations(aspects_config: dict, stage: str, export_file: Path, processed_snapshot: str | None = None,
                       processed_dir: Path = PROCESSED_DATA_DIR, annotations_dir: Path = ANNOTATIONS_DATA_DIR,
                       aspects_file: Path = ASPECTS_FILE, now: datetime | None = None) -> Path:
    stage_dir = find_stage_dir(stage, processed_snapshot, processed_dir, annotations_dir)
    sample_manifest = snapshots.read_manifest(stage_dir)
    sample_ids = set(snapshots.read_table(stage_dir, "sample")["recommendationid"])
    raw_export = Path(export_file).read_bytes()
    annotations, problems = label_studio.parse_export(json.loads(raw_export), taxonomy.annotation_aspects(aspects_config))

    outside = sorted(set(annotations["recommendationid"]) - sample_ids)
    if outside:
        problems.append(f"{len(outside)} reviews fora da amostra da etapa foram ignoradas: {outside[:10]}")
        annotations = annotations[annotations["recommendationid"].isin(sample_ids)]
    missing = sorted(sample_ids - set(annotations["recommendationid"]))
    aspects_sha = snapshots.describe_file(aspects_file)["sha256"]
    if aspects_sha != sample_manifest["aspects"]["sha256"]:
        problems.append("configs/aspects.yaml mudou desde a criação da amostra; confira se a interface "
                        "usada na anotação é a mesma da amostra")
    report = {"sample_size": len(sample_ids), "annotated": len(annotations), "missing": len(missing),
              "missing_examples": missing[:20], "problems": problems}

    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(stage_dir / "imports", timestamp) as output_dir:
        (output_dir / "export.json").write_bytes(raw_export)
        snapshots.write_table(annotations.reset_index(drop=True), output_dir, "annotations")
        snapshots.write_json(report, output_dir, "report")
        snapshots.write_manifest(output_dir, {
            "layer": "annotations",
            "stage": stage,
            "input": {"sample": stage_dir.relative_to(annotations_dir).as_posix(), "files": sample_manifest["files"]},
            "aspects": {"version": aspects_config["version"], "sha256": aspects_sha},
            "counts": {key: report[key] for key in ("sample_size", "annotated", "missing")},
        })
    return stage_dir / "imports" / timestamp


def agreement(aspects_config: dict, first_stage: str, second_stage: str, processed_snapshot: str | None = None,
              processed_dir: Path = PROCESSED_DATA_DIR, annotations_dir: Path = ANNOTATIONS_DATA_DIR,
              results_dir: Path = RESULTS_DIR, now: datetime | None = None) -> Path:
    imports = {stage: latest_import(find_stage_dir(stage, processed_snapshot, processed_dir, annotations_dir))
               for stage in (first_stage, second_stage)}
    table, summary = agreement_metrics.compare(
        taxonomy.merge_aspects(snapshots.read_table(imports[first_stage], "annotations"), aspects_config),
        taxonomy.merge_aspects(snapshots.read_table(imports[second_stage], "annotations"), aspects_config),
        list(aspects_config["aspects"]))

    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(results_dir / "annotation_agreement", timestamp) as output_dir:
        snapshots.write_json({"first": first_stage, "second": second_stage, "summary": summary,
                              "aspects": table.to_dict("records")}, output_dir, "agreement")
        snapshots.write_manifest(output_dir, {
            "experiment": "annotation_agreement",
            "input": {stage: {"import": path.relative_to(annotations_dir).as_posix(),
                              "files": snapshots.read_manifest(path)["files"]} for stage, path in imports.items()},
        })
    return results_dir / "annotation_agreement" / timestamp


def label_with_llm(config: dict, aspects_config: dict, stage: str, client=None, limit: int | None = None,
                   processed_snapshot: str | None = None, processed_dir: Path = PROCESSED_DATA_DIR,
                   annotations_dir: Path = ANNOTATIONS_DATA_DIR, aspects_file: Path = ASPECTS_FILE,
                   now: datetime | None = None) -> Path | None:
    """Rotula a amostra da etapa. Devolve o diretório final, ou None se ainda faltam reviews (com `limit`)."""
    settings = config["llm"]
    aspects = aspects_config["aspects"]
    stage_dir = find_stage_dir(stage, processed_snapshot, processed_dir, annotations_dir)
    sample = snapshots.read_table(stage_dir, "sample").sort_values("order")
    client = client or llm_labeler.OllamaClient.from_config(settings)
    model_slug = re.sub(r"[^\w.-]", "-", settings["model"])
    prompt = llm_labeler.system_prompt(aspects)
    # O progresso é por modelo e por prompt (instruções e exemplos): mudar o prompt começa do zero
    # em vez de reaproveitar respostas dadas a outro prompt.
    prompt_key = hashlib.sha256((prompt + json.dumps(llm_labeler.EXAMPLES, ensure_ascii=False)).encode()).hexdigest()
    progress_path = stage_dir / "llm" / f"{model_slug}_{prompt_key[:8]}.progress.jsonl"
    progress_path.parent.mkdir(exist_ok=True)

    done = {json.loads(line)["recommendationid"] for line in _lines(progress_path)}
    pending = sample[~sample["recommendationid"].isin(done)]
    if limit is not None:
        pending = pending.head(limit)
    started = time.monotonic()
    # Reviews rotuladas ao mesmo tempo (`workers`, padrão 1). Só esta thread escreve no arquivo de
    # progresso; se uma review parar a execução (LabelerStopped, Ctrl+C), as que não começaram são
    # canceladas e as em andamento ficam para a próxima execução.
    pool = ThreadPoolExecutor(max_workers=settings.get("workers", 1))
    try:
        with progress_path.open("a", encoding="utf-8") as progress:
            futures = [pool.submit(llm_labeler.label_review, client, aspects, row.recommendationid, row.game_name,
                                   row.review, settings["max_attempts"]) for row in pending.itertuples(index=False)]
            for count, future in enumerate(as_completed(futures), start=1):
                progress.write(json.dumps(future.result(), ensure_ascii=False) + "\n")
                progress.flush()
                if count % 25 == 0 or count == len(pending):
                    rate = (time.monotonic() - started) / count
                    logger.info("%s: %d de %d rotuladas nesta execução (%.1f s por review; %d no total)",
                                stage, count, len(pending), rate, len(done) + count)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    results = {}
    for line in _lines(progress_path):
        result = json.loads(line)
        results[result["recommendationid"]] = result          # se repetida, vale a mais recente
    if set(sample["recommendationid"]) - set(results):
        return None

    labels = pd.DataFrame([results[recommendation_id] for recommendation_id in sample["recommendationid"]])
    annotations = labels.drop(columns=["raw_response", "attempts", "error", "discarded_without_evidence"]).assign(
        annotator=settings["model"], annotated_at=None, uncovered_comment=None)
    annotations = annotations[["recommendationid", "annotator", "annotated_at", "irony", "uncovered_comment"]
                              + [f"aspect_{code}" for code in aspects]]
    errors = labels[labels["error"].notna()]
    report = {"sample_size": len(sample), "labeled": int(labels["error"].isna().sum()), "errors": len(errors),
              "error_examples": errors[["recommendationid", "error"]].head(10).to_dict("records"),
              "attempts": {str(k): int(v) for k, v in labels["attempts"].value_counts().sort_index().items()},
              "aspects_discarded_without_evidence": int(labels["discarded_without_evidence"].map(len).sum())}

    timestamp = (now or datetime.now(timezone.utc)).strftime(snapshots.SNAPSHOT_TIME_FORMAT)
    with snapshots.create_snapshot_dir(stage_dir / "llm", f"{model_slug}_{timestamp}") as output_dir:
        snapshots.write_table(annotations, output_dir, "annotations")
        (output_dir / "responses.jsonl").write_text(
            "".join(json.dumps(results[i], ensure_ascii=False) + "\n" for i in sample["recommendationid"]),
            encoding="utf-8")
        (output_dir / "prompt.txt").write_text(
            prompt + "\n\n# Exemplos (pares usuário/assistente)\n"
            + json.dumps(llm_labeler.EXAMPLES, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        snapshots.write_json(report, output_dir, "report")
        snapshots.write_manifest(output_dir, {
            "layer": "annotations",
            "stage": stage,
            "labeler": "llm",
            "llm": settings,
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "input": {"sample": stage_dir.relative_to(annotations_dir).as_posix(),
                      "files": snapshots.read_manifest(stage_dir)["files"]},
            "aspects": {"version": aspects_config["version"], "sha256": snapshots.describe_file(aspects_file)["sha256"]},
        })
    return stage_dir / "llm" / f"{model_slug}_{timestamp}"


def latest_llm_labels(stage_dir: Path) -> Path:
    runs = snapshots.list_snapshots(stage_dir / "llm")
    if not runs:
        raise FileNotFoundError(f"nenhum rótulo de LLM completo em {stage_dir}; use llm-label")
    # As rodadas se chamam <modelo>_<AAAAMMDD-HHMMSS>: a mais recente é a de maior horário, não a
    # última em ordem alfabética (que dependeria do nome do modelo).
    return stage_dir / "llm" / max(runs, key=lambda run: run.rsplit("_", 1)[-1])


def _lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def latest_import(stage_dir: Path) -> Path:
    imports = snapshots.list_snapshots(stage_dir / "imports")
    if not imports:
        raise FileNotFoundError(f"nenhuma anotação importada em {stage_dir}; use annotation-import")
    return stage_dir / "imports" / imports[-1]


def _stage_config(config: dict, stage: str) -> dict:
    if stage not in config["stages"]:
        raise ValueError(f"etapa {stage!r} não está em configs/annotation.yaml; etapas: {sorted(config['stages'])}")
    return config["stages"][stage]


def silver_labels(stages: list[str], processed_snapshot: str | None, processed_dir: Path,
                  annotations_dir: Path) -> tuple[pd.DataFrame, list[Path]]:
    """Rótulos do LLM mais recentes de cada etapa, juntos. Erro se alguma review se repetir."""
    directories = [latest_llm_labels(find_stage_dir(stage, processed_snapshot, processed_dir, annotations_dir))
                   for stage in stages]
    labels = pd.concat([snapshots.read_table(directory, "annotations") for directory in directories],
                       ignore_index=True)
    repeated = labels["recommendationid"][labels["recommendationid"].duplicated()]
    if len(repeated):
        raise ValueError(f"reviews em mais de uma etapa da prata: {repeated.head().tolist()}")
    return labels, directories


def find_stage_dir(stage: str, processed_snapshot: str | None, processed_dir: Path, annotations_dir: Path) -> Path:
    processed_snapshot_dir = snapshots.resolve_snapshot_dir(processed_dir, processed_snapshot)
    stage_dir = annotations_dir / processed_snapshot_dir.name / stage
    if not (stage_dir / snapshots.MANIFEST_FILE).exists():
        raise FileNotFoundError(f"a amostra da etapa {stage!r} não existe em {stage_dir}; use annotation-sample")
    snapshots.verify_snapshot(stage_dir)
    return stage_dir
