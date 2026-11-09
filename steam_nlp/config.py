"""Caminhos do projeto e leitura dos arquivos de configuração.

O que faz:
    Define os diretórios usados por todos os módulos (configs/, data/ e suas
    camadas, results/) e lê os arquivos YAML de configs/.

O que espera:
    O nome de um arquivo de configs/ sem extensão, por exemplo "scraping".

O que produz:
    O conteúdo do YAML como dicionário. A validação dos campos fica com o
    módulo que usa cada configuração, porque só ele sabe o que é obrigatório.
"""

from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIGS_DIR = PROJECT_ROOT / "configs"

DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
FEATURES_DATA_DIR = DATA_DIR / "features"
ANNOTATIONS_DATA_DIR = DATA_DIR / "annotations"

RESULTS_DIR = PROJECT_ROOT / "results"


def load_config(name: str, configs_dir: Path = CONFIGS_DIR) -> dict:
    """Lê configs/<name>.yaml e devolve seu conteúdo como dicionário."""
    path = configs_dir / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"arquivo de configuração não encontrado: {path}")

    with path.open(encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file)

    if not isinstance(config, dict):
        raise ValueError(f"{path} deve conter um mapeamento YAML (chave: valor) no nível superior")
    return config
