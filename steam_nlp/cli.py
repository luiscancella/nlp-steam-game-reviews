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
    python -m steam_nlp.cli topics                        # LDA e NMF no treino -> results/topic_modeling/
    python -m steam_nlp.cli sentiment-baseline            # TF-IDF + LR/SVM/NB sobre voted_up
    python -m steam_nlp.cli irony                         # discordância texto × voted_up (e ironia anotada)
    python -m steam_nlp.cli bertimbau                     # fine-tuning na prata, previsões no teste
    python -m steam_nlp.cli aspects                       # aspectos no ouro: palavras-chave, LLM, TF-IDF e BERTimbau
    python -m steam_nlp.cli annotation-sample --stage piloto            # amostra + arquivos do Label Studio
    python -m steam_nlp.cli annotation-import --stage piloto --file exportacao.json
    python -m steam_nlp.cli annotation-agreement --first ouro --second reanotacao
    python -m steam_nlp.cli llm-label --stage ouro                      # rótulos do LLM local (Ollama)
    python -m steam_nlp.cli llm-label --stage piloto --client claude-code --model claude-haiku-5-5
"""

import argparse
import json
import logging
import sys
from pathlib import Path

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


def topics(args):
    from steam_nlp.experiments import topics as topic_experiment
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = topic_experiment.run(load_config("experiments"), processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"modelagem de tópicos não realizada: {error}", file=sys.stderr)
        sys.exit(1)

    print(f"\nresultados: {output_dir}")
    print(f"{'método':<7} {'tópicos':>7} {'NPMI':>7} {'diversidade':>11}")
    for row in snapshots.read_json(output_dir, "metrics"):
        print(f"{row['method']:<7} {row['number_of_topics']:>7} {row['coherence_npmi']:>7.3f} {row['diversity']:>11.3f}")
    print("\npara classificar os tópicos, abra os arquivos topicos_<método>_k<número>.md")


def sentiment_baseline(args):
    from steam_nlp.experiments import sentiment
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = sentiment.run(load_config("experiments"), processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"baseline de sentimento não realizado: {error}", file=sys.stderr)
        sys.exit(1)

    results = snapshots.read_json(output_dir, "metrics")
    print(f"\nresultados: {output_dir}")
    print(f"{'modelo':<20} {'hiperparâmetros':<16} {'F1 macro val':>12} {'F1 macro teste':>14} {'revocação neg.':>14}")
    for name, result in results.items():
        test = result["test"]
        print(f"{name:<20} {str(result['parameters']):<16} {result['validation']['f1_macro']:>12} "
              f"{test['f1_macro']:>14} {test['per_class']['negativa']['recall']:>14}")


def irony(args):
    from steam_nlp.experiments import irony as irony_experiment
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = irony_experiment.run(load_config("experiments"), processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"experimento de ironia não realizado: {error}", file=sys.stderr)
        sys.exit(1)

    results = snapshots.read_json(output_dir, "metrics")
    part_a = results["part_a"]
    print(f"\nresultados: {output_dir}")
    print(f"{part_a['reviews']} reviews; F1 macro contra voted_up: fora do domínio "
          f"{part_a['out_of_domain']['f1_macro']}, baseline do domínio {part_a['in_domain']['f1_macro']}")
    print(f"discordância com voted_up: fora do domínio {part_a['disagreement']['out_of_domain']}, "
          f"domínio {part_a['disagreement']['in_domain']}")
    for row in part_a["disagreement_by_funny_votes"]:
        print(f"  votos de engraçada {row['funny_votes']:<10} n={row['reviews']:<6} discordância fora do domínio "
              f"{row['out_of_domain']}  domínio {row['in_domain']}")
    if results["part_b"]:
        part_b = results["part_b"]
        print(f"ouro: {part_b['annotated_reviews']} anotadas, {part_b['irony_reviews']} irônicas")
        for model in ("out_of_domain", "in_domain"):
            print(f"  {model}: F1 irônicas {part_b[model]['irony_reviews']['f1_macro']} × "
                  f"não irônicas {part_b[model]['non_irony_reviews']['f1_macro']}")
    else:
        print("ouro ainda não importado: parte B não calculada")


def aspects(args):
    from steam_nlp.experiments import aspects as aspect_experiment
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = aspect_experiment.run(load_config("experiments"), load_config("aspects"),
                                           processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"avaliação de aspectos não realizada: {error}", file=sys.stderr)
        sys.exit(1)

    results = snapshots.read_json(output_dir, "metrics")
    print(f"\nresultados: {output_dir}")
    print(f"ouro anotado: {results['annotated_reviews']} reviews ({results['irony_reviews']} irônicas); "
          f"prata: {results['silver_reviews']} reviews")
    print(f"{'abordagem':<31} {'F1 menção':>9} {'irônicas':>9} {'não irônicas':>12}")
    for approach in results["approaches"]:
        result = results[approach]
        print(f"{approach:<31} {str(result['all']['mention_f1_macro']):>9} {str(result['irony_reviews']['mention_f1_macro']):>9} "
              f"{str(result['non_irony_reviews']['mention_f1_macro']):>12}")
    print(f"concordância LLM × humano: Kappa médio de menção {results['llm_human_agreement']['mean_mention_kappa']}, "
          f"ironia {results['llm_human_agreement']['irony_kappa']}")


def bertimbau(args):
    from steam_nlp.experiments import bertimbau as bertimbau_experiment
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = bertimbau_experiment.run(load_config("experiments"), load_config("aspects"),
                                              processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"treino do BERTimbau não realizado: {error}", file=sys.stderr)
        sys.exit(1)

    results = snapshots.read_json(output_dir, "metrics")
    print(f"\nresultados: {output_dir}")
    print(f"prata: {results['fit_reviews']} reviews no treino, {results['validation_reviews']} na validação")
    for model in ("mention", "polarity"):
        history = results[model]["history"]
        scores = ", ".join(f"{row['validation_f1_macro']}" for row in history)
        print(f"{model}: F1 macro na validação por época [{scores}]; melhor época {results[model]['best_epoch']}")
    print(f"previsões em {results['predicted_reviews']} reviews; rode `aspects` para avaliar no ouro")


def annotation_sample(args):
    from steam_nlp.annotation import workflow
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = workflow.create_sample(load_config("annotation"), load_config("aspects"), args.stage,
                                            processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"amostra não criada: {error}", file=sys.stderr)
        sys.exit(1)

    manifest = snapshots.read_manifest(output_dir)
    print(f"\namostra: {output_dir}")
    for stratum in manifest["strata"]:
        print(f"  {stratum['stratum']:<28} {stratum['selected']:>4} escolhidas de {stratum['available']} disponíveis")
    print("por jogo: " + ", ".join(f"{game} {count}" for game, count in manifest["reviews_by_game"].items()))
    print(f"\nno Label Studio: crie um projeto, cole {output_dir / 'label_config.xml'} em Settings > Labeling "
          f"Interface > Code e importe {output_dir / 'tasks.json'} (passo a passo em docs/guia_anotacao.md)")


def annotation_import(args):
    from steam_nlp.annotation import workflow
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = workflow.import_annotations(load_config("aspects"), args.stage, Path(args.file),
                                                 processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"importação não realizada: {error}", file=sys.stderr)
        sys.exit(1)

    report = snapshots.read_json(output_dir, "report")
    print(f"\nimportado em: {output_dir}")
    print(f"{report['annotated']} de {report['sample_size']} reviews anotadas; faltam {report['missing']}")
    for problem in report["problems"]:
        print(f"  - {problem}")


def annotation_agreement(args):
    from steam_nlp.annotation import workflow
    from steam_nlp.storage import export as snapshots

    try:
        output_dir = workflow.agreement(load_config("aspects"), args.first, args.second,
                                        processed_snapshot=args.processed_snapshot)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"concordância não calculada: {error}", file=sys.stderr)
        sys.exit(1)

    result = snapshots.read_json(output_dir, "agreement")
    summary = result["summary"]
    print(f"\n{result['first']} × {result['second']}: {summary['reviews_in_common']} reviews em comum")
    print(f"ironia: concordância {summary['irony_agreement']}, Kappa {summary['irony_kappa']}")
    print(f"Kappa médio de menção dos aspectos: {summary['mean_mention_kappa']}")
    print(f"{'aspecto':<13} {'menção (κ)':>10} {'polaridade (κ)':>14} {'ambos marcaram':>14}")
    for row in result["aspects"]:
        print(f"{row['aspect']:<13} {str(row['mention_kappa']):>10} {str(row['polarity_kappa']):>14} {row['both_mentioned']:>14}")
    print(f"\nresultado: {output_dir}")


def llm_label(args):
    from steam_nlp.annotation import workflow
    from steam_nlp.storage import export as snapshots

    from steam_nlp.annotation import llm_labeler

    config = load_config("annotation")
    if args.client == "claude-code":
        config = {**config, "llm": dict(config["claude_code"])}
    if args.model:
        config["llm"] = {**config["llm"], "model": args.model}
    client = (llm_labeler.ClaudeCodeClient if args.client == "claude-code" else llm_labeler.OllamaClient
              ).from_config(config["llm"])
    try:
        output_dir = workflow.label_with_llm(config, load_config("aspects"), args.stage, client=client,
                                             limit=args.limit, processed_snapshot=args.processed_snapshot)
    except llm_labeler.LabelerStopped as stop:
        print(f"\ninterrompido: {stop}\nas respostas já recebidas estão salvas e a próxima execução continua delas.",
              file=sys.stderr)
        sys.exit(75)
    except (FileNotFoundError, FileExistsError, ValueError) as error:
        print(f"rotulagem não realizada: {error}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\ninterrompido; as respostas já recebidas estão salvas e a próxima execução continua delas.",
              file=sys.stderr)
        sys.exit(130)
    if output_dir is None:
        print("\nainda faltam reviews; rode o comando de novo para continuar")
        return
    report = snapshots.read_json(output_dir, "report")
    print(f"\nrótulos: {output_dir}")
    print(f"{report['labeled']} de {report['sample_size']} rotuladas; {report['errors']} com erro; tentativas: {report['attempts']}")


def _connect_storage():
    from steam_nlp.storage.mongodb import MongoStorage

    try:
        return MongoStorage()
    except Exception as error:  # noqa: BLE001 - qualquer falha de conexão vira a mesma orientação
        detail = str(error).split(" (configured timeouts")[0]   # o resto é a topologia interna do pymongo
        print(f"não foi possível conectar ao MongoDB ({detail}).\n"
              "Verifique se o Docker Desktop está aberto (docker info) e suba o banco com:\n"
              "  docker compose -f docker/docker-compose.yaml --env-file .env up -d",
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

    topics_parser = commands.add_parser("topics", help="modelagem de tópicos (LDA e NMF) para validar a taxonomia")
    topics_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    topics_parser.set_defaults(handler=topics)

    sentiment_parser = commands.add_parser("sentiment-baseline", help="baseline de sentimento (voted_up) com TF-IDF")
    sentiment_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    sentiment_parser.set_defaults(handler=sentiment_baseline)

    irony_parser = commands.add_parser("irony", help="experimento de ironia (discordância texto × voted_up)")
    irony_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    irony_parser.set_defaults(handler=irony)

    aspects_parser = commands.add_parser("aspects", help="avaliação de aspectos no ouro anotado")
    aspects_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    aspects_parser.set_defaults(handler=aspects)

    bertimbau_parser = commands.add_parser("bertimbau", help="fine-tuning do BERTimbau na prata e previsões no teste")
    bertimbau_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    bertimbau_parser.set_defaults(handler=bertimbau)

    sample_parser = commands.add_parser("annotation-sample", help="amostra de anotação e arquivos do Label Studio")
    sample_parser.add_argument("--stage", required=True, help="etapa de configs/annotation.yaml (piloto, ouro, reanotacao)")
    sample_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    sample_parser.set_defaults(handler=annotation_sample)

    import_parser = commands.add_parser("annotation-import", help="importa a exportação JSON do Label Studio")
    import_parser.add_argument("--stage", required=True, help="etapa da amostra anotada")
    import_parser.add_argument("--file", required=True, help="arquivo JSON exportado do Label Studio")
    import_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    import_parser.set_defaults(handler=annotation_import)

    llm_parser = commands.add_parser("llm-label", help="rotula a amostra de uma etapa com um LLM (Ollama ou Claude Code)")
    llm_parser.add_argument("--stage", required=True, help="etapa de configs/annotation.yaml (ex.: ouro, prata)")
    llm_parser.add_argument("--client", choices=("ollama", "claude-code"), default="ollama",
                            help="ollama (seção llm) ou claude-code (seção claude_code, usa o plano do Claude)")
    llm_parser.add_argument("--model", help="substitui o modelo da configuração (ex.: claude-haiku-5-5)")
    llm_parser.add_argument("--limit", type=int, help="rotula no máximo N reviews nesta execução (para testes)")
    llm_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    llm_parser.set_defaults(handler=llm_label)

    agreement_parser = commands.add_parser("annotation-agreement", help="concordância entre duas etapas anotadas")
    agreement_parser.add_argument("--first", required=True, help="primeira etapa (ex.: ouro)")
    agreement_parser.add_argument("--second", required=True, help="segunda etapa (ex.: reanotacao)")
    agreement_parser.add_argument("--processed-snapshot", help="nome do snapshot em data/processed (padrão: o mais recente)")
    agreement_parser.set_defaults(handler=annotation_agreement)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    args.handler(args)


if __name__ == "__main__":
    main()
