"""Snapshots em Parquet: exportação do MongoDB para data/raw e leitura das camadas.

O que faz:
    - export_raw_snapshot: copia o banco para um diretório novo
      data/raw/<snapshot>/, sem alterar nenhuma review. O payload de cada
      documento vai para uma coluna JSON (texto), exatamente como está no banco;
      os metadados de coleta ficam em colunas próprias (PROJETO.md D005).
    - list_snapshots, resolve_snapshot_dir, read_table, read_manifest e
      verify_snapshot: leitura e conferência de snapshots de qualquer camada.
    - create_snapshot_dir, write_table, write_sparse_matrix, write_json,
      write_manifest e describe_file: criação de snapshots e registro do que foi
      gerado, usados por todas as camadas e pelos resultados dos experimentos.

O que espera:
    Um MongoStorage (ou objeto com iter_reviews, iter_games e
    iter_collection_states) e o diretório da camada.

O que produz:
    data/raw/<AAAAMMDD-HHMMSS>/ com:
        reviews.parquet           recommendationid, appid, language,
                                  first_collected_at, last_collected_at, payload_json
        games.parquet             appid, collected_at, payload_json (appdetails)
        collection_state.parquet  appid, language, review_filter, status,
                                  updated_at, query_summary_json
        manifest.json             contagens, sha256 dos arquivos, config de coleta
                                  e commit do código
    Um snapshot nunca é sobrescrito. Ele é escrito num diretório temporário e só
    recebe o nome final quando está completo, então um export interrompido não
    deixa snapshot pela metade.
"""

import hashlib
import json
import shutil
import subprocess
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from scipy import sparse

from steam_nlp.config import PROJECT_ROOT, RAW_DATA_DIR

SNAPSHOT_TIME_FORMAT = "%Y%m%d-%H%M%S"
MANIFEST_FILE = "manifest.json"
BATCH_SIZE = 10_000

_TIMESTAMP = pa.timestamp("us", tz="UTC")

REVIEWS_SCHEMA = pa.schema([
    ("recommendationid", pa.string()),
    ("appid", pa.int64()),
    ("language", pa.string()),
    ("first_collected_at", _TIMESTAMP),
    ("last_collected_at", _TIMESTAMP),
    ("payload_json", pa.string()),
])
GAMES_SCHEMA = pa.schema([
    ("appid", pa.int64()),
    ("collected_at", _TIMESTAMP),
    ("payload_json", pa.string()),
])
COLLECTION_STATE_SCHEMA = pa.schema([
    ("appid", pa.int64()),
    ("language", pa.string()),
    ("review_filter", pa.string()),
    ("status", pa.string()),
    ("updated_at", _TIMESTAMP),
    ("query_summary_json", pa.string()),
])


# ------------------------------------------------------------------ export

def export_raw_snapshot(storage, raw_dir: Path = RAW_DATA_DIR, scraping_config: dict | None = None,
                        now: datetime | None = None) -> Path:
    """Exporta o banco inteiro para raw_dir/<snapshot>/ e devolve o diretório criado."""
    snapshot = (now or datetime.now(timezone.utc)).strftime(SNAPSHOT_TIME_FORMAT)
    with create_snapshot_dir(raw_dir, snapshot) as temporary_dir:
        reviews_by_game = Counter()

        def review_rows():
            for document in storage.iter_reviews():
                reviews_by_game[f"{document['appid']}:{document['language']}"] += 1
                yield {
                    "recommendationid": document["_id"],
                    "appid": document["appid"],
                    "language": document["language"],
                    "first_collected_at": document["first_collected_at"],
                    "last_collected_at": document["last_collected_at"],
                    "payload_json": _to_json(document["payload"]),
                }

        review_count = _write_parquet(temporary_dir / "reviews.parquet", REVIEWS_SCHEMA, review_rows())
        if review_count == 0:
            raise ValueError("o banco não tem reviews; nada a exportar")

        _write_parquet(temporary_dir / "games.parquet", GAMES_SCHEMA, (
            {"appid": game["_id"], "collected_at": game["collected_at"], "payload_json": _to_json(game["payload"])}
            for game in storage.iter_games()
        ))
        _write_parquet(temporary_dir / "collection_state.parquet", COLLECTION_STATE_SCHEMA, (
            {
                "appid": state["appid"],
                "language": state["language"],
                "review_filter": state["review_filter"],
                "status": state.get("status"),
                "updated_at": state.get("updated_at"),
                "query_summary_json": _to_json(state["query_summary"]) if state.get("query_summary") else None,
            }
            for state in storage.iter_collection_states()
        ))

        write_manifest(temporary_dir, {
            "layer": "raw",
            "snapshot": snapshot,
            "source": {"mongodb_database": storage.database.name},
            "reviews_by_game_and_language": dict(sorted(reviews_by_game.items())),
            "scraping_config": scraping_config,
        })
    return raw_dir / snapshot


