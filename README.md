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

## Modelagem de tópicos e taxonomia de aspectos

Parâmetros em `configs/experiments.yaml`; stopwords em `configs/stopwords/`.

```bash
python -m steam_nlp.cli topics                                         # snapshot processado mais recente
python -m steam_nlp.cli topics --processed-snapshot 20261109-205719_v1
```

Roda LDA (sobre contagens) e NMF (sobre TF-IDF) só nas reviews de treino, para cada
número de tópicos configurado. As features são gravadas uma vez em
`data/features/<snapshot processado>/<conjunto>/` e reaproveitadas; se os parâmetros
ou as stopwords de um conjunto mudarem, é preciso dar outro nome a ele. Os resultados
vão para `results/topic_modeling/<AAAAMMDD-HHMMSS>/`: `metrics.json` (coerência NPMI e
diversidade), os tópicos em JSON e, para leitura humana, `topicos_<método>_k<k>.md`
com palavras, jogos que mais contribuem e exemplos de cada tópico.

A taxonomia de aspectos usada na anotação e nos modelos está em `configs/aspects.yaml`
(versão 2: os 11 aspectos do plano mais SUPORTE). As evidências que a fundamentam estão
em `notebooks/02_taxonomia.ipynb`, e as decisões em `PROJETO.md` (D013, O004).

## Anotação (Label Studio)

Parâmetros em `configs/annotation.yaml`; aspectos em `configs/aspects.yaml`; regras e passo a
passo em `docs/guia_anotacao.md`.

```bash
docker compose -f docker/docker-compose.yaml --env-file .env up -d label-studio   # http://localhost:8080
python -m steam_nlp.cli annotation-sample --stage piloto        # piloto, ouro ou reanotacao
python -m steam_nlp.cli annotation-import --stage piloto --file <exportação JSON do Label Studio>
python -m steam_nlp.cli annotation-agreement --first ouro --second reanotacao
python -m steam_nlp.cli llm-label --stage piloto                                    # LLM local (Ollama)
python -m steam_nlp.cli llm-label --stage piloto --client claude-code --model claude-haiku-5-5   # Claude pelo plano
```

`--client claude-code` roda `claude -p` (Claude Code instalado e logado) uma vez por review, sem
ferramentas, plugins nem sessão salva, numa pasta vazia; usa o limite do plano, não chave de API.
Roda `workers` reviews ao mesmo tempo (seção `claude_code` de `configs/annotation.yaml`); se o limite
do plano acabar, para com código 75 e continua de onde parou na próxima execução.

Cada etapa gera em `data/annotations/<snapshot processado>/<etapa>/` a interface
(`label_config.xml`) e as tarefas (`tasks.json`) para o Label Studio, sem `voted_up` nem votos
de "engraçada" (anotação cega). As importações guardam a exportação sem alteração e uma tabela
com uma linha por review anotada. A concordância vai para `results/annotation_agreement/`.

## Experimentos

Parâmetros em `configs/experiments.yaml` (modelos) e `configs/annotation.yaml` (LLM).
Resultados em `results/<experimento>/<AAAAMMDD-HHMMSS>/`, cada um com manifest.

```bash
python -m steam_nlp.cli sentiment-baseline      # TF-IDF + LR/SVM/NB prevendo voted_up (teste e por jogo)
python -m steam_nlp.cli irony                   # modelo de tweets × voted_up; com o ouro, ironia anotada
ollama serve &                                   # LLM local (Qwen2.5-7B via Ollama)
python -m steam_nlp.cli llm-label --stage ouro   # rótulos do LLM no ouro (comparação) e na prata (treino)
python -m steam_nlp.cli llm-label --stage prata
python -m steam_nlp.cli annotation-sample --stage prata_extra   # mais 1.500 do treino, sem repetir a prata
python -m steam_nlp.cli llm-label --stage prata_extra
python -m steam_nlp.cli annotation-sample --stage prata_extra2  # mais 3.000, sem repetir as anteriores
python -m steam_nlp.cli llm-label --stage prata_extra2
python -m steam_nlp.cli annotation-sample --stage prata_extra3  # mais 3.000 (9.000 no total)
python -m steam_nlp.cli llm-label --stage prata_extra3
python -m steam_nlp.cli annotation-sample --stage prata_extra4  # mais 3.000 (12.000 no total)
python -m steam_nlp.cli llm-label --stage prata_extra4
python -m steam_nlp.cli bertimbau               # fine-tuning do BERTimbau na prata, previsões no teste
python -m steam_nlp.cli aspects                 # aspectos no ouro: palavras-chave, LLM, TF-IDF e BERTimbau
```

