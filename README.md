# Aspectos, sentimento e ironia em reviews da Steam em português

Trabalho final de mineração de texto. A partir de reviews da Steam escritas em português, o projeto
identifica **de que aspecto do jogo** cada review fala (jogabilidade, desempenho, preço, suporte…),
**com que polaridade** (negativa, neutra ou positiva) e investiga **a ironia**, medida pela
discordância entre o texto e o voto de recomendação (`voted_up`).

Em resumo:

- **Base:** 65.867 reviews de 42 jogos, coletadas pela API da Steam, limpas e divididas por jogo em
  treino (31 jogos), validação (7) e teste (4), para que nenhum jogo apareça em duas partes.
- **Taxonomia:** 11 aspectos, fundamentados na literatura e checados com modelagem de tópicos
  (`configs/aspects.yaml`, `notebooks/02_taxonomia.ipynb`).
- **Rótulos:** um conjunto **ouro** de 500 reviews do teste, anotado à mão, e um conjunto **prata**
  de 12.000 reviews do treino, rotulado por um LLM (Claude Opus 5.5) com as regras do guia de
  anotação. Os modelos são treinados na prata e avaliados no ouro.
- **Abordagens comparadas:** palavras-chave, TF-IDF e embeddings congelados (word2vec, BERTimbau,
  multilingual E5) com classificadores clássicos, BERTimbau com ajuste fino e LLMs (Qwen2.5-7B local
  e Claude Opus 5.5).

## Resultados principais

Aspectos no conjunto ouro (500 reviews). F1 macro da detecção de menção, acerto de polaridade nos
aspectos encontrados e proporção de reviews com todos os aspectos e polaridades certos:

| Abordagem | F1 de menção | Polaridade | Reviews com tudo certo |
|---|---|---|---|
| Palavras-chave | 0,77 | — | — |
| TF-IDF + Regressão Logística, treinado na prata | 0,71 | 76% | 31% |
| E5 congelado + Regressão Logística, treinado na prata | 0,73 | 71% | 30% |
| Qwen2.5-7B, só com exemplos da prata | 0,74 | 90% | 38% |
| **BERTimbau com ajuste fino na prata** | **0,85** | **83%** | **49%** |
| Claude Opus 5.5, só com exemplos da prata | 0,91 | 94% | 63% |
| Claude Opus 5.5, com as regras do guia (rotulador da prata) | 0,95 | 94% | 72% |

- A qualidade do rótulo de treino decide o resultado: com as mesmas 3.000 reviews, o BERTimbau faz
  0,65 treinado nos rótulos do Qwen e 0,74 nos do Opus; com 12.000 reviews do Opus, 0,85.
- O ganho vem do ajuste fino: o mesmo BERTimbau congelado, com Regressão Logística, faz 0,65.
- O ponto fraco é a polaridade neutra (F1 de 0,27 no BERTimbau e 0,60 no próprio rotulador) e a
  polaridade dentro das reviews irônicas.
- Prever o voto a partir do texto (TF-IDF + Regressão Logística) chega a 0,87 de F1 macro no teste;
  onde o texto contradiz o voto há cerca de quatro vezes mais ironia anotada.

Ressalvas importantes: o ouro foi anotado por uma pessoa e revisado olhando as divergências com o
Opus, então o 0,95 do Opus é um teto otimista (0,78 contra o ouro de antes da revisão); cada
configuração foi treinada uma vez. A discussão completa está em `PROJETO.md` (decisões D025 a D029,
observações O007 a O012).

## Onde está cada coisa

| Caminho | Conteúdo |
|---|---|
| `notebooks/03_resultados.ipynb` | todos os resultados em tabelas e gráficos, a partir de `results/`; o melhor ponto de partida |
| `PROJETO.md` | registro do processo: cada decisão (Dnnn) e observação (Onnn) com contexto, alternativas e números |
| `docs/guia_anotacao.md` | guia de anotação: aspectos, polaridades, ironia e as regras de cada caso |
| `notebooks/01_eda.ipynb`, `notebooks/02_taxonomia.ipynb` | análise exploratória da base e evidências da taxonomia |
| `results/` | métricas, previsões e manifesto de cada execução (configuração, hashes das entradas e commit) |
| `configs/` | todos os parâmetros: coleta, limpeza, taxonomia, anotação, LLMs e modelos (YAML) |
| `steam_nlp/` | código; `python -m steam_nlp.cli` é o ponto de entrada de todas as etapas |
| `scripts/estudos_llm/` | estudos sobre o rotulador: modelo × regras, custo e LLM lendo só a prata |
| `tests/` | testes automatizados (pytest) |
| `docs/steam_api.md` | referência da API de reviews da Steam usada na coleta |

## Dados

