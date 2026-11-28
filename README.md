# Steam NLP

Pipeline de processamento de linguagem natural para reviews da Steam em português. Coleta as reviews
pela API da Steam, limpa e divide os dados e treina e avalia modelos para três tarefas:

- **Aspectos:** identificar de que parte do jogo a review fala (jogabilidade, desempenho, preço,
  suporte e outros, 11 ao todo) e com que polaridade (negativa, neutra ou positiva).
- **Sentimento:** prever o voto de recomendação (`voted_up`) a partir do texto.
- **Ironia:** medir onde o texto contradiz o voto e comparar com a ironia anotada à mão.

Os modelos de aspectos são treinados num conjunto **prata**, rotulado por um LLM, e avaliados num
conjunto **ouro**, anotado por uma pessoa. As abordagens comparadas vão de palavras-chave e TF-IDF a
embeddings congelados (word2vec, BERTimbau, multilingual E5), BERTimbau com ajuste fino e LLMs
(Qwen2.5-7B local e Claude).

Os resultados obtidos estão em `notebooks/03_resultados.ipynb`, e o histórico das decisões, com
contexto e números, em `PROJETO.md`.

## Requisitos

- Python 3.13.
- Opcional, conforme a etapa:
  - Docker, para o MongoDB (coleta) e o Label Studio (anotação);
  - [Ollama](https://ollama.com), para rotular com o Qwen2.5-7B local;
  - [Claude Code](https://claude.com/claude-code) instalado e logado, para rotular com o Claude;
  - GPU NVIDIA, recomendada para o ajuste fino do BERTimbau (também roda na GPU do Mac ou na CPU,
    mais devagar).

## Instalação

Linux ou macOS:

```bash
git clone <url-deste-repositório>
cd <pasta-do-repositório>
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows (PowerShell):

```powershell
git clone <url-deste-repositório>
cd <pasta-do-repositório>
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1      # se for bloqueado: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
```

Com GPU NVIDIA, instale o PyTorch com CUDA **antes** do `requirements.txt`, na mesma versão. O
`nvidia-smi` mostra a versão de CUDA aceita pelo driver; os pacotes disponíveis estão em
https://pytorch.org/get-started.

```bash
pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cu132
```

Para conferir a instalação, rode os testes. Eles não precisam de dados nem de serviços externos; os
que dependem do MongoDB são pulados se o banco não estiver no ar.

```bash
python -m pytest
```

## Configuração

Todos os parâmetros ficam em `configs/`, em YAML:

| Arquivo | Conteúdo |
|---|---|
| `scraping.yaml` | jogos, idiomas, teto de reviews por jogo e parâmetros de rede da coleta |
| `preprocessing.yaml` | regras de limpeza, filtros, detecção de idioma e divisão treino/validação/teste |
| `aspects.yaml` | taxonomia: aspectos, descrições e palavras-chave |
| `annotation.yaml` | amostras de anotação (piloto, ouro, prata) e clientes de LLM |
| `experiments.yaml` | features, modelos e hiperparâmetros de cada experimento |

Usuários e senhas do MongoDB e do Label Studio ficam num `.env`, criado a partir do modelo:

```bash
cp .env.example .env    # e preencha os valores
```

## Uso

Todas as etapas são subcomandos de `python -m steam_nlp.cli`; `--help` mostra as opções de cada um.
Cada etapa lê a saída mais recente da anterior, ou uma indicada por parâmetro (`--raw-snapshot`,
`--processed-snapshot`).

| Etapa | Comando | Precisa de |
|---|---|---|
| 1. Coleta | `scrape`, `status` | MongoDB e internet |
| 2. Exportação | `export` | MongoDB |
| 3. Processamento | `preprocess` | — |
| 4. Modelagem de tópicos | `topics` | — |
| 5. Sentimento e ironia | `sentiment-baseline`, `irony` | — |
| 6. Anotação | `annotation-sample`, `annotation-import`, `annotation-agreement` | Label Studio |
| 7. Rótulos de LLM | `llm-label` | Ollama ou Claude Code |
| 8. Ajuste fino do BERTimbau | `bertimbau` | GPU recomendada |
| 9. Avaliação de aspectos | `aspects` | conjuntos ouro e prata |

### Serviços

```bash
docker compose --env-file .env up -d                 # MongoDB e Label Studio
docker compose --env-file .env up -d label-studio    # só o Label Studio, em http://localhost:8080
docker compose --env-file .env stop
```

### Coleta, exportação e processamento

```bash
python -m steam_nlp.cli scrape                     # todos os jogos de configs/scraping.yaml
python -m steam_nlp.cli scrape --appid 730 570     # só estes jogos
python -m steam_nlp.cli scrape --max-reviews 200   # teto menor, para testar
python -m steam_nlp.cli status                     # reviews no banco e status da coleta por jogo
python -m steam_nlp.cli export                     # banco -> data/raw/<snapshot>/
python -m steam_nlp.cli preprocess                 # data/raw -> data/processed/<snapshot>_<versão>/
```

A coleta usa o endpoint `IUserReviewsService/GetAppReviews` (referência em `docs/steam_api.md`). Pode
ser repetida sem duplicar reviews e continua de onde parou se for interrompida. O processamento
remove dados pessoais do autor (mantém o `steamid`), normaliza o texto, descarta textos vazios,
curtos, em outro idioma ou duplicados e divide os jogos em treino, validação e teste, com cada jogo
inteiro numa só parte.

### Tópicos, sentimento e ironia

```bash
python -m steam_nlp.cli topics               # LDA e NMF no treino, para checar a taxonomia
python -m steam_nlp.cli sentiment-baseline   # TF-IDF + Regressão Logística, SVM linear e Naive Bayes prevendo voted_up
python -m steam_nlp.cli irony                # discordância entre o sentimento do texto e o voto
```

### Anotação

Cada etapa de `configs/annotation.yaml` gera uma amostra e os arquivos de importação para o Label
Studio. A anotação é cega: as tarefas não mostram o voto. As regras estão em
`docs/guia_anotacao.md`.

```bash
python -m steam_nlp.cli annotation-sample --stage ouro
python -m steam_nlp.cli annotation-import --stage ouro --file <exportação JSON do Label Studio>
python -m steam_nlp.cli annotation-agreement --first ouro --second reanotacao
```

### Rótulos de LLM

```bash
ollama serve                                                    # em outro terminal
ollama pull qwen2.5:7b
python -m steam_nlp.cli llm-label --stage ouro                  # Qwen2.5-7B local (padrão)
python -m steam_nlp.cli llm-label --stage prata --client claude-code --model claude-opus-5-5
```

- O cliente `claude-code` chama `claude -p` uma vez por review, sem ferramentas e numa pasta vazia;
  o consumo sai do plano da conta logada no Claude Code, sem chave de API.
- O `llm-label` grava cada resposta assim que chega. Se for interrompido, inclusive por limite de
  uso do plano (código de saída 75), continua de onde parou na próxima execução.
- A prata usada no treino é a união das etapas listadas em `silver_stages`
  (`configs/experiments.yaml`).

### BERTimbau e avaliação de aspectos

```bash
python -m steam_nlp.cli bertimbau   # ajuste fino na prata e previsões para todo o teste
python -m steam_nlp.cli aspects     # todas as abordagens avaliadas no ouro
```

- `bertimbau` treina, a partir de `neuralmind/bert-base-portuguese-cased`, um modelo de menção
  (multirrótulo) e um de polaridade, e grava as previsões. Usa a GPU NVIDIA se houver, senão a GPU
  do Mac, senão a CPU. Numa RTX 3070 Ti leva cerca de 15 minutos por 3.000 reviews de prata.
- `aspects` avalia no ouro as palavras-chave, os rótulos do LLM, o BERTimbau e os classificadores
  sobre TF-IDF e embeddings. Os embeddings são calculados uma vez e reaproveitados.

### Estudos sobre o rotulador

Scripts avulsos em `scripts/estudos_llm/`, rodados da raiz do projeto com `PYTHONPATH=.`. Gravam em
`data/estudos_llm/` e o resumo em `results/llm_study/`.

```bash
python scripts/estudos_llm/rotula.py qwen novo                 # rotulador × prompt no ouro (qwen|opus, novo|antigo)
python scripts/estudos_llm/mede.py opus                        # tokens, custo e tempo da rotulação
python scripts/estudos_llm/fewshot.py opus                     # LLM classificando o ouro só com exemplos da prata
python scripts/estudos_llm/bertimbau_qwen.py                   # BERTimbau treinado na prata do Qwen
python scripts/estudos_llm/registra.py                         # consolida tudo em results/llm_study/
```

### Notebooks

```bash
python -m ipykernel install --sys-prefix --name steam-nlp --display-name "steam-nlp (.venv)"   # uma vez
jupyter lab
```

| Notebook | Conteúdo |
|---|---|
| `01_eda.ipynb` | análise exploratória da base processada |
| `02_taxonomia.ipynb` | evidências para a taxonomia de aspectos (tópicos e palavras-chave) |
| `03_resultados.ipynb` | resultados de todos os experimentos, lidos de `results/` |

## Estrutura

```
.
├── configs/                 parâmetros de cada etapa (YAML) e listas de stopwords
├── docs/
│   ├── guia_anotacao.md     guia de anotação de aspectos, polaridade e ironia
│   └── steam_api.md         referência da API de reviews da Steam
├── notebooks/               análise exploratória, taxonomia e resultados
├── results/                 métricas, previsões e manifesto de cada execução
├── scripts/estudos_llm/     estudos avulsos sobre o rotulador
├── steam_nlp/
│   ├── cli.py               ponto de entrada de todas as etapas
│   ├── ingestion/           cliente da API da Steam e coleta para o MongoDB
│   ├── storage/             MongoDB e snapshots com manifesto
│   ├── processing/          limpeza, filtros, idioma, deduplicação e divisão
│   ├── features/            TF-IDF, embeddings, word2vec e sentimento pré-treinado
│   ├── annotation/          amostragem, Label Studio, taxonomia e rótulos de LLM
│   ├── models/              classificadores clássicos, modelagem de tópicos e BERTimbau
│   ├── evaluation/          métricas e concordância
│   └── experiments/         tópicos, sentimento, ironia, BERTimbau e aspectos
├── tests/                   testes automatizados (pytest)
├── docker-compose.yaml      MongoDB e Label Studio
├── PROJETO.md               registro de decisões e observações
└── requirements.txt         dependências com versões fixas
```

## Dados e saídas

A pasta `data/` não faz parte do repositório: ela é criada pelas etapas acima. Cada etapa grava uma
pasta nova, que não é alterada depois, com um `manifest.json` que registra a configuração usada, o
sha256 de cada arquivo e o commit do código. As etapas seguintes conferem esses hashes antes de usar
os dados.

```
data/raw/<AAAAMMDD-HHMMSS>/                exportação fiel do banco
data/processed/<snapshot raw>_<versão>/    reviews limpas e divididas
data/features/<snapshot processado>/       TF-IDF, embeddings e word2vec
data/annotations/<snapshot processado>/    amostras e rótulos ouro (humanos) e prata (LLM)
results/<experimento>/<AAAAMMDD-HHMMSS>/   métricas, previsões e manifesto
```

A pasta `results/` do repositório traz as execuções do trabalho, feitas sobre o snapshot processado
`20261109-205719_v1`; os notebooks leem dali. Uma coleta nova não reproduz essa base exatamente,
porque a Steam recebe reviews novas todos os dias.

## Reprodutibilidade

- Versões das dependências fixadas em `requirements.txt` e revisões dos modelos do Hugging Face
  fixadas em `configs/experiments.yaml`.
- Sementes fixas na divisão dos dados, nos modelos clássicos, no BERTimbau e no Qwen. Treinos em GPU
  podem variar um pouco entre máquinas e entre execuções.
- Os modelos do Claude não aceitam semente; por isso os rótulos, os prompts e as respostas ficam
  salvos junto de cada rodada.