`llm-label` grava cada resposta assim que chega e continua de onde parou se for interrompido.
Os modelos treinados na prata usam juntas as etapas de `silver_stages` (`configs/experiments.yaml`).
`irony` (parte B) e `aspects` usam a importação mais recente do ouro anotado.
`bertimbau` treina uma vez e grava as previsões de todo o teste; o `aspects` só as lê. Usa a GPU
NVIDIA (`cuda`) se houver, senão a GPU do Mac (`mps`), senão a CPU. Com a prata de 3.000 reviews
leva cerca de 3 h num MacBook Air M4 e 15 min numa RTX 3070 Ti; com a de 6.000, 28 min na
RTX 3070 Ti. Numa GPU NVIDIA, `mixed_precision: true`
(`configs/experiments.yaml`) acelera e reduz a memória, mas muda um pouco os números. Depois de
importar mais anotações do ouro, basta rodar `irony` e `aspects`: o BERTimbau só precisa ser
treinado de novo se os rótulos prata mudarem.

### Estudos sobre o LLM

Scripts avulsos em `scripts/estudos_llm/`, rodados da raiz do projeto (com `PYTHONPATH=.`). Gravam
em `data/estudos_llm/`, fora das pastas oficiais de rótulos, para não mudar o que o `aspects` lê.

```bash
python scripts/estudos_llm/rotula.py qwen novo        # rotulador × prompt no ouro (qwen|opus, novo|antigo)
python scripts/estudos_llm/mede.py opus               # ouro com o prompt vigente, medindo tokens, custo e tempo
python scripts/estudos_llm/mede.py qwen 0 prata,prata_extra   # o mesmo na prata, com a potência da placa
python scripts/estudos_llm/fewshot.py opus            # LLM classificando o ouro só com exemplos da prata
python scripts/estudos_llm/registra.py                # calcula tudo e grava em results/llm_study/
python scripts/estudos_llm/bertimbau_qwen.py          # BERTimbau na prata do Qwen (3.000), comparado com a do Opus
```

## Análise exploratória

`notebooks/01_eda.ipynb` descreve a base processada mais recente (ou a indicada em
`EDA_PROCESSED_SNAPSHOT`): coleta por jogo, o que a limpeza removeu, polaridade, tamanho
dos textos, divisão treino/validação/teste e sinais auxiliares.

```bash
python -m ipykernel install --sys-prefix --name steam-nlp --display-name "steam-nlp (.venv)"  # uma vez
jupyter lab notebooks/01_eda.ipynb                                           # abrir
jupyter nbconvert --to notebook --execute --inplace notebooks/01_eda.ipynb   # reexecutar e salvar
```

`notebooks/02_taxonomia.ipynb` reúne as evidências da taxonomia de aspectos: tópicos do
LDA e frequência e coocorrência de cada aspecto por palavra-chave, só no treino.

`notebooks/03_resultados.ipynb` mostra em tabelas e gráficos a execução mais recente de
`sentiment-baseline`, `irony` e `aspects`, com as limitações ao lado dos números. Não treina nada:
depois de importar mais anotações do ouro, rode `irony` e `aspects` e reexecute o notebook.

O kernel `steam-nlp` fica registrado dentro do `.venv` (`--sys-prefix`), sem alterar os
kernels do usuário. Rode o Jupyter do próprio `.venv`, que é quem enxerga esse kernel.

## Testes

```bash
python -m pytest   # os testes de MongoDB são pulados se o banco não estiver no ar
```

## Organização

| Caminho | Conteúdo |
|---|---|
| `configs/` | parâmetros de coleta, processamento e experimentos (YAML) |
| `steam_nlp/` | código; `python -m steam_nlp.cli` é o ponto de entrada |
| `scripts/estudos_llm/` | estudos sobre o LLM: rotulador × prompt, custo e classificação só com a prata |
| `data/raw/` | exportação fiel do que foi coletado, nunca alterada |
| `data/processed/` | dados limpos, normalizados e validados |
| `data/features/` | representações numéricas usadas pelos modelos |
| `data/annotations/` | rótulos ouro (humanos) e prata (LLM) |
| `results/` | métricas, previsões e configuração de cada experimento |
