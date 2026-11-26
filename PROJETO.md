# Registro do processo

Histórico de decisões e experimentos. O projeto antigo (`../trabalho-final`) é a
fonte do plano conceitual (`plano_projeto_pln_steam.md`) e dos achados de coleta e
limpeza; seu `PROJETO.md` registra as decisões D001 a D004 e as observações O001 e
O002 que fundamentaram as regras herdadas aqui.

## Decisões

### Decisão D001 — Reimplementação do zero, com o projeto antigo como fonte de requisitos

**Contexto:**
O projeto antigo tinha coleta, export, limpeza e EDA funcionando sobre 302.113
reviews de 45 jogos, mas a implementação estava difícil de reproduzir: parâmetros
espalhados entre argparse, constantes e uma lista Python; saídas com nomes fixos
sobrescritas a cada execução; nenhum registro dos parâmetros usados; nenhum teste;
uma função de limpeza que concentrava normalização, filtros, seleção de colunas e
relatório.

**Alternativas consideradas:**
- Refatorar o código antigo.
- Reimplementar do zero, preservando requisitos funcionais e achados.

**Decisão:**
Reimplementar do zero. Preservados: estratégias de coleta (seção 3 de
`docs/steam_api.md` antigo), regras e limiares de limpeza validados (D002 e D003
antigas), achados da EDA (O001, O002) e o plano conceitual.

**Estado:**
Válida.

### Decisão D002 — Escopo: plano completo

**Contexto:**
Foram avaliados três escopos: (A) o plano completo, com anotação humana, rótulos
de LLM, BERTimbau e sumarização; (B) um recorte sem anotação, com classificação de
`voted_up`, modelagem de tópicos e experimento de ironia; (C) B mais uma anotação
reduzida por uma pessoa.

**Decisão:**
Escopo A, por decisão do autor. B e C registrados em `docs/trabalhos_futuros.md`.
O LLM usado para rótulos prata e para a comparação com o modelo ajustado será
open source e executado localmente.

**Consequência:**
O hardware disponível (Apple M4, 16 GB de RAM, ~10 GB livres em disco em
03/11/2026) comporta inferência de um modelo de 7B quantizado e fine-tuning do
BERTimbau base, mas não fine-tuning LoRA de um 7B para a sumarização. Essa etapa
exigirá modelo menor ou GPU externa; decisão adiada para a fase de sumarização.

**Estado:**
Válida.

### Decisão D003 — Recoleta do zero com a lista de jogos de 03/11/2026

**Contexto:**
O banco antigo tinha 45 jogos; a lista em `games.py` havia sido revista em
03/11/2026 (42 jogos, 13 nunca coletados, 16 dos coletados fora) para seguir o
plano: metade mista ou negativa, jogos com review bombing e jogos sem PT-BR. As
reviews antigas estavam na versão sobrescrita pela última coleta e com campos de
controle injetados no documento.

**Alternativas consideradas:**
- Migrar as reviews antigas para o novo esquema.
- Recoletar do zero.

**Decisão:**
Recoletar do zero, com a lista de 03/11/2026 (`configs/scraping.yaml`), teto
uniforme de 3.000 reviews por jogo e apenas `language=brazilian`. A coleta em
inglês (experimento comparativo de ironia) fica para depois. O banco antigo foi
usado só para investigar a coleta (O001) e será descartado.

**Motivo:**
Procedência limpa dos dados e validação do coletor novo em escala real. O teto
uniforme evita que poucos jogos dominem a base, como no projeto antigo (5 jogos
somavam metade das reviews).

**Consequência:**
Os números registrados no projeto antigo deixam de valer para a base nova.

**Estado:**
Válida.

### Decisão D004 — Review coletada novamente substitui a versão anterior; snapshots congelam o bruto

**Contexto:**
A fase "topo" da coleta relê reviews já gravadas, e `votes_up`, `votes_funny` e
`comment_count` mudam com o tempo; 8,1% das reviews antigas tinham sido editadas
pelo autor. Foram avaliadas três opções: guardar só a primeira versão, substituir
pela última ou guardar todas as versões.

**Decisão:**
Substituir pela última versão recebida, por decisão do autor. O documento no Mongo
separa o `payload` (a review exatamente como veio da API, nunca editado) dos
metadados de coleta (`appid`, `language`, `first_collected_at`,
`last_collected_at`).

**Consequência:**
O conteúdo do Mongo muda entre coletas. A reprodutibilidade passa a depender do
export para `data/raw/<snapshot>/`, que nunca é sobrescrito e registra em
`manifest.json` contagens e hash dos arquivos. Processamentos e experimentos
registram de qual snapshot partiram.

**Estado:**
Válida.

### Decisão D005 — Arquitetura da reimplementação

**Decisão:**
Aprovada em 03/11/2026:
- Pacote `steam_nlp/` (antes `src/`), com `cli.py` dentro, para que
  `python -m steam_nlp.cli` funcione sem instalação.
- Raw em Parquet com o payload em uma coluna JSON (texto), mais colunas de
  metadados. Alternativa descartada: colunas aninhadas, cuja inferência de schema
  quebra com campos raros (`hardware`, `reactions`).
- Processamento em módulos com uma etapa cada: `flatten`, `cleaner`, `filters`,
  `language`, `deduplication`, `split`, coordenados por `pipeline`.
- Texto processado mantém caixa e alongamento: BERTimbau é *cased*, e caixa alta e
  alongamento são sinais de ironia (D003 antiga). O TF-IDF converte para
  minúsculas internamente.
- Saídas versionadas em diretórios por snapshot, cada uma com `manifest.json`
  (config usada, hash da entrada, contagens, commit).
- `data/annotations/` para rótulos ouro e prata, que não derivam das camadas
  anteriores.
- Controle de coleta (cursor, status, `query_summary`) em collection própria, fora
  dos dados.
- Mongo exposto só em `127.0.0.1` e sem senha padrão (no antigo: `0.0.0.0` e
  `admin/admin` como fallback).
- Dependências com versão fixa, adicionadas na fase que as utiliza. No projeto
  antigo, versões com `>=` deixaram entrar o pandas 3, cuja troca de motor de regex
  atribuiu motivo errado a 262 descartes.

**Estado:**
Válida.

### Decisão D006 — Coletor: retomada, critério de completude e testes

**Contexto:**
Reimplementação da coleta (`steam_nlp/ingestion/`) preservando a estratégia em duas
fases do coletor antigo (topo até emendar com o banco; fundo a partir do cursor
salvo) e corrigindo a causa da O001.

**Decisão:**
- Página vazia é pedida de novo `empty_page_retries` vezes (3, com 10 s de espera)
  antes de ser aceita, exceto quando o banco já tem o total informado pela Steam.
- "complete" exige pelo menos `completeness_ratio` (99%) do `total_reviews` da
  Steam; página vazia longe do total deixa o jogo "interrupted", retomado na
  próxima execução.
- Se o cursor salvo não devolve nada logo na retomada, ele é descartado e a
  próxima coleta recomeça do topo (protege contra a hipótese, não verificada, de
  cursor que expira).
- Redirecionamento da Steam interrompe a coleta inteira (O002); o cliente não
  segue redirecionamentos.
- `--appid` só aceita jogos do `configs/scraping.yaml` (no antigo, appids fora da
  lista eram coletados), para que tudo no banco seja reproduzível pelo config.
- O teto é verificado por página e pode ser ultrapassado em até uma página
  (até 99 reviews), como no coletor antigo.
- Testes: a estratégia é testada com uma Steam simulada e armazenamento em memória;
  o `mongodb.py`, contra o MongoDB local num banco `steam_nlp_test`, pulado se o
  banco estiver fora do ar. Alternativa descartada: `mongomock`, uma dependência a
  mais que não reproduz o MongoDB com fidelidade.

**Estado:**
Válida.

### Decisão D007 — Export do banco para snapshots imutáveis em data/raw

**Contexto:**
Com a substituição do payload a cada coleta (D004), o banco muda entre execuções;
o export precisa ser o ponto fixo dos experimentos. O export antigo achatava
campos, convertia tipos, descartava dados pessoais e sobrescrevia
`data/reviews_<idioma>.parquet` a cada execução.

**Decisão:**
- `export` copia o banco inteiro para `data/raw/<AAAAMMDD-HHMMSS>/`, com o
  payload numa coluna JSON (D005). Nenhuma transformação; achatamento, tipos e
  remoção de dados pessoais ficam para `processing/flatten.py`.
- O snapshot é escrito num diretório temporário e só recebe o nome final quando
  completo; snapshot existente nunca é sobrescrito; banco sem reviews não gera
  snapshot.
- Ordem fixa (jogo, recommendationid), para que dois exports do mesmo banco
  tenham o mesmo conteúdo.
- `collection_state.parquet` também é exportado: o `query_summary` (total e
  score da Steam por jogo) é dado recebido da API e é usado na análise.
- `manifest.json` com contagens por jogo, sha256 de cada arquivo, o
  `scraping.yaml` vigente no momento do export e o commit do código.
  `verify_snapshot` recalcula os hashes, para que as etapas seguintes detectem
  arquivo alterado.
- Removidas, em relação ao export antigo, as opções `--appid`, `--language` e
  `--format json`: o raw é sempre o banco inteiro, e a seleção de jogos ou
  idiomas passa a ser feita no processamento, onde fica registrada.

**Limitação conhecida:**
O `scraping.yaml` registrado é o do momento do export; se a coleta foi feita em
várias execuções com configurações diferentes, os parâmetros de cada execução
estão só no `last_run` de `collection_state`.

**Estado:**
Válida.

### Decisão D008 — Processamento: regras herdadas, colunas e saída

**Contexto:**
Reimplementação da limpeza do projeto antigo (D002 e D003 antigas) em módulos de
uma etapa, com os limiares em `configs/preprocessing.yaml`.

**Decisão:**
- Regras e ordem herdadas: sem letra nem dígito; menos de 5 palavras; escrita não
  latina (> 50% das letras) e idioma estrangeiro (lingua restrita a PT/EN/ES,
  confiança ≥ 0,9); duplicata exata ignorando caixa e pontuação, mantendo a mais
  antiga. A regra antiga "idioma" foi separada em `escrita_nao_latina` e
  `idioma_estrangeiro` para o relatório distinguir as duas causas.
- Textos com menos de `min_words_for_detection` palavras não passam pelo detector e
  ficam `undetermined`, sem descarte (requisito de tratar textos curtos). Com o
  filtro de 5 palavras antes, o valor 5 não tem efeito hoje.
- Limpeza nova em relação ao antigo: remoção de caracteres invisíveis e de
  controle, mantendo o ZWJ (`\u200d`), que compõe emojis. Na base antiga, 208
  reviews (0,07%) tinham esses caracteres.
- Sem remoção de HTML, apesar do requisito inicial: inspeção da base antiga
  encontrou zero entidades HTML e 174 ocorrências de "<...>", todas títulos de
  checklist (`----<Gameplay>----`), que são texto. A marcação real é BBCode (0,61%),
  removida.
- Sem conversão para minúsculas e sem normalização de alongamento (D005).
- `steamid` do autor mantido como veio, sem hash, por decisão do autor; nome,
  avatar, link do perfil e status não entram no processed.
- Colunas quase sempre nulas no antigo (> 97%: `developer_response`,
  `timestamp_dev_responded`, `hardware`, `deck_playtime_at_review`, detalhe de
  `reactions`) ficam só no raw.
- Duplicatas descartadas registram `duplicate_of`, a review mantida, para permitir
  analisar copypasta entre jogos.
- O raw de entrada tem os hashes conferidos antes do uso; a saída nunca sobrescreve
  outra e registra no manifest o snapshot raw de origem, com seus hashes, e a
  config usada.

**Estado:**
Válida.

### Decisão D009 — Divisão treino/validação/teste por jogo, gravada no processed

**Contexto:**
O plano exige split por jogo: a EDA antiga (O002 antiga) mostrou que os termos
mais positivos são específicos de cada jogo, e um split aleatório por review deixa
o modelo aprender o jogo em vez do sentimento. A D003 antiga tinha adiado a
segregação; nesta reimplementação ela foi adotada.

**Observação:**
Teste nas 158.594 reviews antigas processadas (45 jogos), com 7 partes:
`GroupKFold` deixou a validação com 3,4% de negativas e nenhum jogo misto, contra
9,0% no treino; `StratifiedGroupKFold` estratificado por `voted_up` deixou 7,6% /
7,9% / 7,3% (treino / validação / teste), com jogos mistos em validação (2 de 7) e
teste (3 de 5).

**Alternativas consideradas:**
- `GroupKFold` (sugestão do autor): agrupa por jogo, mas não estratifica.
- `StratifiedGroupKFold` estratificado por `voted_up`.
- Estratificar os jogos pelo score da Steam (positivo × misto).
- Gravar a divisão num comando `split` separado, em `data/splits/`, com
  parâmetros no `experiments.yaml`.
- Recalcular a divisão em cada etapa a partir da seed, sem gravar.

**Decisão:**
`StratifiedGroupKFold` com grupos = `appid`, estratificação por `voted_up`, 7
partes e seed 42: parte 0 é teste, parte 1 é validação e as demais são treino
(~71/14/14). A divisão é a última etapa do `preprocess` e fica gravada nas colunas
`split` e `fold` do processed; descartadas e jogos recebem a parte do seu jogo.
Os parâmetros ficam no `preprocessing.yaml`, e não no `experiments.yaml`.

**Motivo:**
A divisão precisa ser fixa antes da anotação: os rótulos ouro saem só do teste, e
recalcular a divisão em cada etapa poderia mudá-la sem aviso (outra versão do
scikit-learn, outra lista de jogos) e levar reviews anotadas para o treino. Gravada
no processed, ela tem a mesma rastreabilidade das regras de limpeza; mudá-la é
mudar a `version`. O `fold` permite validação cruzada entre as partes que não são
de teste.

**Consequência:**
- As partes equilibram número de reviews, não de jogos: na base antiga, com 5
  jogos concentrando metade das reviews, o teste ficou com 5 jogos e a validação
  com 7. Com o teto uniforme de 3.000 da coleta nova, as duas contagens devem ficar
  próximas.
- Por decisão do autor, a sobreposição de autores entre as partes não é medida
  nem tratada neste trabalho, até segunda ordem.

**Estado:**
Válida.

### Decisão D010 — Migração da coleta para IUserReviewsService/GetAppReviews