A pasta `data/` **não está no repositório**: são as reviews coletadas, os rótulos e as
representações calculadas (cerca de 600 MB). Os resultados em `results/` e os notebooks, já
executados, permitem ler e conferir todos os números sem os dados. Para refazer os experimentos, é
preciso coletar a base de novo (seção [Pipeline completo](#pipeline-completo)); como a Steam recebe
reviews novas todos os dias, a base nova não será idêntica à usada aqui (snapshot processado
`20261109-205719_v1`).

Cada etapa grava uma pasta nova e imutável, com um `manifest.json` que registra a configuração, o
sha256 de cada arquivo e o commit do código; as etapas seguintes conferem esses hashes antes de usar
os dados.

```
data/raw/<AAAAMMDD-HHMMSS>/                exportação fiel do banco, nunca alterada
data/processed/<snapshot raw>_<versão>/    reviews limpas e divididas
data/features/<snapshot processado>/...    TF-IDF, embeddings e word2vec, calculados uma vez
data/annotations/<snapshot processado>/    amostras e rótulos: ouro (humano) e prata (LLM)
results/<experimento>/<AAAAMMDD-HHMMSS>/   métricas, previsões e manifesto
```

## Instalação

Requer Python 3.13. GPU é opcional: o BERTimbau usa GPU NVIDIA (`cuda`) se houver, senão a GPU do Mac
(`mps`), senão a CPU.

Linux ou macOS:

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1      # se for bloqueado: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
```

Com GPU NVIDIA, instale o PyTorch com CUDA **antes** do `requirements.txt`, na mesma versão (o
`nvidia-smi` mostra a versão de CUDA que o driver aceita):

```bash
pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cu132
```

Testes (não precisam de dados; os de MongoDB são pulados se o banco não estiver no ar):

```bash
python -m pytest
```

Notebooks:

```bash
python -m ipykernel install --sys-prefix --name steam-nlp --display-name "steam-nlp (.venv)"   # uma vez
jupyter lab notebooks/03_resultados.ipynb
```

## Pipeline completo

As etapas, na ordem. Cada uma lê a saída mais recente da anterior (ou a indicada por parâmetro) e
os parâmetros vêm de `configs/`.

| Etapa | Comando | Precisa de |
|---|---|---|
| 1. Coleta | `scrape`, `status` | MongoDB (Docker) e internet |
| 2. Exportação | `export` | MongoDB |
| 3. Processamento | `preprocess` | — |
| 4. Tópicos | `topics` | — |
| 5. Sentimento e ironia | `sentiment-baseline`, `irony` | — (a parte B da ironia usa o ouro) |
| 6. Anotação | `annotation-sample`, `annotation-import`, `annotation-agreement` | Label Studio (Docker) |
| 7. Rótulos de LLM | `llm-label` | Ollama (Qwen) ou Claude Code (Opus) |
| 8. BERTimbau | `bertimbau` | GPU recomendada |
| 9. Aspectos | `aspects` | ouro, prata e, se houver, as previsões do BERTimbau |

Todos os comandos são `python -m steam_nlp.cli <comando>`; `--help` mostra as opções de cada um.

### Serviços externos

MongoDB (coleta) e Label Studio (anotação) sobem pelo `docker-compose.yaml`, com usuário e senha no
`.env`:

```bash
cp .env.example .env                                 # preencha usuários e senhas
docker compose --env-file .env up -d                 # MongoDB e Label Studio
docker compose --env-file .env up -d label-studio    # só o Label Studio, em http://localhost:8080
```

Os rótulos de LLM usam um de dois clientes (seções `llm` e `claude_code` de
`configs/annotation.yaml`):

- **Ollama** (padrão): Qwen2.5-7B local, com temperatura 0 e semente fixa. Rode `ollama serve` e
  `ollama pull qwen2.5:7b` antes.
- **Claude Code** (`--client claude-code`): chama `claude -p`, a CLI do Claude Code instalada e
  logada, uma vez por review, sem ferramentas e numa pasta vazia. O consumo sai do plano da conta
  logada, sem chave de API. Os modelos do Claude não aceitam semente: a reprodutibilidade vem dos
  rótulos e respostas salvos em `data/annotations/`.

### 1 a 3. Coleta, exportação e processamento

```bash
python -m steam_nlp.cli scrape                     # todos os jogos de configs/scraping.yaml
python -m steam_nlp.cli scrape --max-reviews 200   # teto menor, para testar
python -m steam_nlp.cli status                     # reviews no banco e status da coleta por jogo
python -m steam_nlp.cli export                     # banco -> data/raw/<snapshot>/
python -m steam_nlp.cli preprocess                 # raw mais recente -> data/processed/<snapshot>_<versão>/
```

- A coleta usa o endpoint `IUserReviewsService/GetAppReviews` (detalhes em `docs/steam_api.md`).
  Rodar de novo é seguro: nada duplica e a coleta continua de onde parou. Ctrl+C interrompe sem
  perder o que já foi gravado.
- O processamento (`steam_nlp/processing/`, parâmetros em `configs/preprocessing.yaml`) achata o JSON
  da API (dados pessoais do autor saem; fica só o `steamid`), normaliza o texto sem tirar caixa,
  emoji e pontuação, descarta textos vazios, curtos, de outro idioma e duplicados, e divide os jogos
  em treino, validação e teste (`StratifiedGroupKFold`, semente 42). O `report.json` diz quanto cada
  regra removeu.

### 4 e 5. Tópicos, sentimento e ironia

```bash
python -m steam_nlp.cli topics               # LDA e NMF no treino, para checar a taxonomia
python -m steam_nlp.cli sentiment-baseline   # TF-IDF + Regressão Logística, SVM e Naive Bayes prevendo voted_up
python -m steam_nlp.cli irony                # discordância entre o sentimento do texto e o voto
```

### 6. Anotação

Amostras e arquivos do Label Studio para cada etapa de `configs/annotation.yaml` (`piloto`, `ouro`,
`reanotacao` e as etapas da prata). A anotação é cega: as tarefas não mostram o voto nem os votos
de "engraçada". Regras em `docs/guia_anotacao.md`.

```bash
python -m steam_nlp.cli annotation-sample --stage ouro
python -m steam_nlp.cli annotation-import --stage ouro --file <exportação JSON do Label Studio>
python -m steam_nlp.cli annotation-agreement --first ouro --second reanotacao
```

### 7. Rótulos de LLM (prata)

A prata é formada pelas etapas `prata`, `prata_extra` e `prata_extra2` a `prata_extra4` (1.500,
1.500 e 3.000 reviews cada), sorteadas do treino sem repetir as anteriores. As etapas usadas no
treino são as de `silver_stages` em `configs/experiments.yaml`.

```bash
python -m steam_nlp.cli annotation-sample --stage prata
python -m steam_nlp.cli llm-label --stage prata --client claude-code --model claude-opus-5-5
python -m steam_nlp.cli llm-label --stage ouro  --client claude-code --model claude-opus-5-5   # comparação no ouro
python -m steam_nlp.cli llm-label --stage ouro                                                 # Qwen2.5-7B (Ollama)
```

O `llm-label` grava cada resposta assim que chega e, se for interrompido (inclusive por limite de uso
do plano, com código de saída 75), continua de onde parou na próxima execução.

### 8 e 9. BERTimbau e avaliação de aspectos

```bash
python -m steam_nlp.cli bertimbau   # ajuste fino na prata e previsões para todo o teste
python -m steam_nlp.cli aspects     # todas as abordagens avaliadas no ouro
```

- `bertimbau` treina dois modelos a partir de `neuralmind/bert-base-portuguese-cased` (menção,
  multirrótulo; polaridade, com o par aspecto e review) e grava as previsões; o `aspects` só as lê.
  Numa RTX 3070 Ti leva cerca de 15 minutos por 3.000 reviews de prata. Parâmetros na seção
  `bertimbau` de `configs/experiments.yaml`; `mixed_precision: true` acelera em GPU NVIDIA, mas muda
  um pouco os números.
- `aspects` avalia no ouro as palavras-chave, os rótulos do LLM, o BERTimbau e os 16 classificadores
  sobre TF-IDF e embeddings (`aspect_classification` em `configs/experiments.yaml`). Os embeddings
  são calculados uma vez e guardados em `data/features/`.
- Depois de importar mais anotações do ouro, basta rodar `irony` e `aspects` de novo; o BERTimbau só
  precisa de novo treino se a prata mudar.

### Estudos sobre o rotulador

Scripts avulsos em `scripts/estudos_llm/`, rodados da raiz do projeto com `PYTHONPATH=.`. Gravam em
`data/estudos_llm/`, fora das pastas oficiais de rótulos, e o resumo em `results/llm_study/`
(observações O009 a O012 do `PROJETO.md`).

```bash
python scripts/estudos_llm/rotula.py qwen novo                 # rotulador × prompt no ouro (qwen|opus, novo|antigo)
python scripts/estudos_llm/mede.py opus                        # ouro com o prompt vigente, medindo tokens, custo e tempo
python scripts/estudos_llm/mede.py qwen 0 prata,prata_extra    # o mesmo na prata, com a potência da placa
python scripts/estudos_llm/fewshot.py opus                     # LLM classificando o ouro só com exemplos da prata
python scripts/estudos_llm/registra.py                         # calcula tudo e grava em results/llm_study/
python scripts/estudos_llm/bertimbau_qwen.py                   # BERTimbau na prata do Qwen, comparado com a do Opus
```

## Reprodutibilidade

- Versões das dependências fixadas em `requirements.txt` e revisões dos modelos do Hugging Face
  fixadas em `configs/experiments.yaml`.
- Sementes fixas na divisão dos dados, nos modelos clássicos, no BERTimbau e no Qwen. Treinos em GPU
  não são idênticos bit a bit entre máquinas nem entre execuções: dois treinos iguais do BERTimbau
  diferiram em 0,008 de F1 macro.
- Os rótulos do Claude não são reprodutíveis bit a bit; duas rodadas com o mesmo prompt coincidiram
  em 98,75% das marcações. Por isso os rótulos, os prompts e as respostas ficam salvos junto de cada
  rodada.
