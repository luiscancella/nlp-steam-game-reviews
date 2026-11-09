# Steam NLP: aspectos, sentimento e ironia em reviews da Steam em PT-BR

Histórico de decisões em `PROJETO.md`. Escopos alternativos em `docs/trabalhos_futuros.md`.

## Preparação

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # preencha MONGO_PASSWORD
docker compose -f docker/docker-compose.yaml --env-file .env up -d
```

## Coleta

Jogos, idiomas, teto por jogo e parâmetros de rede ficam em `configs/scraping.yaml`.
As reviews vêm do endpoint `IUserReviewsService/GetAppReviews` (o antigo
`appreviews` foi descontinuado pela Valve). Referência da API em `docs/steam_api.md`.

```bash
python -m steam_nlp.cli scrape                     # todos os jogos do config
python -m steam_nlp.cli scrape --appid 730 570     # só estes (devem estar no config)
python -m steam_nlp.cli scrape --max-reviews 200   # teto menor, para testes
python -m steam_nlp.cli status                     # reviews no banco, total na Steam e status por jogo
```

Rodar de novo é seguro: reviews já gravadas não duplicam, as novas do topo entram e,
se o teto aumentou, a coleta continua do cursor salvo. Status por jogo:
`complete` (histórico inteiro no banco), `target_reached` (teto atingido) e
`interrupted` (parou antes; é retomado na próxima execução, motivo no relatório).
Ctrl+C interrompe sem perder o que já foi gravado. Se a Steam redirecionar o
endpoint de reviews, a coleta para com código de saída 2.

## Export (MongoDB → data/raw)

```bash
python -m steam_nlp.cli export      # cria data/raw/<AAAAMMDD-HHMMSS>/
```

Cada export gera um snapshot novo e imutável do banco inteiro:

| Arquivo | Conteúdo |
|---|---|
| `reviews.parquet` | `recommendationid`, `appid`, `language`, `first_collected_at`, `last_collected_at` e `payload_json` (a review exatamente como veio da API) |
| `games.parquet` | `appid`, `collected_at` e `payload_json` (o `appdetails` da loja) |
| `collection_state.parquet` | status da coleta e `query_summary_json` (totais e score da Steam) por jogo |
| `manifest.json` | contagens por jogo, sha256 de cada arquivo, `scraping.yaml` vigente e commit do código |

As etapas seguintes leem o snapshot mais recente, ou um escolhido, e conferem os
hashes do manifest antes de usar os dados.

## Processamento (data/raw → data/processed)

Parâmetros em `configs/preprocessing.yaml`.

```bash
python -m steam_nlp.cli preprocess                                 # snapshot raw mais recente
python -m steam_nlp.cli preprocess --raw-snapshot 20261104-153000  # um snapshot específico
```

Etapas, cada uma num módulo de `steam_nlp/processing/`:

1. `flatten`: payload JSON → colunas tipadas; dados pessoais do autor saem, `steamid` fica.
2. `cleaner`: NFKC, caracteres invisíveis, BBCode, URLs, caracteres de arte e espaços.
   Mantém caixa, alongamento, emoji e pontuação; o original fica em `review_raw`.
3. `filters`: descarta texto sem letra nem dígito e com menos de `min_words` palavras.
4. `language`: descarta escrita não latina e idioma estrangeiro com confiança alta;
   textos curtos demais para detectar ficam `undetermined`.
5. `deduplication`: descarta duplicatas exatas (ignorando caixa e pontuação), mantendo a mais antiga.
6. `split`: divide por jogo em treino, validação e teste (StratifiedGroupKFold, 7 partes,
   seed 42): cada jogo fica inteiro numa parte e a proporção de negativas é equilibrada.
   Cada review recebe `split` e `fold`; descartadas e jogos recebem a parte do seu jogo.

Saída em `data/processed/<snapshot raw>_<version>/`: `reviews.parquet`,
`discarded.parquet` (com `discard_reason`), `games.parquet`, `report.json`
(remoções por regra e retenção por jogo) e `manifest.json`. Para processar o mesmo
raw com outros parâmetros, mude `version` no config.

## Testes

```bash
python -m pytest   # os testes de MongoDB são pulados se o banco não estiver no ar
```

## Organização

| Caminho | Conteúdo |
|---|---|
| `configs/` | parâmetros de coleta, processamento e experimentos (YAML) |
| `steam_nlp/` | código; `python -m steam_nlp.cli` é o ponto de entrada |
| `data/raw/` | exportação fiel do que foi coletado, nunca alterada |
| `data/processed/` | dados limpos, normalizados e validados |
| `data/features/` | representações numéricas usadas pelos modelos |
| `data/annotations/` | rótulos ouro (humanos) e prata (LLM) |
| `results/` | métricas, previsões e configuração de cada experimento |
