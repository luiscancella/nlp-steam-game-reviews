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