**Contexto:**
O endpoint `store.steampowered.com/appreviews` foi descontinuado e redireciona
para a home da loja (O002, revisada). O substituto documentado é
`api.steampowered.com/IUserReviewsService/GetAppReviews/v1/` (seção "Migrating from
/appreviews" de `partner.steamgames.com/doc/webapi/IUserReviewsService`). O autor
testou o endpoint com 2 requisições de 3 reviews de Stardew Valley em PT-BR.

**Observação:**
Diferenças em relação ao endpoint antigo, verificadas em 03/11/2026 (teste do autor
e 2 requisições de conferência):
- Parâmetros num JSON em `input_json`; `language` virou `languages` (lista).
- `filter`, `purchase_type` e `review_type` viraram números. `filter`: 0 Helpful,
  1 Recent, 2 Updated, 3 Funny; Helpful tem o problema do antigo `all` (cursor
  nunca termina).
- `purchase_type`: 0 Steam (padrão), 1 All, 2 NonSteamPurchase. Sem mandar 1, as
  reviews de quem ativou o jogo por chave externa somem sem aviso; no antigo, o
  padrão era trazer todas.
- `review_type`: 0 All; os totais do `query_summary` só vêm com 0 e na primeira
  página.
- A resposta vem dentro de `response`, sem o campo `success`; traz também
  `total_matching`.
- `recommendationid` veio como texto; `weighted_vote_score` passou a ser número.
- Nas 300 primeiras reviews coletadas pelo endpoint novo não vieram
  `author.num_games_owned`, `app_release_date` nem `reactions` (todos presentes no
  antigo); `hardware` veio em 22, `author.deck_playtime_at_review` em 1;
  `refunded` virou campo documentado.
- Segundo a documentação, chamadas sem chave recebem 429 ao passar do limite e
  podem ser respondidas por um cache de até 10 minutos.

**Alternativas consideradas:**
- Para o filtro no config: trocar `review_filter` pelo número do enum, ou manter
  o nome (`recent`) e converter no cliente.
- Para as colunas que o endpoint novo não envia: mantê-las no processed (sempre
  vazias) ou removê-las.

**Decisão:**
- `steam_client.py` passou a chamar o GetAppReviews com `input_json`,
  `purchase_type=1`, `review_type=0` e `languages=[idioma]`, e devolve ao coletor
  o conteúdo de `response`. Resposta sem o objeto `response` é erro. Retry, pausa
  mínima, detecção de redirecionamento e tratamento de resposta não JSON foram
  mantidos; `fetch_app_details` não mudou.
- `review_filter` continua com nome (`recent`/`updated`) no config e o cliente
  converte para o enum. Os filtros aceitos vêm do próprio cliente, e o coletor
  valida contra eles.
- `recommendationid` é convertido para texto ao virar `_id` (cobre o caso de vir
  como número); o payload guarda o valor como veio.
- `author_num_games_owned`, `app_release_date` e `reactions_total` saíram do
  processed (altera a lista de colunas da D008). Continuam no raw caso apareçam.
- O coletor (`collector.py`) não mudou: as chaves que ele lê (`reviews`, `cursor`,
  `query_summary`) são as mesmas dentro de `response`.

**Motivo:**
Manter o nome no config deixa o enum como detalhe do cliente e preserva a chave do
estado de coleta no banco (`<appid>:<idioma>:recent`), então coletas já iniciadas
continuam de onde pararam. As colunas removidas ficariam sempre vazias, e
`reactions_total` daria 0 para todas as reviews, o que seria lido como "nenhuma
reação" e não como "campo ausente".

**Consequência:**
Teste real em 03/11/2026, Stardew Valley com teto 200: 2 páginas de 100, status
`target_reached`, `total_reviews` 97.954 e score "Overwhelmingly Positive" gravados.
O estado anterior do jogo (`interrupted`, da tentativa no endpoint antigo) não
impediu a coleta. Com teto 300, a retomada leu uma página do topo (sem reviews
novas) e mais 100 a partir do cursor salvo, sem duplicatas: a retomada pelo
cursor funciona no endpoint novo. As 300 reviews passaram pelo `flatten` com as 26
colunas preenchidas e os tipos esperados.

**Estado:**
Válida.

### Decisão D011 — Manter a divisão atual e registrar a composição do teste como limitação

**Contexto:**
Na primeira base real (O003), a divisão da D009 deixou o teste com 4 jogos (11,7% das reviews),
todos RPGs de ação (Dragon's Dogma 2, Elden Ring, Hades, New World), sem jogo sem PT-BR e com o
New World respondendo por 66% das negativas do teste.

**Alternativas consideradas:**
- Manter a divisão e registrar a limitação.
- Fixar critérios estruturais antes de qualquer modelo (por exemplo, pelo menos 6 jogos e um jogo
  sem PT-BR no teste) e usar a primeira seed que os cumpra.
- Dividir por grupos de jogos (mistos, sem PT-BR) com uma divisão própria.

**Decisão:**
Manter a divisão da D009 (`preprocessing.yaml` v1), por decisão do autor.

**Consequência:**
Limitações a reportar na avaliação e no relatório:
- O conjunto ouro, que sai só do teste, não terá reviews de jogo sem PT-BR; o aspecto
  LOCALIZACAO não terá avaliação no ouro.
- Os resultados na classe negativa refletem sobretudo o New World; a avaliação deve trazer os
  números por jogo do teste, para que isso fique visível.
- O teste não tem jogos de tiro, esporte ou simulação; resultados não devem ser generalizados para
  esses gêneros sem ressalva.
- Com 4 jogos, a comparação por jogo tem pouca base para detectar memorização do vocabulário do
  jogo.

**Estado:**
Válida.

### Decisão D012 — Modelagem de tópicos: técnicas, stopwords e features

**Contexto:**
Pelo plano, antes da anotação é preciso verificar se os 11 aspectos cobrem o que aparece nas
reviews. A modelagem de tópicos agrupa as reviews por palavras que aparecem juntas, sem rótulos;
uma pessoa classifica cada tópico como aspecto, "não é aspecto" ou candidato a aspecto novo.

**Alternativas consideradas:**
- Técnicas: LDA, NMF e BERTopic. BERTopic lida melhor com textos curtos (mediana de 19
  palavras), mas exige PyTorch e um modelo de embeddings.
- Stopwords: Snowball/NLTK (~200 palavras), spaCy (~400, exige o pacote) e stopwords-iso
  (560, um arquivo JSON). Nenhuma cobre escrita sem acento, abreviações de internet ("vc",
  "pq", "pra") nem palavras do domínio ("jogo", "steam").
- Acentos: gerar variantes sem acento das stopwords, ou remover acentos de texto e stopwords.

**Decisão:**
- LDA (sobre contagens) e NMF (sobre TF-IDF), no scikit-learn, com 8, 11, 15 e 20 tópicos;
  BERTopic só se os tópicos ficarem pouco interpretáveis.
- Só as reviews de treino: nada de validação e teste orienta a taxonomia.
- stopwords-iso como base, por decisão do autor, versionada em `configs/stopwords/` (commit
  84249b7, licença MIT), mais uma lista do projeto (`stopwords_dominio.txt`) com palavras do
  domínio, abreviações e palavras de apoio que sobraram entre as mais frequentes do treino
  depois da base. Palavras de avaliação genérica (melhor, recomendo, ruim, divertido) foram
  mantidas: formam o tópico de opinião sem aspecto, que o guia de anotação prevê ("jogo ruim"
  não tem aspecto).
- Acentos removidos do texto e das stopwords dentro do vetorizador (`strip_accents`), o que
  também junta grafias de palavras de conteúdo ("otimização"/"otimizacao"). Os tópicos mostram
  as palavras sem acento.
- Só palavras de 2 ou mais letras, sem números; palavras e pares; termo em pelo menos 20 reviews
  e em no máximo 50%. Vocabulário e IDF ajustados só no treino.
- As stopwords valem só para os tópicos: a stopwords-iso inclui "não", "bom", "mal" e "nada",
  que carregam polaridade e não devem ser removidas nos modelos de sentimento.
- Coerência NPMI e diversidade implementadas no projeto (alternativa descartada: a biblioteca
  gensim só para isso). Servem de apoio; a escolha do número de tópicos é humana.
- Nova pasta `steam_nlp/experiments/`: coordena cada experimento (lê snapshots, gera ou
  reaproveita features, roda modelos, grava resultados), como o `pipeline.py` faz no
  processamento. `models/` e `features/` não leem nem gravam arquivos.
- Conjuntos de features gravados em `data/features/<snapshot processado>/<nome>/` e
  reaproveitados; se parâmetros ou arquivos de stopwords mudarem, a execução para e exige outro
  nome. Resultados em `results/topic_modeling/<data-hora>/`, com manifest.

**Revisão (10/11/2026):**
Depois de uma execução completa (LDA e NMF com 8, 11, 15 e 20 tópicos no treino), o autor decidiu
não fazer a modelagem de tópicos neste trabalho e seguir com a taxonomia do plano. Foi removido
tudo o que esta decisão criou: `configs/experiments.yaml`, `configs/stopwords/`, o conteúdo de
`features/tfidf.py` (voltou a ser o arquivo vazio do esqueleto), `models/topic_modeling.py`,
`steam_nlp/experiments/`, o comando `topics`, os testes, as features em `data/features` e os
resultados em `results/`. A etapa, o que foi observado nessa execução e quando retomá-la estão
em `docs/trabalhos_futuros.md`.

**Revisão (10/11/2026, retomada):**
No mesmo dia, o autor pediu a volta da etapa para revisar os aspectos antes da anotação: mudar a
taxonomia depois de anotar exige reanotar (D013). O código foi restaurado sem mudanças; a nova
execução (`results/topic_modeling/20261110-140024`) reproduziu exatamente as métricas da primeira.

**Estado:**
Válida (retomada). Achados em O004; decisões sobre os aspectos em D013.

### Decisão D013 — Taxonomia de aspectos versão 2: os 11 do plano mais SUPORTE

**Contexto:**
O plano define 11 aspectos para a anotação multirrótulo. Mudar a taxonomia depois da anotação
exige reanotar: adicionar um aspecto obriga a reler todas as reviews, porque não marcar um aspecto
também é informação ("não fala disso"). A revisão foi feita antes da anotação, com duas evidências
do treino: os tópicos do LDA (O004) e a frequência e coocorrência de cada aspecto por palavra-chave
(`notebooks/02_taxonomia.ipynb`).

**Observação (palavras-chave de `configs/aspects.yaml`, treino, 48.641 reviews):**

| aspecto | % reviews | % negativas | jogos com 1%+ (de 31) |
|---|---|---|---|
| NARRATIVA | 15,5 | 13,8 | 29 |
| JOGABILIDADE | 14,5 | 19,1 | 31 |
| DESEMPENHO | 14,0 | 41,3 | 30 |
| COMUNIDADE | 13,8 | 33,7 | 31 |
| ARTE | 11,2 | 15,6 | 31 |
| BUGS | 9,2 | 46,6 | 30 |
| DIFICULDADE | 8,8 | 19,7 | 31 |
| PRECO | 8,4 | 30,5 | 31 |
| CONTEUDO | 8,0 | 26,4 | 30 |
| SUPORTE | 5,7 | 52,5 | 30 |
| MONETIZACAO | 4,3 | 37,1 | 27 |
| LOCALIZACAO | 1,8 | 32,7 | 14 |

46,4% das reviews não têm palavra-chave de nenhum aspecto. Maior sobreposição entre aspectos
(Jaccard): JOGABILIDADE × NARRATIVA 0,32, JOGABILIDADE × ARTE 0,29, NARRATIVA × ARTE 0,25,
DESEMPENHO × BUGS 0,19. A base de comparação é de 21,4% de negativas no treino.

**Decisões por aspecto:**

- **Criado: SUPORTE (suporte e decisões da desenvolvedora).** O maior tópico do LDA com 15
  tópicos (12% das reviews) reúne reclamações contra a empresa: decisões da desenvolvedora,
  launcher obrigatório da EA, suporte que não resolve, banimento injusto, abandono, "só pensam em
  dinheiro". Com 20 tópicos, aparecem também banimentos do VAC e "jogo arruinado pela
  desenvolvedora em busca de lucro". Nenhum dos 11 aspectos cobre isso: MONETIZACAO é cobrança
  concreta, BUGS e DESEMPENHO são o problema técnico em si. Por palavra-chave, 5,7% das reviews e
  52,5% de negativas, o aspecto mais negativo, presente em 30 dos 31 jogos. Ficaram de fora das
  palavras-chave os nomes de empresa (quase sempre elogio ou citação neutra, 33% de negativas
  numa amostra) e "atualização" (mistura conteúdo novo, falta de atualização e BIOS).
- **NARRATIVA e ARTE: mantidos separados, embora juntos nos tópicos.** Os tópicos 13 e 10 do LDA
  misturam história, personagens, gráficos e trilha sonora porque as reviews elogiosas listam tudo
  junto. É coocorrência de vocabulário, não confusão de conceito: o Jaccard de 0,25 fica abaixo de
  JOGABILIDADE × NARRATIVA (0,32), que ninguém propõe juntar, e a polaridade por aspecto do plano
  depende da separação ("os gráficos salvam esse desastre" é ARTE positiva numa review negativa).
- **DESEMPENHO e BUGS: mantidos separados, com regra de fronteira.** 40% das reviews com palavra
  de BUGS também têm palavra de DESEMPENHO, e "trava" é ambíguo. Mas o Jaccard é 0,19, os dois são
  frequentes (14,0% e 9,2%) e indicam ações diferentes (otimizar × corrigir). Regra: lentidão,
  queda de FPS e travamento momentâneo são DESEMPENHO; o jogo fechar, dar erro ou quebrar a
  progressão é BUGS; "trava" sem outra pista é DESEMPENHO.
- **PRECO e MONETIZACAO: mantidos separados.** Jaccard 0,11; objetos diferentes (o preço do jogo
  base × cobranças dentro do jogo).
- **LOCALIZACAO: mantido, apesar de raro.** Não virou tópico, tem 1,8% das reviews e só 14 jogos
  com 1% ou mais, e o teste não tem jogo sem PT-BR (D011). Fica porque é uma das motivações
  centrais do plano e há 886 reviews de treino com palavra-chave, o que permite sobreamostrar para
  rótulos prata e treino. A avaliação no ouro continua limitada (D011).
- **DIFICULDADE: mantido.** O tópico próprio é pequeno (1,1%), mas o tópico de chefes e Dark Souls
  e as palavras-chave (8,8%, presente nos 31 jogos) mostram o tema. As palavras "fácil" e "difícil"
  superestimam a frequência ("fácil de aprender").
- **JOGABILIDADE, CONTEUDO, COMUNIDADE e MONETIZACAO: mantidos, com definição ajustada.**
  COMUNIDADE passa a incluir explicitamente a experiência de jogar com amigos (os tópicos de
  cooperação são grandes e majoritariamente positivos), além de servidores, matchmaking, cheaters
  e toxicidade. CONTEUDO inclui mods e o conteúdo trazido por atualizações. DESEMPENHO inclui
  requisitos impostos pelo anti-cheat (TPM, secure boot). Anti-cheat ineficaz (cheaters) é
  COMUNIDADE; banimento injusto ou política de anti-cheat é SUPORTE.
- **Nenhum aspecto removido nem fundido.** Nenhum par passou de 0,32 de Jaccard e todos aparecem
  em pelo menos 1,8% das reviews.

**Decisão:**
Taxonomia versão 2 em `configs/aspects.yaml`: 12 aspectos, cada um com nome, o que abrange,
regras de fronteira e palavras-chave. As palavras-chave servem para sobreamostrar a amostra de
anotação, não como rótulo. O arquivo é a fonte única para o guia de anotação, a amostragem, o
prompt do LLM e os modelos.

**Consequência:**
- O guia de anotação precisa de três regras além das fronteiras do arquivo: reviews em formato de
  checklist (marcam vários aspectos com caixinhas; a opção marcada indica a polaridade); letras de
  música, hinos e histórias inventadas não têm aspecto, mas são candidatas a linguagem não literal;
  opinião genérica ("jogo ruim", "recomendo demais") não tem aspecto.
- A taxonomia pode ser revista até o fim da rodada de calibração da anotação. Sinais para rever:
  Kappa abaixo de 0,4 com divergência sobre em qual aspecto um comentário entra, muitas reviews
  com conteúdo concreto anotadas sem aspecto, ou aspecto sem exemplos suficientes na amostra.
  Depois da calibração, mudar aspectos exige reanotar.

**Estado:**
Válida.

### Decisão D014 — Anotação por um anotador, no Label Studio

**Contexto:**
O plano previa três anotadores, com concordância medida por Kappa de Cohen e Alfa de
Krippendorff, para validar o guia e o conjunto ouro.

**Decisão:**
Por decisão do autor, a anotação é feita por uma pessoa só, no Label Studio. A anotação com três
pessoas foi registrada em `docs/trabalhos_futuros.md`.

**Consequência:**
- Não há concordância entre pessoas para medir a confiabilidade do ouro; a limitação deve constar
  do relatório.
- A rodada de calibração continua útil como piloto: serve para ajustar o guia e, até o fim dela,
  a taxonomia (D013).
- O ouro também serve de referência para validar os rótulos prata do LLM; sem a concordância
  humano-humano, a comparação perde o termo de referência que o plano usava.

**Estado:**
Válida.

### Decisão D015 — Desenho da anotação: amostras, interface e controle de qualidade

**Contexto:**
Com a taxonomia versão 2 (D013), um anotador (D014) e o Label Studio escolhidos, faltava o desenho
das amostras, da interface e do fluxo de arquivos. Aprovado pelo autor em 10/11/2026.

**Decisão:**
- **Label Studio 1.23.2 via Docker**, no mesmo `docker-compose.yaml`, acessível só em
  `127.0.0.1:8080`. Alternativa descartada: instalar pelo pip no `.venv`, que traz muitas
  dependências e arrisca as versões fixadas.
- **Fluxo pela interface, sem API.** O Label Studio 1.23 desativa por padrão os tokens de API
  antigos (`LABEL_STUDIO_USER_TOKEN` passou a dar 401), e o fluxo não precisa deles: o projeto gera
  `label_config.xml` e `tasks.json`, o anotador importa e exporta pela interface, e
  `annotation-import` lê a exportação JSON. O token foi retirado do compose e do `.env`.
- **Interface gerada do `configs/aspects.yaml`:** aspectos em múltipla escolha, polaridade
  (POS/NEG/NEU) visível só para o aspecto marcado, ironia (sim/não, obrigatória) e campo livre
  "não coube em nenhum aspecto". O aspecto é gravado pelo código (`alias`) e mostrado com o nome.
- **Anotação cega:** tarefas e amostras não levam `voted_up` nem votos de "engraçada".
- **Amostras** (`configs/annotation.yaml`, seed 42): piloto de 100 reviews da validação (ajusta o
  guia e, até o fim dele, a taxonomia, sem usar o teste); ouro de 500 do teste; reanotação de 50
  sorteadas do ouro. Piloto e ouro: 60% sorteadas de forma proporcional a jogo × voted_up e 40% de
  cota dividida igualmente entre LOCALIZACAO, MONETIZACAO, SUPORTE e BUGS (por palavra-chave) e
  reviews com votos de "engraçada" (exemplos de ironia); o que faltar numa categoria vai para o
  sorteio. Cada review guarda o estrato, e o manifest guarda escolhidas e disponíveis por estrato,
  para corrigir o desvio da cota ao estimar a frequência dos aspectos.
- **Reviews com mais de 300 palavras ficam fora das amostras** (3,7% do teste), para a anotação ser
  viável, com o custo de um pequeno viés contra reviews negativas, que são mais longas.
- **Controle de qualidade com um anotador:** reanotação cega das 50 reviews pelo menos uma semana
  depois do ouro, com Kappa de Cohen intra-anotador por menção de aspecto, polaridade e ironia
  (`evaluation/agreement.py`), que depois serve também para comparar humano × LLM.
- **Arquivos:** amostras em `data/annotations/<snapshot processado>/<etapa>/`, nunca sobrescritas;
  importações em `<etapa>/imports/<data-hora>/` com a exportação guardada sem alteração; se a
  taxonomia mudar entre a amostra e a importação, a importação avisa.

**Observação:**
- Validação com o Label Studio real: a interface gerada passou na validação dele, as 100 tarefas
  do piloto foram importadas, e uma exportação de teste foi lida sem problemas. Por padrão, a
  exportação JSON só traz as tarefas já anotadas; a importação compara com a amostra e informa as
  que faltam. A exportação de teste (textos fictícios) virou fixture dos testes.
- Amostras do snapshot `20261109-205719_v1`: o ouro tem 40 reviews de LOCALIZACAO (de 91
  disponíveis no teste com até 300 palavras, apesar de o teste não ter jogo sem PT-BR, D011) e
  ficou com New World 168, Dragon's Dogma 2 146, Hades 105, Elden Ring 81: as cotas de SUPORTE e
  MONETIZACAO puxam reviews do New World.

**Consequência:**
O guia (`docs/guia_anotacao.md`) acrescenta duas regras que o plano não tinha, a revisar no piloto:
polaridade equilibrada no mesmo aspecto vira `NEU` com comentário, e em review irônica a polaridade
segue a intenção do autor, não o sentido literal. Cerca de 650 reviews para um anotador (100 + 500
+ 50).

**Estado:**
Válida.

### Decisão D016 — Sem reanotação, por prazo

**Contexto:**
A entrega (anotação, modelos e resultados) passou a ser no dia seguinte, 11/11/2026. A reanotação
da D015 exigia pelo menos uma semana de intervalo depois do ouro.

**Alternativas consideradas:**
- Não reanotar e registrar a limitação.
- Reanotar no mesmo dia, ao fim do ouro: o Kappa sairia inflado pela memória das próprias
  respostas, e custaria cerca de 40 minutos.

**Decisão:**
Não reanotar, por decisão do autor. Registrado em `docs/trabalhos_futuros.md`. A amostra
`reanotacao` e o comando `annotation-agreement` continuam no projeto (este último também serve para
comparar humano × LLM).

**Consequência:**
Com um anotador (D014) e sem reanotação, não há medida da confiabilidade dos rótulos ouro; a
limitação deve constar do relatório.

**Estado:**
Substituída pela D023 (reanotação feita em 18/11/2026).

### Decisão D017 — Recorte por prazo e desenho dos experimentos

**Contexto:**
Entrega no dia seguinte (11/11/2026) com anotação, modelos e resultados (D016). O plano previa
ainda rótulos prata de 3.000 reviews, BERTimbau e sumarização. Aprovado pelo autor em 10/11/2026.

**Decisão:**
- **Recorte:** fine-tuning do BERTimbau e sumarização (camada 3) foram para trabalhos futuros; a
  prata caiu para 1.500 reviews. O piloto ficou com as 100 reviews (o autor preferiu não reduzir)
  e a taxonomia foi congelada (D013), para não refazer o projeto do ouro.
- **Ouro entregue aos poucos:** a amostra já está embaralhada, então as reviews anotadas na ordem
  das tarefas formam um subconjunto com a mesma composição; os experimentos usam a importação mais
  recente.
- **Baseline de sentimento** (`sentiment-baseline`): prever o voted_up com TF-IDF e Regressão
  Logística, SVM linear e Naive Bayes (ComplementNB), `class_weight` balanceado. Vocabulário próprio,
  sem stopwords e com palavras de uma letra e números, porque "não", "nada", "mal", o "n" de
  "n recomendo" e "10/10" carregam polaridade. Hiperparâmetro pelo F1 macro na validação, modelo
  treinado no treino, avaliado uma vez no teste e por jogo.
- **LLM local:** Ollama 0.40 com Qwen2.5-7B-Instruct (quantizado, 4,7 GB), instalado pelo Homebrew
  com aprovação do autor; o servidor roda como processo da sessão, não como serviço do sistema.
  Prompt montado do `aspects.yaml` e das regras do guia, quatro exemplos fictícios, saída restrita
  por schema JSON, temperatura 0 e seed fixa. Cada aspecto precisa vir com o trecho da review que o
  menciona, e aspecto sem trecho no texto é descartado. A resposta é limitada a 400 tokens.
  Rótulos gravados a cada review, com retomada.
- **Experimento de ironia** (`irony`): modelo de sentimento treinado em tweets
  (`pysentimiento/bertweet-pt-sentiment`, commit fixo 7266128, uso acadêmico) aplicado ao teste;
  discordância com o voted_up comparada com a do baseline de domínio, por votos de "engraçada" e por
  jogo; com o ouro, ironia anotada × discordância e desempenho nas reviews irônicas.
- **Aspectos** (`aspects`): palavras-chave, LLM direto no ouro e TF-IDF + Regressão Logística
  treinada na prata (menção e polaridade por aspecto, C = 1 fixo por falta de validação com
  rótulos de aspecto), avaliados contra o ouro por aspecto e nas reviews irônicas.

**Observação:**
- Primeira versão do prompt, testada em 5 reviews do ouro: o LLM listava aspectos não citados como
  NEU (numa review, seis aspectos). Essas 5 respostas foram descartadas e o ajuste do prompt passou
  a usar o piloto (validação), para não ajustar o LLM no conjunto em que ele é avaliado. Uma regra
  explícita ("nunca use NEU para aspecto não citado") reduziu, mas não eliminou, o problema; exigir
  o trecho de evidência eliminou os aspectos inventados nas 10 reviews do piloto testadas.
- A primeira execução completa parou após 24 reviews: uma requisição passou de 180 s, porque o
  modelo, sem limite de tamanho, repetia texto até encher o contexto. Correção: limite de 400 tokens
  e estouro de tempo contado como tentativa falha. Velocidade real: ~10 s por review no ouro
  (reviews longas e resposta com trechos), contra 3,7 s no teste inicial.
- Na prata, a execução parou na review 635 (`227514163`): o modelo entrou em repetição e o Ollama
  0.40.16 abortou a resposta com HTTP 500 (`prediction aborted, token repeat limit reached`), erro
  que o rotulador não tratava. Correção: erro do servidor conta como tentativa falha, como o estouro
  de tempo. Com temperatura 0 a repetição se repete nas tentativas, e a review fica registrada como
  erro no `report.json` e fora da prata.
- O modelo de tweets normalizava emojis com a biblioteca `emoji`, que não foi instalada; aqui os
  emojis passam sem conversão.

**Consequência:**
Os resultados de aspectos e a parte B da ironia dependem de quanto do ouro estiver anotado na
entrega; o número de reviews anotadas acompanha cada resultado.

**Estado:**
Válida.

### Decisão D018 — Resultados com 100 das 500 reviews do ouro, por prazo

**Contexto:**
Na véspera da entrega (10/11/2026) o autor tinha anotado 100 das 500 reviews do ouro (importação
`ouro/imports/20261110-232510`, sem problemas). Anotar as outras 400 não cabia no prazo.

**Decisão:**
Os resultados de aspectos e a parte B da ironia usam só essas 100 reviews. As outras 400 continuam
na amostra, sem anotação, e o LLM já as rotulou (os rótulos do LLM nas 500 ficam guardados, mas só as
100 com rótulo humano entram na avaliação). Decisão do autor, por tempo.

**Verificação do subconjunto:**
- São as tarefas 1 a 100 na ordem do Label Studio, sem pulos. Como a amostra foi embaralhada (D015),
  elas formam um subconjunto da amostra sem escolha do anotador.
- Composição próxima da amostra inteira: 56% proporcional e 44% de cotas (BUGS 10, MONETIZACAO 11,
  SUPORTE 11, LOCALIZACAO 5, votos de engraçada 7), contra 61% e 39% nas outras 400.
- 13 irônicas, 24 sem aspecto; todo aspecto tem de 5 (LOCALIZACAO) a 23 menções.

**Consequência:**
- As métricas por aspecto têm muita variância: com 5 menções, cada review muda a revocação em 20
  pontos. Comparações entre abordagens só valem quando a diferença é grande e consistente entre
  aspectos.
- A parte B da ironia se apoia em 13 reviews irônicas: indica a direção do efeito, não o tamanho.
- Sinais para desconfiar desta decisão estão em `docs/trabalhos_futuros.md`, seção "Completar o
  conjunto ouro".
- A abordagem de palavras-chave é favorecida: 44 das 100 reviews entraram pelas cotas de
  palavra-chave. Por decisão do autor, os aspectos são reportados por enquanto só nas 100 reviews, com
  essa limitação escrita junto do resultado; separar as 56 proporcionais fica como alternativa.
- O piloto (100 reviews da validação) não foi anotado. Serviu só para ajustar o prompt do LLM
  (D017); o guia não foi calibrado num piloto humano antes do ouro.

**Atualização (16/11/2026):**
O autor continuou anotando depois da entrega: os resultados passaram a usar a importação
`ouro/imports/20261116-204053`, com 399 reviews, e depois a `ouro/imports/20261116-214808`, com 400
reviews e marcações revistas (O005). As regras desta decisão continuam valendo
(resultados na importação mais recente, palavras-chave reportadas no ouro inteiro com a limitação).

**Atualização (17/11/2026):**
O ouro foi completado: importação `ouro/imports/20261117-204350`, 500 de 500 reviews (O006). O recorte
para 100 deixa de valer; continuam valendo as palavras-chave reportadas no ouro inteiro, com a
limitação da amostra por cotas.

**Estado:**
Substituída: os resultados usam as 500 reviews do ouro (O006).

### Decisão D019 — BERTimbau treinado na prata, avaliado no ouro sem novo treino

**Contexto:**
O fine-tuning do BERTimbau, modelo principal do plano, tinha ficado para trabalhos futuros
(D017). O autor pediu para adiantar o que pudesse ser feito com os dados atuais e reavaliado
quando houver mais reviews do ouro anotadas (12/11/2026).

**Decisão:**
- **Dois modelos** (`steam_nlp/models/bertimbau.py`), cada um partindo do
  `neuralmind/bert-base-portuguese-cased` (revisão fixa `94d69c9`, licença MIT):
  - menção: uma saída por aspecto (multirrótulo), perda BCE com `pos_weight` por aspecto
    (negativos / positivos), limiar 0,5;
  - polaridade: o par (nome do aspecto, review) como duas sentenças, NEG/NEU/POS, perda com
    peso por classe.
- **Parâmetros do plano:** lr 2e-5, batch 16, 4 épocas, 256 tokens, aquecimento linear em 10%
  dos passos, seed 42 (`configs/experiments.yaml`, seção `bertimbau`).
- **Validação:** não há rótulo humano de aspecto fora do teste. 15% dos jogos da prata (5 de 31)
  ficam fora do treino para escolher a melhor época, pelo F1 macro contra os rótulos do LLM.
- **Treinar uma vez, avaliar sempre:** o comando `bertimbau` grava as previsões de todo o teste
  (`results/bertimbau/`); o `aspects` só as lê, como quarta abordagem, quando a execução usou o
  mesmo snapshot e os mesmos rótulos prata. Mais anotações do ouro não exigem novo treino.
- **Disco:** os pesos treinados não são gravados, só as previsões.

**Observação (primeira execução, `results/bertimbau/20261112-215618`, MPS, ~1 h):**
- Prata: 1.142 reviews no treino, 330 na validação. Menção: F1 macro na validação 0,39 → 0,49,
  ainda subindo na 4ª época (melhor época 4). Polaridade: 0,65 → 0,70 (melhor época 3).
- No ouro (100 reviews, `results/aspects/20261112-215715`): F1 macro de menção **0,47**, abaixo de
  TF-IDF na prata (0,52), LLM (0,57) e palavras-chave (0,74, favorecidas pela amostra, D018).
- O motivo é excesso de menções: 3,7 por review no teste, contra 1,8 do anotador no ouro.
  Revocação alta (0,6 a 0,9 em quase todos os aspectos) e precisão baixa (0,05 a 0,7). O
  `pos_weight` desloca as probabilidades para cima e o limiar 0,5 não compensa.
- Polaridade boa quando o aspecto está certo: acurácia de 0,72 a 1,0 em 10 dos 12 aspectos.
- Na primeira carga, o transformers baixou em segundo plano a conversão para safetensors de
  outra revisão (`refs/pr/5`), sem usá-la; o cache foi limpo e a carga passou a usar
  `use_safetensors=False`.

**Segunda execução: limiar por aspecto (`results/bertimbau/20261113-002030`, aprovada pelo autor):**
- O limiar de menção de cada aspecto passou a ser escolhido na validação da prata (o maior F1
  entre 0,05 e 0,95; empate fica com o mais próximo de 0,5), nunca no ouro. A ideia veio depois de
  ver a primeira execução no ouro, por isso as duas ficam reportadas. As probabilidades do teste
  passaram a ser gravadas, para estudar limiares sem treinar de novo.
- Limiares escolhidos entre 0,45 (COMUNIDADE) e 0,75 (NARRATIVA, BUGS).
- O treino não é idêntico ao da primeira execução (o MPS não é determinístico: F1 de validação
  por época um pouco diferente). Para isolar o efeito do limiar, as duas regras foram comparadas
  nas mesmas probabilidades: F1 macro de menção no ouro 0,464 com limiar fixo e 0,464 por aspecto.
  A precisão sobe (0,36 → 0,41) e a revocação cai (0,74 → 0,62); menções por review no ouro
  4,2 → 3,2, contra 1,9 do anotador. No `aspects` (`results/aspects/20261113-002051`): **0,46**.
- O limite parece estar na prata: o LLM marca 2,3 aspectos por review na prata e 2,5 no ouro,
  contra 1,9 do anotador, e o BERTimbau aprende essa densidade; limiares escolhidos contra os
  rótulos do LLM a reproduzem. O teto do modelo treinado na prata é a concordância LLM × humano
  (Kappa 0,48).
- O download em segundo plano da conversão para safetensors continuou com `use_safetensors=False`:
  ele vem de uma thread que o transformers abre ao carregar um `.bin`. A carga passou a definir
  `DISABLE_SAFETENSORS_CONVERSION`; os pesos usados nas duas execuções são os do `pytorch_model.bin`
  da revisão fixa (o carregamento pelo PR só ocorre na revisão `main`).

**Consequência:**
O BERTimbau fica como a quarta abordagem do `aspects`, com a execução mais recente (limiar por
aspecto). Melhorar o modelo depende de rótulos de treino mais próximos do humano, não de ajuste de
limiar (docs/trabalhos_futuros.md).

**Estado:**
Válida.

### Decisão D020 — Prata com 3.000 reviews: etapa `prata_extra`

**Contexto:**
O plano previa 3.000 reviews na prata, reduzidas a 1.500 (D017). O autor pediu para verificar se
mais rótulos prata e um novo treino eram necessários e, se fossem, fazê-los (16/11/2026).

**Evidência (sem usar o ouro):**
Curva de aprendizado do TF-IDF + Regressão Logística na prata, avaliada nos mesmos 5 jogos de
validação da D019, contra os rótulos do LLM (F1 macro de menção): 25% da prata 0,19; 50% 0,32;
75% 0,39; 100% (1.142 reviews) 0,43. A curva ainda sobe, e o F1 de menção do BERTimbau na
validação subia até a última época. Mais prata deve aproximar os modelos treinados do próprio LLM
(0,54 no ouro, contra 0,46 dos modelos). Não deve passar do LLM: o teto continua sendo a
concordância LLM × humano.

**Decisão:**
- Nova etapa `prata_extra` (`configs/annotation.yaml`): 1.500 reviews do treino, com as mesmas
  regras de amostragem e cotas, excluindo as reviews da `prata` (`exclude_stages`). A amostra
  original fica intacta e os 1.472 rótulos dela são reaproveitados.
- `silver_stages: [prata, prata_extra]` em `configs/experiments.yaml`: `aspects` e `bertimbau`
  juntam os rótulos das duas etapas (`workflow.silver_labels`, que recusa review repetida).
- Mesmo LLM, prompt e parâmetros da prata original (`configs/annotation.yaml`, seção `llm`).
- O BERTimbau é treinado de novo na prata combinada; a validação continua sendo de 15% dos jogos.
  A execução anterior (prata de 1.500) continua em `results/bertimbau/`, e o `aspects` só usa uma
  execução feita com as mesmas etapas da prata.

**Observação (16/11/2026):**
- Rótulos: 1.479 das 1.500 reviews da `prata_extra` (21 falharam: o modelo entrou em repetição e
  o Ollama recusou a resposta). Prata combinada: 2.951 reviews.
- BERTimbau (`results/bertimbau/20261117-015506`, MPS, ~2 h): 2.289 reviews no treino e 662 na
  validação, nos mesmos 5 jogos da D019. Menção: F1 macro na validação 0,40 → 0,54 (antes 0,49),
  ainda subindo na 4ª época. Polaridade: 0,65 → 0,73 (antes 0,72). Limiares por aspecto entre
  0,4 (CONTEUDO) e 0,8 (NARRATIVA).
- No ouro (400 reviews revisadas, `results/aspects/20261117-015526`), F1 macro de menção:

  | Abordagem | Prata de 1.472 | Prata de 2.951 |
  |---|---|---|
  | Palavras-chave | 0,71 | 0,71 |
  | LLM | 0,54 | 0,54 |
  | TF-IDF na prata | 0,46 | **0,50** |
  | BERTimbau na prata | 0,46 | **0,50** |

  O TF-IDF melhora em 11 dos 12 aspectos; o BERTimbau em 8 (cai em CONTEUDO, 0,63 → 0,52).
  Acurácia média de polaridade quando o aspecto coincide: TF-IDF 0,73 → 0,75, BERTimbau
  0,80 → 0,83 (LLM 0,88).
- O excesso de menções continua: 3,2 (TF-IDF) e 3,4 (BERTimbau) aspectos por review no ouro,
  contra 2,5 do LLM e 1,7 do anotador.
- A previsão se confirmou: mais prata aproximou os dois modelos do LLM (diferença de 0,08 para
  0,04), sem passar dele. A diferença restante e a densidade de menções vêm dos rótulos do LLM.

**Estado:**
Válida.

### Decisão D021 — BERTimbau com 8 épocas

**Contexto:**
Com a prata combinada (D020), o F1 de menção na validação da prata ainda subia na 4ª época
(0,40 → 0,54), assim como na D019. O autor aprovou treinar com mais épocas (17/11/2026).

**Decisão:**
- `epochs: 8` em `configs/experiments.yaml` (seção `bertimbau`), no lugar das 4 do plano. Os demais
  parâmetros ficam iguais; o aquecimento continua em 10% dos passos, agora de 8 épocas.
- A melhor época continua sendo escolhida na validação da prata (os mesmos 5 jogos), contra os
  rótulos do LLM, então épocas a mais não pioram o modelo escolhido.
- A execução de 4 épocas (`results/bertimbau/20261117-015506`) fica guardada; o `aspects` usa a mais
  recente feita com a mesma prata.

**Observação (`results/bertimbau/20261117-195830`, MPS, ~4 h):**
- Menção: F1 macro na validação por época 0,41; 0,48; 0,55; 0,59; 0,59; 0,59; 0,59; 0,60 (melhor
  época 8, mas quase estável a partir da 5ª). Com 4 épocas tinha chegado a 0,54. Polaridade: 0,65 →
  0,75 (antes 0,73).
- No ouro (400 reviews, `results/aspects/20261117-195856`), F1 macro de menção **0,54** (antes 0,50),
  empatado com o LLM (0,54) e acima do TF-IDF (0,50). Sobe muito em BUGS (0,51 → 0,65), LOCALIZACAO
  (0,57 → 0,68), SUPORTE (0,47 → 0,55) e NARRATIVA (0,69 → 0,76); nos outros fica a ±0,04. Passa o
  LLM em JOGABILIDADE, NARRATIVA, BUGS e LOCALIZACAO.
- Acurácia média de polaridade quando o aspecto coincide: 0,84 (antes 0,83; LLM 0,88; TF-IDF 0,75).
- Continua marcando aspectos demais: 3,3 por review, contra 1,7 do anotador (precisão média 0,45,
  revocação 0,77).
- O MPS não é determinístico (D019), então parte da diferença pode ser variação de treino; a
  subida também aparece na validação da prata, que não usa o ouro.
- Mais épocas devem ajudar pouco: a validação já estava quase estável. O BERTimbau chegou ao nível
  do LLM que gerou seus rótulos, o teto esperado para quem treina na prata.

**Estado:**
Válida.

### Decisão D022 — Taxonomia versão 3: BUGS absorvido por DESEMPENHO

**Contexto:**
Depois da apresentação, o professor pediu a fundamentação dos aspectos na literatura. Não há
taxonomia padrão de aspectos para reviews de jogos; cada trabalho define a sua. Comparando os 12
aspectos com os conjuntos usados em trabalhos anteriores, todos têm correspondente, e as diferenças
são de granularidade. A maior delas: Panagiotopoulos, Giannakopoulos e Liapis (2019, resumo de
reviews da Steam) põem *bug, crash, lag, server* num único aspecto Performance, e a base de aspectos
de reviews da Steam do Hugging Face (não revisada por pares) junta bug e desempenho em Technical. A
D013 tinha mantido DESEMPENHO e BUGS separados, com regra de fronteira.

**Observação (sobre resultados existentes, juntando as menções; script fora do projeto):**
- No ouro, 19 reviews marcam os dois aspectos; só 2 com polaridades diferentes.
- Kappa intra-anotador (D023): DESEMPENHO 0,83 e BUGS 0,65 separados; 0,86 juntos.
- F1 de menção do LLM no ouro: qwen2.5 0,46 (DESEMPENHO) e 0,51 (BUGS) → 0,55 juntos; qwen3:8b
  (experimento fora do trabalho oficial) 0,76 e 0,64 → 0,82. O LLM marcava DESEMPENHO 218 vezes
  contra 75 do anotador: boa parte do erro era a fronteira entre os dois.
- O F1 macro geral quase não muda (+0,01), por ser um aspecto em 12. No BERTimbau, BUGS isolado
  (0,76 com a prata do qwen3) ficava acima do aspecto juntado (0,72).

**Alternativas consideradas:**
- Manter 12 aspectos e reportar a junção só como análise de sensibilidade.
- Juntar com um código novo (TECNICO).
- Juntar mantendo o código DESEMPENHO (escolhida pelo autor).

**Decisão:**
Aprovada pelo autor em 18/11/2026.
- `configs/aspects.yaml` versão 3: 11 aspectos. DESEMPENHO ("Desempenho e defeitos técnicos") passa
  a cobrir lentidão e defeitos, com as palavras-chave dos dois; o campo `merged` registra
  `BUGS: DESEMPENHO`.
- As anotações já feitas (ouro, reanotação) e o piloto, anotado com a mesma interface da versão 2,
  continuam guardados como foram feitos, com `aspect_BUGS`. A junção é aplicada na leitura
  (`steam_nlp/annotation/taxonomy.py`), na importação, na concordância, no `aspects` e no
  `bertimbau`. Polaridade juntada: a única polaridade com julgamento entre as partes; POS com NEG
  vira NEU (regra 4 do guia).
- Rótulos de LLM e previsões antigas, com 12 aspectos, também são juntados na leitura; a prata nova
  (D024) já sai com 11.
- A cota de amostragem de BUGS em `configs/annotation.yaml` passa para DESEMPENHO; as amostras
  existentes foram criadas com a versão 2, como registram os seus manifestos.

**Justificativa dos aspectos (para o relatório):**
Base dedutiva na formulação de categorias de aspecto do SemEval ABSA (Pontiki et al., 2016) e nos
conjuntos de aspectos de trabalhos com reviews da Steam (Panagiotopoulos et al., 2019; a base do
Hugging Face); revisão indutiva por LDA/NMF e frequência no corpus (D013, O004); aspectos
específicos do corpus com evidência de frequência (LOCALIZACAO, por ser PT-BR; SUPORTE, 3º mais
frequente no ouro, com 90 menções). Lin et al. (2019, *Empirical Software Engineering*) sustenta a
regra de que opinião genérica sobre o jogo não tem aspecto (categoria "Not helpful"). Divergências
de granularidade a declarar: ARTE junta visual e som (a literatura costuma separar); DIFICULDADE e
CONTEUDO aparecem dentro de Gameplay em parte dos trabalhos. Referências citadas só depois de
conferidas no texto original.

**Consequência:**
Resultados anteriores, com 12 aspectos, não são comparáveis diretamente com os novos. Recalculados
com 11 sobre as mesmas previsões (`results/aspects/20261118-170728`): F1 macro de menção keywords
0,70, LLM 0,55, TF-IDF 0,51, BERTimbau 0,54 (este com previsões de um modelo treinado com 12
aspectos, juntadas na leitura). Concordância ouro × reanotação recalculada em
`results/annotation_agreement/20261118-170723` (Kappa médio de menção 0,85).

**Estado:**
Válida.

### Decisão D023 — Reanotação de 50 reviews do ouro

**Contexto:**
A D016 deixou o ouro sem medida de confiabilidade. Com o prazo estendido, a reanotação cega das 50
reviews de `reanotacao` (todas do ouro) ficou possível com o intervalo de pelo menos uma semana da
D015 (ouro em 11/11/2026, reanotação em 18/11/2026), em projeto separado do Label Studio.

**Decisão:**
Reanotar, por decisão do autor (18/11/2026).

**Observação (`results/annotation_agreement/20261118-161550`, taxonomia versão 2):**
- Kappa médio de menção 0,83 (de 0,65 em BUGS a 1,0 em DIFICULDADE e LOCALIZACAO); ironia:
  concordância 0,96, Kappa 0,73.
- Os LLMs ficam bem abaixo (Kappa médio de menção qwen2.5 0,46; qwen3:8b 0,58 no experimento): há
  espaço para um rotulador melhor, e o erro deles não é ruído do ouro.
- CONTEUDO: 0,73 intra-anotador contra 0,40 dos LLMs. A baixa concordância dos modelos vem de o
  prompt não transmitir o critério, não de o aspecto ser instável para o anotador.
- Por aspecto, os valores dependem de poucas reviews (2 ou 3 em BUGS, COMUNIDADE e MONETIZACAO);
  reportar o Kappa médio e tratar os demais como indicativos. Uma review (220444334) ficou com
  JOGABILIDADE sem polaridade.

**Consequência:**
O relatório deve declarar que a medida é de consistência de um anotador consigo mesmo (repete os
próprios vieses, tende a ser maior que a concordância entre anotadores) e que a memória da primeira
anotação pode inflá-la.

**Estado:**
Válida.

### Decisão D024 — Prata nova rotulada pelo Claude Opus 5.5 via Claude Code, prompt calibrado no piloto

**Contexto:**
A prata do qwen2.5:7b marca aspectos demais (2,5 por review contra 1,65 do anotador). Um experimento
fora do trabalho oficial com o qwen3:8b subiu o LLM no ouro de 0,54 para 0,65 e o BERTimbau de 0,54
para 0,58, mas o BERTimbau ficou abaixo do LLM que o rotulou. O autor propôs rotular a prata com o
Claude. Não há chave de API; o autor tem o plano Max 5x.

**Alternativas consideradas:**
- Script com a API da Anthropic (lote com 50% de desconto): o mais padrão, mas exige chave e
  cobrança à parte.
- O Claude Code rotulando em lotes numa conversa: critério muda entre lotes, acesso ao repositório
  (inclusive ao ouro), registro fraco.
- `claude -p` (Claude Code sem interface) uma vez por review, com o plano (escolhida).

**Decisão:**
Aprovada pelo autor em 18/11/2026.
- `llm-label --client claude-code`: `ClaudeCodeClient` em `llm_labeler.py` roda `claude -p` com o
  prompt e o schema do Ollama, `--safe-mode` (sem plugins, hooks nem configurações do usuário), sem
  ferramentas, sem sessão salva e numa pasta temporária vazia. Exemplos vão no fim do prompt de
  sistema (o `claude -p` recebe uma mensagem só). Limite de uso do plano interrompe a execução; a
  seguinte continua do progresso salvo.
- Modelo `claude-opus-5-5`, esforço `medium` (seção `claude_code` de `configs/annotation.yaml`);
  outros modelos só se for preciso. Os modelos atuais não aceitam temperatura nem semente: a
  reprodutibilidade vem dos rótulos e das respostas salvos.
- O autor anota o piloto (100 reviews, fora do teste) como conjunto de desenvolvimento para calibrar
  o prompt, com poucas variantes; o ouro fica inteiro para o teste.

**Observação (teste com 4 reviews do piloto, fora de `data/`):**
Custo equivalente em API informado pelo Claude Code, por review: Haiku 5.5 US$ 0,0004, Sonnet 5.5
US$ 0,0045, Opus 5.5 US$ 0,009 (cerca de 5,5 s por review). Prata de 3.000 reviews com o Opus:
cerca de US$ 28 equivalentes e 4,5 h.

**Estado:**
Válida. Execução e resultados na D025, D027 e O007. O custo por review deste teste (US$ 0,009) ficou
abaixo do medido depois em 500 reviews (US$ 0,0157, O010).

### Decisão D025 — Regras de rotulação calibradas com o piloto e ouro revisado

**Contexto:**
A D024 previa calibrar o prompt do Opus com o piloto. O autor anotou as 100 reviews do piloto em
18/11/2026 (importação `piloto/imports/20261118-192138`) e o Opus as rotulou com o prompt inicial
(`piloto/llm/claude-opus-5-5_20261118-193102`): F1 macro de menção 0,63, com 1,97 aspectos por
review contra 1,34 do anotador. A comparação caso a caso mostrou dois problemas: regras que o guia
não cobria, e menções que o anotador tinha deixado passar.

**Decisão (18/11 a 22/11/2026):**
- Os casos em que modelo e anotador divergiam foram decididos um a um pelo autor e viraram regras
  novas no guia (`docs/guia_anotacao.md`, seção 8, "Calibração com o piloto", 40 casos) e no prompt
  do rotulador. Exemplos: "divertido" e "viciante" sozinhos não têm aspecto; progressão e builds são
  JOGABILIDADE; grind é DIFICULDADE; rejogabilidade e end game são CONTEUDO; atualizações e descaso
  da empresa são SUPORTE; dificuldade reclamada com carinho explícito é DIFICULDADE positiva;
  crítica relativizada pelo próprio autor é polaridade neutra.
- O prompt exige um trecho da review como evidência de cada aspecto; aspecto sem trecho encontrado
  no texto é descartado (`aspects_discarded_without_evidence` no `report.json`).
- O prompt cresceu de 6,6 mil caracteres (piloto) para 7,3; 8,0; 8,7 e 11,7 mil (versão final, de
  22/11/2026). Cada versão está salva em `prompt.txt` junto dos rótulos que produziu.
- O autor revisou o ouro com as mesmas regras, olhando as divergências com os rótulos do Opus:
  importações `ouro/imports/20261118-205244`, `20261118-213159`, `20261118-223330`,
  `20261120-181004`, `20261122-161805` e `20261122-164224` (a vigente). A ironia não foi revisada.

**Observação:**
- Revisão do ouro, entre a importação de 17/11 (`20261117-204350`, O006) e a de 22/11: 382
  marcações mudaram em 249 das 500 reviews; 281 menções acrescentadas, 58 removidas e 43 mudanças
  só de polaridade. Menções por review: 1,61 → 2,06; reviews sem aspecto: 142 → 90. A maior revisão
  foi a de 20/11 (253 marcações em 167 reviews). As 33 irônicas são as mesmas.
- O ouro vigente tem 1.030 menções (485 NEG, 479 POS, 66 NEU), de 37 (LOCALIZACAO) a 153
  (JOGABILIDADE) por aspecto.
- Opus no ouro, F1 macro de menção, a cada versão do prompt:

  | Rótulos do Opus | Contra o ouro de 17/11 | Contra o ouro vigente |
  |---|---|---|
  | `20261118-195030` | 0,73 | 0,91 |
  | `20261118-210330` | 0,73 | 0,91 |
  | `20261118-224114` | 0,76 | 0,94 |
  | `20261122-162418` (prompt final) | 0,78 | 0,95 |
  | qwen2.5:7b (`20261110-231038`), para comparar | 0,55 | 0,62 |

**Consequência (para o relatório):**
- O 0,95 do Opus no ouro é um teto otimista, não um desempenho independente: o ouro foi revisado a
  partir das divergências com ele, e as regras do prompt foram escritas olhando o piloto e o ouro.
  Contra o ouro de antes da revisão, o mesmo rótulo faz 0,78.
- A revisão não foi cega. O que sustenta o ouro revisado é o critério escrito (as regras do guia),
  não uma segunda anotação independente.
- Resultados anteriores a 22/11 foram medidos contra o ouro antigo. Para comparar, as previsões
  antigas são reavaliadas contra o ouro vigente (O007).
- Os scripts e os relatórios de triagem da calibração ficaram numa pasta temporária do Mac e não
  foram guardados; o que está registrado são os rótulos, os prompts e as importações.

**Estado:**
Válida.

### Decisão D026 — Pesos da perda do BERTimbau suavizados

**Contexto:**
Com a prata do Opus e os pesos inversos da frequência (O007), o BERTimbau marcava neutro demais (128
previsões contra cerca de 50 do anotador, precisão de NEU perto de 18%) e tinha mais falsos
positivos (342) que falsos negativos (219) de menção, concentrados em aspectos raros. Causa provável:
peso de NEU de 4 a 6 vezes o das outras classes e `pos_weight` perto de 10 nos aspectos raros.

**Decisão (23/11/2026):**
`loss_weight_power: 0.5` em `configs/experiments.yaml` (seção `bertimbau`): os pesos da perda de
menção e de polaridade passam a ser a raiz do inverso da frequência. O valor 1 reproduz o
comportamento anterior.

**Observação (prata de 3.000 reviews, mesma máquina, RTX 3070 Ti):**

| BERTimbau no ouro | Pesos inteiros (`20261123-204824`) | Suavizados (`20261123-203218`) |
|---|---|---|
| Menção, F1 macro | 0,731 | 0,743 |

No Mac (MPS, execuções `20261122-205213` e `20261123-195412`, esta última não guardada): 0,743 →
0,758, falsos positivos 342 → 305, previsões de NEU 128 → 76, acerto de polaridade 79% → 81%. O
ganho é pequeno e da ordem da variação entre treinos (D028); a razão para manter é a redução do
excesso de marcação, que aparece nas duas máquinas. O neutro continua difícil com qualquer peso.

**Estado:**
Válida.

### Decisão D027 — Treino em GPU NVIDIA e prata de 12.000 reviews

**Contexto:**
O trabalho passou do MacBook Air M4 para um computador com Windows e RTX 3070 Ti (8 GB) em
23/11/2026. O autor pediu mais prata para ver se o resultado melhorava; havia 48.641 reviews no
treino e só 3.000 rotuladas.

**Decisão (23 e 24/11/2026, cada passo aprovado pelo autor depois de ver o resultado do anterior):**
- BERTimbau em `cuda`, float32 (`mixed_precision: false`): lote 16 e 256 tokens cabem nos 8 GB.
- Etapas `prata_extra2`, `prata_extra3` e `prata_extra4` em `configs/annotation.yaml`: 3.000 reviews
  do treino cada uma, com as mesmas regras de amostragem e cotas, excluindo todas as etapas
  anteriores. Mesmo rotulador (Claude Opus 5.5, esforço `medium`) e mesmo prompt de 22/11 (os
  `prompt.txt` só diferem no fim de linha).
- `silver_stages: [prata, prata_extra, prata_extra2, prata_extra3, prata_extra4]`: 12.000 reviews.
- Ajustes para o Windows, sem efeito nos números: caminhos dos manifestos gravados com `/` e saída
  do `claude -p` lida como UTF-8 (lida como cp1252, os nomes com acento eram descartados).

**Observação:**
- Rótulos: 3.000 de 3.000 em cada etapa nova, nenhum erro; 1, 2 e 5 aspectos descartados por falta
  de evidência.
- Tempo de treino na RTX 3070 Ti: cerca de 15 min com 3.000 reviews (3 h no Mac) e 28 min com 6.000.
- No ouro, com limiar por aspecto (execuções de `aspects` `20261123-203240`, `20261123-211729`,
  `20261124-012749` e `20261124-033753`):

  | Prata | TF-IDF, F1 de menção | BERTimbau, F1 de menção | BERTimbau, aspectos por review | BERTimbau, acerto de polaridade |
  |---|---|---|---|---|
  | 3.000 | 0,636 | 0,743 | 2,24 | 82,0% |
  | 6.000 | 0,675 | 0,817 | 2,03 | 81,8% |
  | 9.000 | 0,701 | 0,835 | 2,08 | 82,9% |
  | 12.000 | 0,706 | 0,854 | 2,07 | 83,4% |

- O ganho de menção diminui a cada passo (+0,074; +0,018; +0,019) e o TF-IDF quase para entre
  9.000 e 12.000. A polaridade não acompanha: o acerto fica entre 82% e 83% e o F1 de NEU entre
  0,20 e 0,31 (O008).

**Consequência:**
Os rótulos do Windows e do Mac não são idênticos bit a bit; as comparações oficiais são entre
execuções da mesma máquina. Mais prata além de 12.000 deve render pouco na menção e nada na
polaridade neutra.

**Estado:**
Válida.

### Decisão D028 — Limiar de menção fixo em 0,5 no BERTimbau

**Contexto:**
Com 9.000 reviews de prata, o F1 de LOCALIZACAO no ouro caiu de 0,95 para 0,86. O autor pediu para
investigar (24/11/2026).

**Observação (probabilidades gravadas em `mention_probabilities.parquet`, sem novo treino):**
- A causa foi o limiar, não o modelo: o limiar de LOCALIZACAO escolhido na validação da prata foi
  0,5 com 3.000 e 6.000 reviews, 0,2 com 9.000 e 0,35 com 12.000. Com 0,5, o modelo de 9.000 faz
  0,95 em LOCALIZACAO.
- O limiar fixo foi melhor que o ajustado no ouro nos quatro modelos:

  | Prata | Limiar por aspecto | 0,5 fixo |
  |---|---|---|
  | 3.000 | 0,743 | 0,752 |
  | 6.000 | 0,817 | 0,826 |
  | 9.000 | 0,835 | 0,851 |
  | 12.000 | 0,854 | 0,862 |

- A validação da prata tem 5 jogos e poucas menções dos aspectos raros: o limiar escolhido ali
  oscila entre execuções e não se transfere para os jogos do teste.

**Decisão:**
Aprovada pelo autor em 24/11/2026. `tune_mention_threshold: false`: todos os aspectos usam 0,5. O
código do ajuste continua disponível.

**Observação (novo treino, `results/bertimbau/20261124-111907`, `results/aspects/20261124-111920`):**
F1 macro de menção 0,854, igual ao da execução anterior com limiar ajustado e abaixo do 0,862 que o
modelo anterior faria com 0,5. São dois treinos com os mesmos dados e a mesma semente: a diferença
de 0,008 é variação entre treinos (a melhor época foi a 6ª num e a 8ª no outro). Diferenças dessa
ordem entre configurações não devem ser lidas como efeito.

**Estado:**
Válida.

### Decisão D029 — Classificadores sobre representações congeladas

**Contexto:**
O autor pediu outros modelos para o trabalho: Regressão Logística, SVM linear, Random Forest e Naive
Bayes sobre o embedding congelado, para todos partirem dos mesmos dados; depois, outras formas de
representar o texto (24/11/2026). A ideia de separar o ganho do fine-tuning do ganho da
representação já estava levantada.

**Decisão:**
- Representações novas no mecanismo de conjuntos de features (`data/features/<snapshot>/<nome>/`,
  calculadas uma vez, com manifesto): `bertimbau_embeddings` (BERTimbau sem fine-tuning, média dos
  tokens, 256 tokens), `e5_embeddings` (`intfloat/multilingual-e5-base`, prefixo `query: `, média
  dos tokens) e `word2vec_train` (skip-gram de 300 dimensões treinado só nas reviews do treino, a
  review é a média dos vetores das palavras). As revisões dos modelos estão fixadas no
  `configs/experiments.yaml`.
- `aspect_classification.silver_models`: 15 combinações de representação e classificador, além do
  TF-IDF + Regressão Logística que já existia (`tfidf_silver`, inalterado). Representações densas
  são padronizadas antes dos modelos lineares; Naive Bayes Gaussiano nas densas e Complement no
  TF-IDF; Random Forest com 300 árvores.
- O hiperparâmetro de cada combinação é escolhido na validação da prata (os 5 jogos do BERTimbau,
  contra os rótulos do LLM) e o modelo final é treinado na prata inteira. O ouro não entra na
  escolha.

**Observação (`results/aspects/20261124-215317`, F1 macro de menção no ouro):**

| Classificador | TF-IDF | word2vec | BERTimbau congelado | E5 congelado |
|---|---|---|---|---|
| Regressão Logística | 0,706 | 0,619 | 0,647 | 0,734 |
| SVM linear | **0,742** | 0,613 | 0,640 | 0,726 |
| Random Forest | 0,606 | 0,632 | 0,558 | 0,606 |
| Naive Bayes | 0,609 | 0,418 | 0,423 | 0,436 |

- Para comparar: BERTimbau com fine-tuning 0,854; palavras-chave 0,766. Nenhum dos 16 modelos
  passa das palavras-chave.
- O ganho vem do fine-tuning: o mesmo encoder faz 0,647 congelado e 0,854 ajustado.
- A representação conta: o E5, treinado para produzir um vetor do texto, fica 0,09 acima do
  BERTimbau congelado e empata com o TF-IDF; o word2vec, treinado num corpus pequeno, fica atrás.
- Os modelos lineares ganham em três das quatro representações. O Naive Bayes Gaussiano marca de 4
  a 6 aspectos por review nas densas (supõe dimensões independentes).
- Quase todos marcam aspectos demais (2,6 a 3,6 por review fora o Naive Bayes Gaussiano, contra
  2,06 do anotador); a exceção é o SVM linear no TF-IDF (1,92).
- Polaridade, acerto quando o aspecto coincide: 68% a 80% (36% a 46% no Naive Bayes Gaussiano;
  BERTimbau com fine-tuning 83,5%); F1 de NEU entre 0,12 e 0,24 em todos.
- As primeiras grades de hiperparâmetro paravam na borda; foram alargadas e o experimento foi
  executado de novo (`20261124-212514` e `20261124-213050` são as execuções anteriores).

**Estado:**
Válida.

## Experimentos e observações

### Observação O001 — Causa do falso "histórico esgotado" na coleta antiga

**Contexto:**
No banco antigo, 44 dos 45 jogos estavam marcados `exhausted=True`, 29 deles com
menos de 50% de cobertura (Counter-Strike 2: 2.449 de 542.598, só três semanas de reviews;
Dota 2: 2.720 de 58.457), quase todos parados perto do alvo padrão de 2.000.

**Observação:**
O `collect_state` da última execução (30/09/2026) mostrava jogos como Dota 2, CS2,
PUBG e Call of Duty com `last_run_new=0` e `last_run_caught_up=False`. Pela lógica
do coletor antigo, isso só ocorre se a primeira página (`cursor=*`) voltou vazia;
nesse caso o coletor gravava `exhausted=True` de forma permanente, e a fase de
coleta das reviews antigas nunca mais rodava para o jogo.

**Conclusão:**
Uma única página vazia era tratada como fim do histórico, sem nova tentativa e sem
comparar com o `total_reviews` informado pela API. Não foi possível verificar se os
cursores salvos também expiram (ver O002).

**Decisão decorrente:**
O coletor novo tenta de novo páginas vazias e só marca a coleta como completa
quando o total no banco é compatível com o `total_reviews` da Steam.

### Observação O002 — Endpoint de reviews redirecionando em 03/11/2026

**Observação:**
A partir da máquina de desenvolvimento, `store.steampowered.com/appreviews/{appid}`
respondeu 302 para a página inicial da loja em todas as tentativas (vários jogos e
User-Agents), enquanto `api/appdetails` respondeu 200 normalmente. A causa não foi
identificada (limite por IP, mudança na API ou instabilidade temporária).

**Consequência:**
O coletor novo deve tratar redirecionamento e resposta não JSON como erro
explícito, interrompendo a coleta com mensagem clara em vez de falhar jogo a jogo.

**Revisão (03/11/2026):**
A causa não era limite por IP nem instabilidade: a Valve descontinuou o endpoint.
A documentação oficial (`partner.steamgames.com/doc/store/getreviews`) diz "This
endpoint is deprecated. Use IUserReviewsService#GetAppReviews instead", e todas as
variações de `appreviews/{appid}?json=1` redirecionam para a home da loja. O autor
identificou a causa e testou o endpoint substituto; a migração está na D010. A
hipótese de limite por IP, registrada acima, estava errada. O tratamento de
redirecionamento como erro explícito continua válido e foi o que tornou o
problema visível; a mensagem do erro foi corrigida para apontar descontinuação
do endpoint, e não "indisponível para esta máquina ou rede".

**Estado:**
Resolvida pela D010.

### Experimento E001 — Validação do processamento novo contra o antigo

**Objetivo:**
Verificar se a reimplementação reproduz a limpeza do projeto antigo antes de
haver dados novos (coleta bloqueada, O002).

**Alteração:**
Um snapshot raw foi reconstruído a partir do export antigo (302.113 reviews, texto
original da API) e processado com `configs/preprocessing.yaml` v1. Executado fora
do projeto (scratchpad), sem gravar em `data/`.

**Resultado observado:**

| regra | antigo (D003) | novo |
|---|---|---|
| sem letra nem dígito | 6.492 | 6.492 |
| curta | 128.509 | 128.509 |
| idioma | 3.027 | 62 escrita não latina + 2.965 estrangeiro |
| duplicata | 5.491 | 5.491 |
| mantidas | 158.594 | 158.594 |

O conjunto de reviews mantidas é idêntico (zero reviews só em um dos lados). Em 73
reviews o texto limpo difere, todas pela remoção nova de caracteres invisíveis.
Processamento em 17 s.

**Conclusão:**
A reimplementação é equivalente à limpeza antiga validada na EDA; a única mudança
de comportamento é a intencional.

### Observação O003 — Primeira base real e EDA (09/11/2026)

**Contexto:**
Coleta completa pelo GetAppReviews (D010) com a lista de 42 jogos e teto de 3.000; export
`20261109-205719` e processamento `20261109-205719_v1`. Análise em `notebooks/01_eda.ipynb`.

**Observação:**
- Coleta: 116.445 reviews; 35 jogos no teto e 7 coletados por inteiro (menos reviews em PT-BR
  que o teto); nenhum jogo `interrupted`. 20,5% das reviews mantidas são de chave externa,
  preservadas pelo `purchase_type=1`.
- Limpeza: 65.867 mantidas (56,6%); tamanho mínimo removeu 39%; idioma estrangeiro 1,3%, com
  amostras conferidas (inglês de fato, inclusive na faixa 0,90 a 0,95 de confiança).
- Polaridade: 21,8% negativas, contra 7,6% na base antiga. Por jogo, de 2% (Hades) a 62% (New
  World).
- A base tem as reviews mais recentes: em 8 jogos ela tem pelo menos 10 pontos a menos de
  positivas que o score da Steam (New World −39, Lost Ark −32).
- Tamanho: mediana 19 palavras (positivas 17, negativas 29); ~6% passariam de 256 tokens pela
  aproximação de 1,5 token por palavra.
- Sinais: 2 a 5 votos de "engraçada" → 49% negativas (20% sem votos); menos de 2 h de jogo → 61%;
  reembolso → 74%; acima de 200 h a fração de negativas volta a subir (29%).
- Divisão (D009): o teste ficou com 4 jogos e 11,7% das reviews (Dragon's Dogma 2, Elden Ring,
  Hades, New World), todos RPGs de ação, sem jogo sem PT-BR; o New World responde por 66% das
  negativas do teste. A validação tem 7 jogos.

**Consequência:**
A composição do teste limita a anotação ouro, que sai só do teste: LOCALIZACAO não teria
exemplos, e a avaliação da classe negativa dependeria sobretudo de um jogo. Fica pendente decidir,
antes da anotação, se a divisão muda e com quais critérios (definidos antes de olhar resultados de
modelos). O kernel de Jupyter do projeto foi registrado dentro do `.venv` (`steam-nlp`), porque o
kernel `python3` do usuário aponta para o ambiente de outro projeto.

**Estado:**
Composição do teste decidida na D011 (mantida como limitação).

### Observação O004 — Tópicos do treino e classificação (10/11/2026)

**Contexto:**
Execução `results/topic_modeling/20261110-140024` (D012): LDA e NMF com 8, 11, 15 e 20 tópicos nas
48.641 reviews de treino do snapshot `20261109-205719_v1`, vocabulário de 7.023 termos.

**Observação:**
- LDA foi bem mais interpretável que NMF (NPMI 0,20 a 0,24 contra 0,02 a 0,06). O NMF fragmentou a
  opinião genérica em vários tópicos ("melhor", "legal", "top", "ruim") e juntou o resto em dois
  tópicos de 31% e 22% das reviews. A classificação abaixo usa o LDA com 15 tópicos (maior
  coerência), complementado pelo de 20.
- Classificação do LDA com 15 tópicos (feita pelo assistente, a pedido do autor, para revisão):

| tópico | % | palavras principais | classificação |
|---|---|---|---|
| 14 | 12,0 | lixo, online, dinheiro, ea, empresa, pior | SUPORTE (com MONETIZACAO e raiva genérica) → base da criação de SUPORTE |
| 12 | 10,7 | recomendo, foda, legal, perfeito, viciante, ruim | não é aspecto: opinião genérica |
| 13 | 9,6 | história, personagens, incrível, trilha sonora | NARRATIVA e ARTE |
| 7 | 9,2 | partida, time, raiva, matar, perder | COMUNIDADE (competitivo) |
| 11 | 8,5 | pc, fps, otimização, desempenho, roda | DESEMPENHO |
| 1 | 7,5 | amigos, divertido, mods, comunidade, conteúdo, bugs | COMUNIDADE (cooperação), CONTEUDO, BUGS |
| 6 | 7,1 | carros, forza, corrida, fazenda | não é aspecto: vocabulário de jogos e letras de música |
| 10 | 7,0 | história, gráficos, jogabilidade, star wars | NARRATIVA, ARTE e JOGABILIDADE (análises completas) |
| 0 | 6,3 | experiência, mundo, hogwarts, missões | não é aspecto: análises gerais e vocabulário de jogos |
| 3 | 5,6 | vale a pena, comprar, promoção, preço, centavo | PRECO |
| 4 | 5,1 | personagens, inimigos, armas, missões, repetitivo | JOGABILIDADE e CONTEUDO |
| 8 | 3,6 | dark souls, boss, chefes | DIFICULDADE, com vocabulário de Dark Souls |
| 5 | 3,4 | monster hunter, franquia, monstros | não é aspecto: vocabulário de jogo |
| 2 | 3,4 | starfield, nave, planetas, exploração | não é aspecto: vocabulário de jogo |
| 9 | 1,1 | fácil, difícil, bugs, dificuldade | modelo de review em checklist (vários aspectos) |

- O LDA com 20 tópicos separou ainda: DESEMPENHO (18), servidores e problemas do multijogador
  (1, COMUNIDADE e SUPORTE), modo online da Rockstar com hacks (17, COMUNIDADE), banimentos do VAC
  dentro do tópico de opinião (12, SUPORTE) e histórias inventadas tipo meme (16).
- Nenhum tópico isolou BUGS (espalhado entre tópicos negativos), MONETIZACAO nem LOCALIZACAO; a
  frequência deles foi medida por palavra-chave (D013).
- Qualidade dos dados, vista nos exemplos: 37 reviews (0,06% da base) repetem uma frase dezenas
  de vezes ("lixo lixo lixo…"); há reviews em formato de checklist ("===Gráficos=== 🔲 Atari ✅
  Ótimo") e letras de música e hinos copiados, que variam o bastante para escapar da deduplicação
  exata. Nenhum dos casos justificou uma regra de limpeza; os exemplos dos tópicos pulam as
  reviews repetitivas (D012).

**Consequência:**
Base das decisões da D013. A classificação dos tópicos foi feita pelo assistente e pode ser
revista pelo autor ou pelos anotadores; os tópicos completos, com exemplos, estão nos arquivos
`topicos_lda_k15.md` e `topicos_lda_k20.md` da execução.

**Estado:**
Válida.


### Observação O005 — Resultados com 399 reviews do ouro e queda da ironia marcada (16/11/2026)

**Contexto:**
Importação `ouro/imports/20261116-204053`: 399 de 500 reviews anotadas, sem problemas. São as
tarefas 1 a 400, menos a 398 (`188771852`), pulada. 41% vieram de cotas (palavras-chave ou votos
de engraçada), como na amostra. Execuções: `results/irony/20261116-204104` e
`results/aspects/20261116-204109`; o BERTimbau não foi treinado de novo (D019).

**Observação:**
- Ironia (parte B): 23 irônicas, 19 recomendadas e 4 negativas. Quando o modelo de tweets discorda
  do voto, 11,7% das reviews são irônicas; quando concorda, 4,3% (2,7 vezes; com 100 reviews eram
  29% × 10%). Acurácia nas irônicas × não irônicas: tweets 0,61 × 0,82; domínio 0,83 × 0,89.
- Aspectos (F1 macro de menção): palavras-chave 0,71, LLM 0,55, TF-IDF na prata 0,46, BERTimbau
  na prata 0,46. A ordem é a mesma das 100 primeiras. Menções por review: anotador 1,67, LLM 2,5,
  TF-IDF 2,86, BERTimbau 3,47. Kappa LLM × humano: 0,46 na menção, 0,22 na ironia. Todo aspecto
  tem agora pelo menos 24 menções humanas (antes, LOCALIZACAO tinha 5).
- **Queda da ironia ao longo da anotação.** Por bloco de 100 tarefas (a amostra é embaralhada, então
  os blocos deveriam ser parecidos): irônicas 13, 5, 4 e 1; reviews sem aspecto 24, 22, 29 e 35;
  menções por review 1,87, 1,80, 1,52 e 1,51. A diferença na ironia entre as 100 primeiras e as 299
  seguintes não parece acaso (teste exato de Fisher, p = 0,0009); a de reviews sem aspecto é menor
  (p = 0,09). Os votos de engraçada no bloco não explicam a queda (a cota de engraçadas é maior no
  último bloco). As 100 primeiras foram anotadas em 10/11 e as demais entre 13/11 e 16/11.

**Conclusão:**
O critério de ironia (e, em menor grau, o de menção) mudou durante a anotação: ou as primeiras
reviews foram marcadas com critério mais largo, ou as últimas com critério mais estrito. É o sinal
"viés de ordem" previsto em docs/trabalhos_futuros.md. Os resultados de aspectos são estáveis entre
100 e 399 reviews; os de ironia dependem do critério e devem ser lidos com essa ressalva.

**Revisão do autor (importação `ouro/imports/20261116-214808`, 16/11/2026):**
- Depois de saber da queda, o autor revisou marcações no Label Studio e anotou a tarefa 398: 400
  reviews, 30 marcações mudaram em 25 reviews. Ironia: 15 mudanças (11 marcadas, 4 desmarcadas),
  de 23 para 27 irônicas (20 recomendadas, 7 negativas). Aspectos: 15 mudanças, quase todas de
  polaridade (POS → NEG em 8). Os rótulos do LLM não foram consultados.
- Irônicas por bloco de 100 tarefas: 10, 9, 4 e 4 (antes 13, 5, 4 e 1). 100 primeiras × demais:
  p = 0,17; primeira metade × segunda: 19 × 8, p = 0,04. Reviews sem aspecto continuam subindo
  (24, 22, 29, 35; p = 0,06 entre as metades).
- Execuções: `results/irony/20261116-214840` e `results/aspects/20261116-214845`.
  - Ironia: quando o modelo de tweets discorda do voto, 14,3% das reviews são irônicas; quando
    concorda, 5,0% (2,9 vezes). Acurácia irônicas × não irônicas: tweets 0,59 × 0,82 (9 das 20
    irônicas recomendadas lidas como negativas); domínio 0,81 × 0,89.
  - Aspectos (F1 macro de menção): palavras-chave 0,71, LLM 0,54, TF-IDF 0,46, BERTimbau 0,46.
    Kappa LLM × humano: 0,46 na menção, 0,26 na ironia. Menções por review: anotador 1,7, LLM 2,5,
    TF-IDF 2,9, BERTimbau 3,5. Com a prata combinada (D020), TF-IDF e BERTimbau sobem para 0,50; com 8 épocas (D021),
    o BERTimbau chega a 0,54.

**Estado:**
Parcialmente resolvida: a revisão reduziu a diferença entre o início e o fim da anotação, mas a
segunda metade ainda tem menos ironia marcada que a primeira. Com as 500 reviews (O006), a
diferença entre as metades fica em 21 × 12 (p = 0,15). Os resultados de ironia seguem com essa
ressalva.

### Observação O006 — Ouro completo: 500 reviews (17/11/2026)

**Contexto:**
Importação `ouro/imports/20261117-204350`: 500 de 500 reviews anotadas, sem problemas. As 400
anteriores não mudaram (nenhuma marcação diferente da importação `20261116-214808`). Execuções:
`results/irony/20261117-204408` e `results/aspects/20261117-204413`; nenhum modelo foi treinado de
novo (BERTimbau de 8 épocas, D021).

**Observação:**
- Ironia anotada: 33 irônicas (25 recomendadas, 8 negativas). Por bloco de 100 tarefas: 10, 9, 4, 4
  e 6. Primeira metade × segunda: 21 × 12 (p = 0,15); 400 primeiras × 100 últimas: 27 × 6 (p = 1,0).
  Reviews sem aspecto por bloco: 24, 22, 29, 35, 32; menções por review: 1,88; 1,80; 1,51; 1,53;
  1,54. A queda aconteceu entre o 2º e o 3º bloco e não continuou.
- Ironia (parte B): quando o modelo de tweets discorda do voto, 17,2% das reviews são irônicas;
  quando concorda, 4,4% (4,0 vezes; com 400 eram 14,3% × 5,0%). Acurácia irônicas × não irônicas:
  tweets 0,55 × 0,85 (12 das 25 irônicas recomendadas lidas como negativas); domínio 0,79 × 0,90.
- Aspectos (F1 macro de menção): palavras-chave 0,71, LLM 0,54, BERTimbau 0,54, TF-IDF 0,50, os
  mesmos valores de 400 reviews. O BERTimbau passa o LLM em JOGABILIDADE, NARRATIVA, BUGS e
  LOCALIZACAO; só em CONTEUDO algum modelo (LLM e TF-IDF) passa as palavras-chave.
- Polaridade, quando o aspecto coincide (acurácia média): LLM 0,88, BERTimbau 0,84, TF-IDF 0,74. O
  LLM fica entre 0,80 e 0,97 em 11 dos 12 aspectos; DIFICULDADE é a exceção (0,60).
- Menções por review: anotador 1,65, palavras-chave 1,76, LLM 2,52, TF-IDF 3,11, BERTimbau 3,29.
  Kappa LLM × humano: 0,46 na menção, 0,27 na ironia. Cada aspecto tem de 34 (COMUNIDADE) a 117
  (JOGABILIDADE) menções humanas.

**Conclusão:**
Os resultados de aspectos não mudaram de 400 para 500 reviews. Na ironia, a direção do efeito se
manteve e ficou mais forte (4,0 vezes mais ironia onde há discordância), ainda com 33 casos. A
diferença de critério entre o começo e o fim da anotação diminuiu com as 100 últimas, mas a
ironia continua mais marcada nos dois primeiros blocos.

**Estado:**
Válida.

### Observação O007 — Prata do Opus e ouro revisado (22/11/2026)

**Contexto:**
Primeira execução com a prata rotulada pelo Claude Opus 5.5 (D024, D025): `prata` e `prata_extra`,
3.000 reviews, nenhuma com erro. Ouro revisado (importação `20261122-164224`), taxonomia versão 3.
Execuções no Mac: `results/bertimbau/20261122-205213`, `results/aspects/20261122-205226` e
`results/irony/20261122-205237`.

**Observação:**
- F1 macro de menção no ouro: Opus 0,950, palavras-chave 0,766, BERTimbau na prata 0,743, TF-IDF na
  prata 0,636. Kappa Opus × humano: 0,936 na menção, 0,564 na ironia.
- Previsões antigas reavaliadas contra o ouro vigente: qwen2.5:7b 0,62; BERTimbau treinado na prata
  do Qwen (D021) 0,61. Trocar o rotulador, com o mesmo volume de prata, levou o BERTimbau de 0,61
  para 0,74.
- Ironia: idêntica à de 17/11 (O006). Não depende da prata e a ironia do ouro não foi revisada.
- Erros do BERTimbau: neutro demais na polaridade e mais falsos positivos que falsos negativos na
  menção, em JOGABILIDADE, MONETIZACAO, SUPORTE e COMUNIDADE ("DLC" e "atualização" viram
  MONETIZACAO, elogio genérico vira JOGABILIDADE). Motivou a D026. Os erros crescem com o tamanho
  da review; só 26 reviews do ouro passam de 256 tokens.

**Conclusão:**
A qualidade do rótulo de treino era o gargalo. A comparação com os resultados de até 18/11 mistura
três mudanças (ouro revisado, prata nova e taxonomia sem BUGS); por isso as comparações de "antes e
depois" usam sempre previsões reavaliadas no ouro vigente, com 11 aspectos.

**Estado:**
Válida. Substituída, como resultado final, pela O008.

### Observação O008 — Resultados finais: prata de 12.000 reviews e limiar fixo (24/11/2026)

**Contexto:**
Configuração vigente: prata de 12.000 reviews do Opus (D027), pesos suavizados (D026), limiar fixo
(D028), ouro de 22/11 (D025). Execuções: `results/bertimbau/20261124-111907` e
`results/aspects/20261124-215317` (as quatro abordagens e os 15 classificadores da D029). Os números
por classe, por volume de prata e dentro das irônicas são calculados no
`notebooks/03_resultados.ipynb` a partir das previsões gravadas.

**Observação, menção:**

| Abordagem | F1 macro | Kappa médio com o anotador | Aspectos por review |
|---|---|---|---|
| Claude Opus 5.5, direto no ouro | 0,950 | 0,94 | 2,10 |
| BERTimbau na prata | 0,854 | 0,82 | 2,12 |
| Palavras-chave | 0,766 | 0,72 | 1,74 |
| TF-IDF + Regressão Logística na prata | 0,706 | 0,63 | 2,62 |

O anotador marca 2,06 aspectos por review. O excesso de aspectos dos modelos, apontado até a O006
(3,3 contra 1,65), desapareceu no BERTimbau: 163 falsos positivos e 135 falsos negativos.

Por aspecto (F1 de menção; acerto de polaridade quando o aspecto coincide):

| Aspecto (menções do anotador) | Palavras-chave | TF-IDF | BERTimbau | Opus | Polaridade BERTimbau | Polaridade Opus |
|---|---|---|---|---|---|---|
| JOGABILIDADE (153) | 0,81 | 0,79 | 0,90 | 0,96 | 84% | 92% |
| CONTEUDO (130) | 0,55 | 0,71 | 0,81 | 0,89 | 81% | 88% |
| SUPORTE (129) | 0,65 | 0,75 | 0,85 | 0,90 | 88% | 98% |
| DESEMPENHO (117) | 0,91 | 0,81 | 0,91 | 0,99 | 91% | 94% |
| PRECO (97) | 0,82 | 0,76 | 0,85 | 0,96 | 78% | 93% |
| ARTE (92) | 0,81 | 0,70 | 0,91 | 0,96 | 92% | 97% |
| NARRATIVA (84) | 0,83 | 0,69 | 0,91 | 0,97 | 86% | 98% |
| DIFICULDADE (76) | 0,65 | 0,58 | 0,76 | 0,94 | 50% | 82% |
| MONETIZACAO (68) | 0,74 | 0,64 | 0,75 | 0,89 | 80% | 97% |
| COMUNIDADE (47) | 0,71 | 0,50 | 0,80 | 0,99 | 92% | 98% |
| LOCALIZACAO (37) | 0,94 | 0,84 | 0,95 | 1,00 | 92% | 97% |

O BERTimbau passa as palavras-chave em 10 dos 11 aspectos (empata em DESEMPENHO). Os mais fracos
são MONETIZACAO (precisão 0,71) e DIFICULDADE.

**Observação, polaridade (pares em que o anotador e a abordagem marcam o aspecto, aspectos juntos):**

| Abordagem | Pares | Acerto | F1 NEG | F1 NEU | F1 POS | NEU previstos (anotador) |
|---|---|---|---|---|---|---|
| Opus | 982 | 93,6% | 0,96 | 0,60 | 0,96 | 79 (60) |
| BERTimbau | 895 | 83,5% | 0,90 | 0,27 | 0,88 | 115 (56) |
| TF-IDF | 839 | 76,2% | 0,80 | 0,23 | 0,80 | 55 (56) |

- O ponto fraco é o neutro. O BERTimbau prevê neutro duas vezes mais que o anotador e acerta
  poucos; o próprio Opus faz 0,60, então a prata já carrega esse ruído. Na prata, DIFICULDADE é o
  único aspecto em que o neutro não é minoria (394 NEU, 407 NEG e 314 POS em 1.115 menções), e é o
  pior aspecto do BERTimbau (50% de acerto): "difícil, mas eu amo" é positivo para o anotador
  (regra da D025) e neutro para o modelo.
- Mais prata não muda o quadro: de 3.000 a 12.000 reviews o acerto fica entre 82% e 83% e o F1 de
  NEU entre 0,20 e 0,31 (D027).
- O F1 macro de polaridade por aspecto, usado até a O006, não é mais reportado como resumo: com 1
  ou 2 neutros do anotador por aspecto, um acerto a mais ou a menos muda o F1 do aspecto em dezenas
  de pontos, e a média oscilava entre execuções sem que o modelo mudasse. Ficam o acerto e o F1
  por classe com os aspectos juntos.

**Observação, dentro das 33 reviews irônicas (33 menções do anotador, 12 reviews sem aspecto):**

| | Irônicas | Não irônicas |
|---|---|---|
| Menção, F1 com os aspectos juntos · BERTimbau | 0,79 | 0,86 |
| Menção, F1 com os aspectos juntos · palavras-chave | 0,69 | 0,77 |
| Menção, F1 com os aspectos juntos · TF-IDF | 0,60 | 0,72 |
| Menção, F1 com os aspectos juntos · Opus | 0,96 | 0,94 |
| Polaridade, acerto · BERTimbau | 62% (16 de 26) | 84% |
| Polaridade, acerto · Opus | 97% (32 de 33) | 94% |

- Reamostrando as reviews (1.000 vezes), a queda de polaridade do BERTimbau é de 24 pontos, com
  intervalo de 95% entre 4 e 44; a de menção é de 0,08, com intervalo entre −0,17 e +0,02 (não
  significativa).
- O erro típico é o elogio em forma de reclamação ("morro o tempo todo, jogo ótimo"): das 15
  menções positivas nas irônicas o BERTimbau acerta 4 (4 viram neutras, 2 negativas e 5 não são
  encontradas); em DIFICULDADE, acha 6 das 11 menções e acerta a polaridade de 1.
- O Opus acha as 33 menções e erra uma polaridade. Marcar a review como irônica é mais difícil
  para ele: marca 28, das quais 18 coincidem com as 33 do anotador (Kappa 0,56).
- O F1 macro de menção por aspecto nas irônicas (0,89 nesta execução, 0,75 na anterior com os
  mesmos dados) não é confiável: vários aspectos têm 1 ou 2 menções.

**Observação, acerto por review:**
O BERTimbau acerta todos os aspectos e todas as polaridades em 49% das 500 reviews, e o conjunto de
aspectos em 60%.

**Conclusão:**
Com o mesmo modelo e o mesmo ouro, trocar o rotulador e quadruplicar a prata levou o BERTimbau de
0,61 para 0,85 de F1 de menção, acima das palavras-chave e com a densidade de menções do anotador.
O ganho vem do fine-tuning sobre um rótulo bom (D029). Seguem em aberto a polaridade neutra, que nem
o rotulador acerta bem, e a ironia, em que o modelo treinado acha o aspecto mas lê a polaridade ao
pé da letra.

**Ressalvas:**
As da D025 (o número do Opus é um teto otimista; a revisão do ouro não foi cega), as da D018 (cotas
de palavra-chave no ouro), um treino por configuração (D028) e 33 irônicas.

**Estado:**
Válida.

### Observação O009 — Ganho do Opus separado do ganho das regras (25/11/2026)

**Contexto:**
Retorno do professor na apresentação: o Opus só foi usado depois das regras novas de rotulação
(D025), então a comparação com o Qwen misturava a troca do modelo, a troca do prompt e a revisão do
ouro. Os dois modelos do trabalho foram rodados nas 500 reviews do ouro com os dois prompts: o
antigo (commit `962f2b3`, 12 aspectos, BUGS fundido em DESEMPENHO na leitura) e o vigente. As
células "Qwen, prompt antigo" e "Opus, prompt vigente" são as rodadas oficiais; as outras duas são
novas (`scripts/estudos_llm/rotula.py`). Resultado em `results/llm_study/20261126-204210`
(`labeler_by_prompt`).

**Observação (F1 macro de menção, 11 aspectos):**

| Rotulador | Prompt | Ouro de 17/11 | Ouro vigente | Polaridade (vigente) | Aspectos por review |
|---|---|---|---|---|---|
| Qwen2.5-7B | antigo | 0,55 | 0,62 | 88% | 2,44 |
| Qwen2.5-7B | vigente | 0,59 | 0,69 | 89% | 2,52 |
| Claude Opus 5.5 | antigo | 0,73 | 0,90 | 95% | 2,20 |
| Claude Opus 5.5 | vigente | 0,78 | 0,95 | 94% | 2,10 |

O anotador marca 1,61 aspecto por review no ouro de 17/11 e 2,06 no vigente. O Qwen com o prompt
vigente ficou sem rótulo em 8 das 500 reviews.

- Troca do modelo, com o mesmo prompt: +0,17 a +0,19 no ouro de 17/11 e +0,26 a +0,28 no vigente.
- Regras novas, com o mesmo modelo: +0,04 a +0,05 no ouro de 17/11 e +0,05 a +0,06 no vigente.
- Revisão do ouro, com as mesmas previsões: +0,07 a +0,09 para o Qwen e +0,17 para o Opus.

**Conclusão:**
A maior parte do ganho vem do modelo; as regras novas ajudam os dois na mesma medida, e pouco. A
revisão do ouro favorece o Opus (foi feita a partir das divergências com ele, D025): no ouro de
17/11, anterior à revisão, a vantagem do Opus sobre o Qwen é de 0,17 a 0,19, e esse é o número
conservador.

**Estado:**
Válida.

### Observação O010 — Custo e benefício do Opus na rotulação da prata (26/11/2026)

**Contexto:**
Retorno do professor: medir o custo de usar o Opus. As rodadas originais não guardaram o uso. Os
dois modelos foram rodados de novo com o prompt vigente registrando tokens, tempo e, no Qwen, a
potência da placa (`scripts/estudos_llm/mede.py`): os dois no ouro (500 reviews) e o Qwen em
`prata` e `prata_extra` (3.000). O custo do Opus é o que o `claude -p` informa em preço de API; o
gasto real do autor foi o plano (D024). Resultado em `results/llm_study/20261126-204210`
(`labeling_cost`). Qwen numa RTX 3070 Ti, uma review por vez; Opus com 12 chamadas ao mesmo tempo.

**Observação (ouro, 500 reviews, medido):**

| | Qwen2.5-7B | Claude Opus 5.5 |
|---|---|---|
| Reviews sem rótulo após 3 tentativas | 8 | 0 |
| Reviews com nova tentativa | 11 | 0 |
| Respostas cortadas no limite de 400 tokens | 27 | não se aplica |
| Aspectos descartados por trecho que não existe na review | 36 | 0 |
| Tokens de entrada | 1,86 milhão | 3,30 milhões (2,89 lidos do cache, 0,41 gravados) |
| Tokens de saída | 72 mil | 199 mil (84 mil de raciocínio) |
| Tempo | 14 min | 4 min |
| Custo | 66 Wh na placa | US$ 7,86 (US$ 0,0157 por review) |
| F1 de menção, ouro vigente | 0,69 | 0,95 |
| Kappa de ironia com o anotador | 0,27 | 0,58 |

Duas rodadas do Opus com o mesmo prompt (esta e a oficial de 22/11): 98,75% das marcações iguais,
88% das reviews idênticas, F1 0,946 e 0,950, Kappa de ironia 0,58 e 0,56. O Qwen, com temperatura 0
e semente fixa, repetiu o mesmo F1.

**Observação (prata):**

| | Qwen2.5-7B | Claude Opus 5.5 |
|---|---|---|
| Reviews sem rótulo, em 3.000 | 46 (1,5%); 45 por JSON inválido | 0 |
| Respostas cortadas no limite, em 3.000 | 144 | não se aplica |
| Aspectos descartados sem evidência, em 3.000 | 280, em 218 reviews | 0 |
| Tokens em 3.000 reviews | 11,1 milhões de entrada, 0,38 de saída (medido) | 20,8 milhões (estimado) |
| Tokens em 12.000 reviews | 46 milhões (extrapolado) | 83,2 milhões (estimado): 69,6 lidos do cache, 9,4 gravados, 4,2 de saída |
| Tempo em 12.000 reviews | 5 h | cerca de 1,6 h |
| Custo em 12.000 reviews | 1,4 kWh na placa | US$ 173 em preço de API (US$ 0,0144 por review) |

- Estimativa do Opus: uso por chamada da rodada medida no ouro (tokens gravados em cache em função
  do tamanho da review, tokens de saída em função do tamanho da resposta salva, raciocínio médio de
  168 tokens por review), aplicado às reviews e respostas das cinco etapas da prata. No ouro a
  mesma conta dá US$ 7,76, contra US$ 7,86 medidos.
- As 46 reviews que o Qwen perde são as mais ricas: têm em média 5,4 aspectos no rótulo do Opus,
  contra 1,7 no conjunto.
- Concordância do Qwen com o Opus nas 3.000: F1 de menção 0,65 e Kappa 0,58 (Opus como referência);
  rótulo idêntico em 28% das reviews. O Qwen marca 2,16 aspectos por review contra 1,74: faz 2.722
  marcações que o Opus não fez e deixa de fazer 1.456 das 5.227 do Opus. PRECO é o pior aspecto
  (912 marcações contra 307, F1 0,42). Polaridade igual em 87% das menções em comum. Ironia: 274
  reviews marcadas contra 223, 76 em comum (Kappa 0,24).

**Conclusão:**
O Qwen custa energia de centavos e é reprodutível, mas perde 1,5% das reviews, inventa trechos de
evidência e diverge do Opus em cerca de 4 de cada 10 marcações; o Opus custa cerca de US$ 0,0145
por review em preço de API, não perdeu nenhuma das 12.000 e é o que fica perto do anotador. O
efeito no modelo treinado, com as mesmas 3.000 reviews e o mesmo prompt, está na O012: BERTimbau
com 0,65 na prata do Qwen e 0,74 na do Opus.

**Ressalvas:**
O custo do Opus na prata é estimativa e supõe que toda chamada lê o prompt de sistema do cache (498
de 500 no ouro). A energia do Qwen é só a da placa. Em 7 das 3.098 chamadas do Qwen na prata o
prompt chegou a menos de 100 tokens do contexto de 4.096 do Ollama, e uma pode ter sido truncada.

**Estado:**
Válida.

### Observação O011 — LLM classificando só com a prata, sem as regras do guia (26/11/2026)

**Contexto:**
Retorno do professor: o LLM no ouro era comparado de forma injusta, porque recebe as regras do guia
de anotação enquanto os outros modelos só veem a prata. Nova comparação
(`scripts/estudos_llm/fewshot.py`): o LLM recebe só os códigos dos aspectos e das polaridades, sem
descrição, sem regras, sem o nome do jogo e sem a exigência do trecho de evidência. Para cada review
do ouro, o prompt traz as 20 reviews mais parecidas entre as 12.000 da prata (cosseno dos embeddings
`e5_embeddings`), com o rótulo da prata, e pede o rótulo da review nova. A prata não cabe inteira no
contexto de nenhum dos dois modelos (cerca de 3,5 milhões de tokens). Qwen com contexto de 16.384
tokens. Resultado em `results/llm_study/20261126-204210` (`silver_only_classification`); as outras
abordagens vêm de `results/aspects/20261124-215317`.

**Observação (500 reviews do ouro vigente):**

| Abordagem | F1 de menção | Polaridade | Aspectos por review | Review com tudo certo |
|---|---|---|---|---|
| Palavras-chave | 0,77 | não prevê | 1,74 | não se aplica |
| TF-IDF + Regressão Logística na prata | 0,71 | 76% | 2,62 | 31% |
| E5 + Regressão Logística na prata | 0,73 | 71% | 2,90 | 30% |
| Qwen2.5-7B só com exemplos da prata | 0,74 | 90% | 2,07 | 38% |
| BERTimbau ajustado na prata | 0,85 | 83% | 2,12 | 49% |
| Claude Opus 5.5 só com exemplos da prata | 0,91 | 94% | 2,22 | 63% |
| Qwen2.5-7B com as regras do guia | 0,69 | 89% | 2,52 | 24% |
| Claude Opus 5.5 com as regras do guia | 0,95 | 94% | 2,10 | 72% |

- Opus: sem as regras perde 0,04 de F1 de menção e mantém a polaridade. A vantagem sobre o BERTimbau
  cai de 0,10 para 0,05. As regras fazem falta em COMUNIDADE (0,99 para 0,79) e na ironia: Kappa com
  o anotador de 0,56 para 0,42; polaridade dentro das irônicas de 97% (32 de 33) para 81% (26 de 32).
- Qwen: melhora sem as regras (0,69 para 0,74). Para de marcar aspecto demais (2,52 para 2,07 por
  review) e não perde nenhuma review (8 com as regras). Fica 0,11 abaixo do BERTimbau na menção e
  acima dele na polaridade (90% contra 83%).
- Uso: Opus, 2,95 milhões de tokens gravados em cache, 0,43 lidos e 0,14 de saída, US$ 26,47 em
  preço de API (US$ 7,86 com as regras: os exemplos mudam a cada review e não aproveitam o cache),
  4 min. Qwen, 1,80 milhão de tokens de entrada, 13 min, nenhuma resposta cortada.

**Conclusão:**
Lendo só a prata, o Opus continua acima do BERTimbau e o Qwen fica entre o TF-IDF e o BERTimbau.
Parte da vantagem do Opus na comparação anterior vinha das regras, mas a maior parte é do modelo.

**Ressalvas:**
O LLM consulta 20 exemplos por review e o BERTimbau ajusta os pesos com as 12.000: a comparação é
justa na informação recebida, não na forma de aprender. O número de exemplos (20) não foi variado.
A prata foi rotulada pelo Opus com as regras, então os exemplos carregam as regras de forma
indireta, para todas as abordagens treinadas nela. Valem as ressalvas da D025 sobre o ouro revisado.
Uma rodada por modelo; o Opus não é reprodutível bit a bit.

**Estado:**
Válida.

### Observação O012 — BERTimbau treinado na prata do Qwen com o prompt vigente (26/11/2026)

**Contexto:**
A comparação de pratas que existia (O007: 0,61 com o Qwen, 0,74 com o Opus) misturava o rotulador
com o prompt, porque a prata do Qwen era a do prompt antigo. Novo treino
(`scripts/estudos_llm/bertimbau_qwen.py`) com as mesmas reviews de `prata` e `prata_extra` rotuladas
pelo Qwen com o prompt vigente (a rodada medida da O010; 2.954 reviews, sem as 46 em que ele
falhou) e a mesma configuração da rodada do Opus com 3.000 reviews
(`results/bertimbau/20261123-203218`: pesos suavizados, limiar de menção escolhido na validação,
mesma seed). A prata do Qwen fica numa cópia das etapas em `data/estudos_llm/annotations`, fora das
pastas oficiais. Resultado em `results/llm_study/bertimbau/20261126-210539` (`comparison.json`).

**Observação (500 reviews do ouro vigente):**

| BERTimbau treinado em | F1 de menção, limiar escolhido | F1 de menção, limiar 0,5 | Precisão | Revocação | Aspectos por review | Polaridade | Review com tudo certo |
|---|---|---|---|---|---|---|---|
| Prata do Qwen (2.954) | 0,650 | 0,656 | 0,54 | 0,78 | 2,96 | 83% | 18% |
| Prata do Opus (3.000) | 0,743 | 0,752 | 0,72 | 0,78 | 2,24 | 82% | 33% |

- A diferença é toda de precisão: os dois acham a mesma parcela das menções do anotador, mas o
  modelo treinado na prata do Qwen marca 2,96 aspectos por review, contra 2,06 do anotador. Ele
  herda o excesso de marcação do rotulador (2,16 por review na prata, contra 1,74 do Opus).
- Por aspecto (limiar 0,5), a maior diferença é em PRECO (0,53 contra 0,84), o aspecto em que o Qwen
  mais diverge do Opus na prata (O010), e em DESEMPENHO (0,70 contra 0,88). CONTEUDO e ARTE ficam
  praticamente iguais.
- A polaridade não depende do rotulador (83% e 82%).
- O prompt vigente rendeu 0,04 ao BERTimbau na prata do Qwen (0,61 com o prompt antigo, 0,65 com o
  vigente), a mesma ordem do que rendeu ao próprio Qwen no ouro (O009).

**Conclusão:**
Com as mesmas reviews, o mesmo prompt e o mesmo treino, trocar o Qwen pelo Opus como rotulador vale
0,09 a 0,10 de F1 de menção no modelo final e quase dobra as reviews com tudo certo. É o que os cerca
de US$ 44 em preço de API da prata de 3.000 compram (O010).

**Ressalvas:**
Um treino por prata; a diferença entre dois treinos iguais foi de 0,008 (D028). O 0,61 é de um
treino com outra configuração (D021). Valem as ressalvas da D025 sobre o ouro revisado.

**Estado:**
Válida.
