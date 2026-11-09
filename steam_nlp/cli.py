"""Interface de linha de comando do projeto.

O que faz:
    Lê os argumentos, carrega a configuração e chama os módulos. Não contém lógica
    de coleta, processamento ou modelagem.

Comandos:
    python -m steam_nlp.cli scrape                        # todos os jogos do configs/scraping.yaml
    python -m steam_nlp.cli scrape --appid 730 570        # só estes (devem estar no config)
    python -m steam_nlp.cli scrape --max-reviews 200      # teto menor, para testes
    python -m steam_nlp.cli status                        # o que há no banco por jogo
    python -m steam_nlp.cli export                        # banco -> data/raw/<snapshot>/
    python -m steam_nlp.cli preprocess                    # raw mais recente -> data/processed/
    python -m steam_nlp.cli preprocess --raw-snapshot 20261104-153000
"""

import argparse
import json
import logging
import sys

from steam_nlp.config import load_config


def scrape(args):
    from steam_nlp.ingestion import collector
    from steam_nlp.ingestion.steam_client import SteamClient

    config = load_config("scraping")
    storage = _connect_storage()
    try:
        results = collector.run(config, SteamClient.from_config(config), storage,
                                appids=args.appid, max_reviews_per_game=args.max_reviews)
    except KeyboardInterrupt:
        print("\ninterrompido; o que já foi coletado está no banco.", file=sys.stderr)
        sys.exit(130)
    finally:
        storage.close()

    print(f"\n{sum(r.new_reviews for r in results)} reviews novas em {len(results)} jogo(s)")
    with_problems = [r for r in results if r.problems]
    for result in with_problems:
        print(f"  [{result.appid}] {result.name}: {result.status}")
        for problem in result.problems:
            print(f"      - {problem}")
    if any(result.blocked for result in results):
        sys.exit(2)


def status(args):
    from steam_nlp.ingestion import collector

    config = load_config("scraping")
    storage = _connect_storage()
    try:
        rows = collector.collection_status(config, storage)
    finally:
        storage.close()

    print(f"{'appid':>8}  {'jogo':<40} {'idioma':<10} {'no banco':>8} {'steam':>8}  {'score':<24} status")
    for row in rows:
        print(f"{row['appid']:>8}  {row['name'][:40]:<40} {row['language']:<10} {row['reviews_in_db']:>8} "
              f"{str(row['steam_total_reviews'] or '-'):>8}  {str(row['review_score_desc'] or '-'):<24} "
              f"{row['status']}")
    print(f"\n{sum(row['reviews_in_db'] for row in rows)} reviews no banco")


def export(args):
    from steam_nlp.storage import export as snapshots

    storage = _connect_storage()
    try:
        snapshot_dir = snapshots.export_raw_snapshot(storage, scraping_config=load_config("scraping"))
    except (ValueError, FileExistsError) as error:
        print(f"export não realizado: {error}", file=sys.stderr)
        sys.exit(1)
    finally:
        storage.close()

    manifest = snapshots.read_manifest(snapshot_dir)
    print(f"snapshot: {snapshot_dir}")
    for name, description in manifest["files"].items():
        print(f"  {name:<26} {description['rows']:>8} linhas  {description['bytes'] / 1e6:6.1f} MB")


def preprocess(args):
    from steam_nlp.processing import pipeline
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = pipeline.run(load_config("preprocessing"), raw_snapshot=args.raw_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"processamento não realizado: {error}", file=sys.stderr)
        sys.exit(1)

    report = json.loads((output_dir / "report.json").read_text(encoding="utf-8"))
    print(f"\nsaída: {output_dir}")
    print(f"entrada: {report['input_reviews']} reviews; "
          f"texto alterado pela limpeza em {report['normalization']['text_changed']}")
    print(f"{'regra':<24} {'removidas':>9} {'% entrada':>9} {'% positivas':>11}")
    for rule in report["rules"]:
        print(f"{rule['reason']:<24} {rule['removed']:>9} {rule['percent_of_input']:>9} "
              f"{str(rule['percent_positive_in_removed']):>11}")
    kept = report["kept"]
    print(f"mantidas: {kept['reviews']} ({kept['percent_of_input']}%), {kept['percent_positive']}% positivas, "
          f"mediana de {kept['median_words']} palavras")
    for part in report["split"]:
        print(f"{part['split']:<11} {part['games']:>3} jogos {part['reviews']:>8} reviews "
              f"({part['percent_of_kept']}%), {part['percent_negative']}% negativas")
    print("menor retenção: " + ", ".join(
        f"{row['game_name']} {row['percent_kept']}%" for row in report["retention_by_game"][:5]))
    snapshots.verify_snapshot(output_dir)


def _connect_storage():
    from steam_nlp.storage.mongodb import MongoStorage

    try:
        return MongoStorage()
    except Exception as error:  # noqa: BLE001 - qualquer falha de conexão vira a mesma orientação
        print(f"não foi possível conectar ao MongoDB: {error}\n"
              "suba o banco com: docker compose -f docker/docker-compose.yaml --env-file .env up -d",
              file=sys.stderr)
        sys.exit(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m steam_nlp.cli", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    scrape_parser = commands.add_parser("scrape", help="coleta reviews da Steam para o MongoDB")
    scrape_parser.add_argument("--appid", type=int, nargs="+", help="só estes appids")
    scrape_parser.add_argument("--max-reviews", type=int,
                               help="sobrescreve max_reviews_per_game do config (para testes)")
    scrape_parser.set_defaults(handler=scrape)

    status_parser = commands.add_parser("status", help="mostra reviews no banco e status da coleta")
    status_parser.set_defaults(handler=status)

    export_parser = commands.add_parser("export", help="exporta o banco para um snapshot novo em data/raw")
    export_parser.set_defaults(handler=export)

    preprocess_parser = commands.add_parser("preprocess", help="processa um snapshot raw para data/processed")
    preprocess_parser.add_argument("--raw-snapshot", help="nome do snapshot em data/raw (padrão: o mais recente)")
    preprocess_parser.set_defaults(handler=preprocess)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    args.handler(args)


if __name__ == "__main__":
    main()