@contextmanager
def create_snapshot_dir(layer_dir: Path, name: str):
    """Entrega um diretório temporário que vira layer_dir/name só se o bloco terminar sem erro."""
    final_dir = layer_dir / name
    if final_dir.exists():
        raise FileExistsError(f"snapshot já existe e não será sobrescrito: {final_dir}")
    temporary_dir = layer_dir / f".{name}.incompleto"
    if temporary_dir.exists():
        shutil.rmtree(temporary_dir)   # sobra de uma execução interrompida à força
    temporary_dir.mkdir(parents=True)
    try:
        yield temporary_dir
    except BaseException:
        shutil.rmtree(temporary_dir, ignore_errors=True)
        raise
    temporary_dir.rename(final_dir)


def write_table(table: pd.DataFrame, directory: Path, name: str):
    table.to_parquet(directory / f"{name}.parquet", index=False, compression="zstd")


def write_sparse_matrix(matrix: sparse.spmatrix, directory: Path, name: str):
    sparse.save_npz(directory / f"{name}.npz", sparse.csr_matrix(matrix), compressed=True)


def write_array(array: np.ndarray, directory: Path, name: str):
    np.save(directory / f"{name}.npy", np.asarray(array), allow_pickle=False)


def write_json(content, directory: Path, name: str):
    (directory / f"{name}.json").write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_json(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _write_parquet(path: Path, schema: pa.Schema, rows) -> int:
    """Grava as linhas em lotes, sem carregar tudo na memória. Devolve o total de linhas."""
    count, batch = 0, []
    with pq.ParquetWriter(path, schema, compression="zstd") as writer:
        for row in rows:
            batch.append(row)
            if len(batch) >= BATCH_SIZE:
                writer.write_table(pa.Table.from_pylist(batch, schema=schema))
                count += len(batch)
                batch = []
        if batch or count == 0:
            writer.write_table(pa.Table.from_pylist(batch, schema=schema))
            count += len(batch)
    return count


# ---------------------------------------------------------------- manifest

def describe_file(path: Path) -> dict:
    description = {"bytes": path.stat().st_size, "sha256": _sha256(path)}
    if path.suffix == ".parquet":
        description["rows"] = pq.ParquetFile(path).metadata.num_rows
    return description


def write_manifest(directory: Path, content: dict):
    """Grava manifest.json com o conteúdo dado mais data, código e descrição dos arquivos."""
    files = {
        path.name: describe_file(path)
        for path in sorted(directory.iterdir())
        if path.is_file() and path.name != MANIFEST_FILE
    }
    manifest = {
        **content,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "code": _git_state(),
        "files": files,
    }
    (directory / MANIFEST_FILE).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_state() -> dict:
    """Commit atual e se há alterações não commitadas no projeto (None fora de um repositório git)."""
    def git(*args):
        return subprocess.run(["git", "-C", str(PROJECT_ROOT), *args],
                              capture_output=True, text=True, check=True).stdout.strip()
    try:
        return {"git_commit": git("rev-parse", "HEAD"), "uncommitted_changes": bool(git("status", "--porcelain", "--", "."))}
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "uncommitted_changes": None}


# ----------------------------------------------------------------- leitura

def list_snapshots(layer_dir: Path) -> list[str]:
    """Snapshots completos (com manifest.json) da camada, do mais antigo ao mais recente."""
    if not layer_dir.exists():
        return []
    return sorted(
        path.name for path in layer_dir.iterdir()
        if path.is_dir() and not path.name.startswith(".") and (path / MANIFEST_FILE).exists()
    )


def resolve_snapshot_dir(layer_dir: Path, snapshot: str | None = None) -> Path:
    """Diretório do snapshot pedido, ou do mais recente se nenhum for pedido."""
    snapshots = list_snapshots(layer_dir)
    if snapshot is None:
        if not snapshots:
            raise FileNotFoundError(f"nenhum snapshot em {layer_dir}")
        snapshot = snapshots[-1]
    elif snapshot not in snapshots:
        raise FileNotFoundError(f"snapshot {snapshot!r} não encontrado em {layer_dir}; disponíveis: {snapshots}")
    return layer_dir / snapshot


def read_manifest(snapshot_dir: Path) -> dict:
    return json.loads((snapshot_dir / MANIFEST_FILE).read_text(encoding="utf-8"))


def read_table(snapshot_dir: Path, name: str) -> pd.DataFrame:
    return pd.read_parquet(snapshot_dir / f"{name}.parquet")


def read_sparse_matrix(snapshot_dir: Path, name: str) -> sparse.csr_matrix:
    return sparse.load_npz(snapshot_dir / f"{name}.npz").tocsr()


def read_array(snapshot_dir: Path, name: str) -> np.ndarray:
    return np.load(snapshot_dir / f"{name}.npy", allow_pickle=False)


def read_json(snapshot_dir: Path, name: str):
    return json.loads((snapshot_dir / f"{name}.json").read_text(encoding="utf-8"))


def verify_snapshot(snapshot_dir: Path):
    """Confere os arquivos contra o sha256 do manifest; falha se algum foi alterado."""
    manifest = read_manifest(snapshot_dir)
    changed = [
        name for name, description in manifest["files"].items()
        if not (snapshot_dir / name).exists() or _sha256(snapshot_dir / name) != description["sha256"]
    ]
    if changed:
        raise ValueError(f"arquivos alterados ou ausentes em {snapshot_dir}: {changed}")
