# Referência das APIs da Steam usadas na coleta

Documento de apoio a `steam_nlp/ingestion/` (trazido do projeto antigo; atualizado em 03/11/2026 para o endpoint `IUserReviewsService/GetAppReviews`, que substituiu o `appreviews` descontinuado). Lista as URLs, os parâmetros, os valores que aceitam e se o projeto os utiliza. Nenhuma das duas APIs exige chave.

Fontes: documentação oficial da Valve (`partner.steamgames.com/doc/webapi/IUserReviewsService`, seção "Migrating from /appreviews"; `partner.steamgames.com/doc/store/getreviews`, que marca o endpoint antigo como *deprecated*), comportamento observado e inspeção das respostas: 302 mil reviews do endpoint antigo em 2026-09 e 300 do novo em 03/11/2026. Campos marcados como *não documentados* aparecem nas respostas mas não constam na documentação, então podem mudar sem aviso.

Legenda da coluna **Uso**: ✅ usado pelo coletor, ⚙️ configurável em `configs/scraping.yaml`, ❌ não usado.

---

## 1. Reviews de um app

```
GET https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/?input_json={...}
```

Os parâmetros vão num objeto JSON, passado no parâmetro de URL `input_json` (o cliente faz `json.dumps` e a biblioteca `requests` faz o URL-encode). Exemplo da primeira página:

```json
{"appid": 413150, "filter": 1, "languages": ["brazilian"], "num_per_page": 100,
 "purchase_type": 1, "review_type": 0, "cursor": "*"}
```

`appid` é o identificador numérico do jogo na Steam (ex.: `1091500` para Cyberpunk 2077), o mesmo da URL da loja: `store.steampowered.com/app/1091500/`.

### 1.1 Parâmetros (dentro de `input_json`)

| Parâmetro | Valores possíveis | Padrão da API | Valor no projeto | Uso | Descrição |
|---|---|---|---|---|---|
| `appid` | inteiro | | appid do jogo | ✅ | Jogo consultado. |
| `languages` | lista de códigos de idioma (tabela 1.4) | | `["brazilian"]` | ⚙️ `languages` | Só reviews nesses idiomas. O coletor manda um idioma por requisição. `brazilian` é português do Brasil; `portuguese` é de Portugal. |
| `filter` | `0` Helpful, `1` Recent, `2` Updated, `3` Funny | | `1` | ⚙️ `review_filter` (`recent` = 1, `updated` = 2) | Ordenação da paginação. `1`: por data de criação. `2`: por data da última edição. `0` (Helpful), como o antigo `filter=all`, ordena por utilidade e faz o cursor nunca terminar, por isso o coletor o rejeita. `3` (Funny) não é usado. |
| `num_per_page` | `1` a `100` | | `100` | ✅ | Reviews por resposta. Confirmado com 100 em 03/11/2026. |
| `cursor` | `*` ou o valor devolvido na resposta anterior | | `*` e depois o cursor retornado | ✅ | Token de paginação. Pode conter `+`, `/` e `=`. |
| `review_type` | `0` All, `1` Positive, `2` Negative | | `0` | ✅ | Filtra pelo voto do autor. O projeto coleta todas porque `voted_up` é o rótulo. Os totais do `query_summary` só vêm com `0`. |
| `purchase_type` | `0` Steam, `1` All, `2` NonSteamPurchase | **`0`** | `1` | ✅ | Origem do jogo. **O padrão mudou**: no endpoint antigo era "all"; no novo, sem `purchase_type=1`, as reviews de quem ativou o jogo por chave externa somem sem aviso. O projeto coleta tudo e pode filtrar depois por `steam_purchase`. |

Parâmetros do endpoint antigo sem uso no projeto (`day_range`, `filter_offtopic_activity`, `playtime_filter_*`, `start_date`/`end_date`/`date_range_type`, `l`) não foram verificados no endpoint novo. Para a análise de review bombing do plano, conferir na documentação como incluir reviews marcadas como "atividade fora de tópico" antes de coletar esses episódios.

### 1.2 Estrutura da resposta

```json
{
  "response": {
    "query_summary": { ... },
    "reviews": [ ... ],
    "cursor": "AoJw8dqO0qEDfMD2kAc=",
    "total_matching": 97955
  }
}
```

Não há mais o campo `success`. O cliente devolve ao coletor o objeto `response` sem alteração e trata como erro uma resposta sem esse objeto.

| Campo (dentro de `response`) | Tipo | Uso | Descrição |
|---|---|---|---|
| `query_summary` | objeto | ✅ salvo em `collection_state` | Resumo da consulta. **Só a primeira página (`cursor=*`) traz os totais; as seguintes trazem apenas `num_reviews`.** O coletor grava o `query_summary` só quando ele traz `total_reviews`. |
| `query_summary.num_reviews` | inteiro | ✅ salvo | Quantas reviews vieram nesta página. |
| `query_summary.review_score` | `0` a `9` | ✅ salvo | Score numérico (tabela 1.3). |
| `query_summary.review_score_desc` | texto | ✅ salvo | Descrição do score, ex.: `Very Positive`, `Mixed`. Serve para checar a seleção de jogos da seção 2.4 do plano. |
| `query_summary.total_positive` | inteiro | ✅ salvo | Total de positivas no filtro aplicado (idioma etc.). |
| `query_summary.total_negative` | inteiro | ✅ salvo | Total de negativas no filtro. |
| `query_summary.total_reviews` | inteiro | ✅ salvo | Total no filtro. É a referência do critério de coleta completa. |
| `reviews` | lista | ✅ | As reviews da página (tabela 1.5). |
| `cursor` | texto | ✅ | Valor a enviar na próxima requisição. |
| `total_matching` | inteiro | ❌ | *Novo.* Total de reviews que atendem à consulta; na primeira página de Stardew Valley foi igual a `total_reviews`. A documentação cita também `day_range_used`, que não apareceu nas respostas observadas. |

### 1.3 Valores de `review_score`

| Valor | Descrição na Steam | Critério aproximado |
|---|---|---|
| 0 | Sem avaliação | menos de 10 reviews |
| 1 | Overwhelmingly Negative | 0 a 19% positivas, 500+ reviews |
| 2 | Very Negative | 0 a 19%, 50+ reviews |
| 3 | Negative | 0 a 19%, 10+ reviews |
| 4 | Mostly Negative | 20 a 39% |
| 5 | Mixed | 40 a 69% |
| 6 | Mostly Positive | 70 a 79% |
| 7 | Positive | 80 a 100%, 10+ reviews |
| 8 | Very Positive | 80 a 94%, 50+ reviews |
| 9 | Overwhelmingly Positive | 95 a 100%, 500+ reviews |


### 1.4 Códigos de idioma aceitos em `languages`

`arabic`, `bulgarian`, `schinese` (chinês simplificado), `tchinese` (chinês tradicional), `czech`, `danish`, `dutch`, `english`, `finnish`, `french`, `german`, `greek`, `hungarian`, `indonesian`, `italian`, `japanese`, `koreana`, `latam` (espanhol latino-americano), `norwegian`, `polish`, `portuguese` (Portugal), `brazilian` (Brasil), `romanian`, `russian`, `spanish`, `swedish`, `thai`, `turkish`, `ukrainian`, `vietnamese`. No endpoint novo, vários idiomas vão como lista, ex.: `["brazilian", "portuguese"]`.

### 1.5 Campos de cada review

O coletor grava a review inteira, exatamente como veio da API (sem filtro de campos; `author` continua aninhado). Cada review vira um documento na collection `reviews` do banco `steam_nlp`, com `_id` igual ao `recommendationid` (convertido para texto, caso venha como número). A review fica intacta no campo `payload`; `appid`, `language`, `first_collected_at` e `last_collected_at` ficam fora dele. Uma review coletada de novo tem o `payload` substituído pela versão nova (PROJETO.md D004).

Coluna **Presença**: em quantas das 300 primeiras reviews do endpoint novo o campo apareceu (Stardew Valley, 03/11/2026).

| Campo na API | Tipo | Presença | Uso previsto no projeto | Descrição |
|---|---|---|---|---|
| `recommendationid` | texto | 300 | ✅ chave | ID único da review. |
| `review` | texto | 300 | ✅ o texto | Conteúdo da review. Pode conter marcação BBCode da Steam (`[h1]`, `[b]`, `[url]`). |
| `voted_up` | booleano | 300 | ✅ rótulo de sentimento | `true` se o autor recomendou. É o rótulo do conjunto bronze e a referência do experimento de ironia. |
| `votes_up` | inteiro | 300 | ✅ utilidade | Quantos usuários marcaram como útil. |
| `votes_funny` | inteiro | 300 | ✅ sinal de ironia | Quantos marcaram como engraçada. |
| `weighted_vote_score` | número | 300 | ❌ | Score de utilidade calculado pela Steam, entre 0 e 1. **No endpoint antigo vinha como texto**; o `flatten` aceita os dois. |
| `comment_count` | inteiro | 300 | ❌ | Comentários na review. |
| `steam_purchase` | booleano | 300 | ✅ filtro | `true` se comprado na Steam. |
| `received_for_free` | booleano | 300 | ❌ | Autor declarou ter recebido de graça. |
| `written_during_early_access` | booleano | 300 | ❌ | Escrita durante acesso antecipado. |
| `primarily_steam_deck` | booleano | 300 | ❌ | Jogou principalmente no Steam Deck. |
| `refunded` | booleano | 300 | ❌ | Autor pediu reembolso. Documentado no endpoint novo (não documentado no antigo). |
| `language` | texto | 300 | ✅ verificação | Idioma declarado da review. |
| `timestamp_created` | inteiro (Unix) | 300 | ✅ review bombing | Data de criação. |
| `timestamp_updated` | inteiro (Unix) | 300 | ❌ | Data da última edição. |
| `author.steamid` | texto | 300 | ❌ | ID do autor. |
| `author.num_reviews` | inteiro | 300 | ❌ | Reviews escritas pelo autor. |
| `author.playtime_forever` | inteiro (minutos) | 300 | ✅ | Tempo total de jogo até a coleta. |
| `author.playtime_last_two_weeks` | inteiro (minutos) | 300 | ❌ | Tempo nas duas semanas anteriores à coleta. |
| `author.playtime_at_review` | inteiro (minutos) | 300 | ✅ | Tempo de jogo quando a review foi escrita. Separa opinião de 2h da de 200h. |
| `author.last_played` | inteiro (Unix) | 300 | ❌ | Última vez que jogou. |
| `author.deck_playtime_at_review` | inteiro (minutos) | 1 | ❌ | Tempo no Steam Deck quando a review foi escrita. |
| `hardware` | objeto | 22 | ❌ | *Não documentado.* Dados de hardware do autor. |
| `author.num_games_owned` | inteiro | **0** | ❌ | Vinha no endpoint antigo; o novo não envia. |
| `app_release_date` | texto (Unix) | **0** | ❌ | *Não documentado*, vinha no endpoint antigo; o novo não envia. A data de lançamento está no `appdetails` (`release_date`). |
| `reactions` | lista de `{reaction_type, count}` | **0** | ❌ | *Não documentado*, vinha no endpoint antigo; não apareceu no novo. |
| `developer_response`, `timestamp_dev_responded` | texto, inteiro (Unix) | 0 | ❌ | Resposta do desenvolvedor, quando existe (rara também no antigo). |

Nota sobre unidades: todos os `playtime_*` estão em **minutos**; todos os `timestamp_*` são segundos desde a época Unix, em UTC.

### 1.6 Comportamento e limites observados

- Sem chave. Segundo a documentação, chamadas sem chave estão sujeitas a limite de taxa e recebem `429`; o coletor usa 1,5 segundo entre requisições (`sleep_between_requests_seconds`) e faz retry com espera exponencial em `429` e `5xx`.
- Segundo a documentação, respostas a chamadas anônimas podem vir de um cache de até 10 minutos: reviews publicadas nesse intervalo podem só aparecer na coleta seguinte.
- O `cursor` pode se repetir; o coletor guarda os cursores vistos e para se um repetir.
- O endpoint antigo às vezes devolvia a lista de reviews vazia sem ter chegado ao fim do histórico; o coletor antigo tratava isso como fim (PROJETO.md O001). O coletor novo pede a página vazia de novo e compara o total no banco com `total_reviews`.
- A retomada pelo cursor salvo funcionou no endpoint novo (03/11/2026: 200 reviews coletadas, depois mais 100 a partir do cursor salvo, sem duplicatas).
- Reviews muito longas vêm inteiras; não há truncamento.
- O `query_summary` respeita `languages`, então `total_reviews` com `["brazilian"]` é o total em PT-BR, não o total geral do jogo.

### 1.7 Endpoint antigo (descontinuado)

`GET https://store.steampowered.com/appreviews/{appid}?json=1` foi o endpoint do projeto antigo. A documentação da Valve o marca como *deprecated* ("Use IUserReviewsService#GetAppReviews instead") e, desde pelo menos 03/11/2026, toda chamada responde `302` para a página inicial da loja (PROJETO.md O002). O coletor não segue redirecionamentos e interrompe a coleta inteira se isso acontecer com o endpoint novo.

| Antigo (`appreviews`) | Novo (`GetAppReviews`) |
|---|---|
| parâmetros na URL | parâmetros em `input_json` |
| `language=brazilian` | `languages: ["brazilian"]` |
| `filter=recent` / `updated` / `all` | `filter: 1` / `2` / `0` (Helpful) |
| `review_type=all` | `review_type: 0` |
| `purchase_type=all` (padrão) | `purchase_type: 1` (o padrão `0` só traz compras na Steam) |
| resposta com `success: 1` no topo | resposta dentro de `response`, sem `success` |
| `weighted_vote_score` como texto | como número |
| `author.num_games_owned`, `app_release_date`, `reactions` | não enviados |

---

## 2. Detalhes de um app (loja)

```
GET https://store.steampowered.com/api/appdetails
```

Usado apenas para gravar o nome oficial nos metadados e conferir se o appid da lista está certo.

### 2.1 Parâmetros de consulta

| Parâmetro | Valores possíveis | Valor no projeto | Uso | Descrição |
|---|---|---|---|---|
| `appids` | um appid; a API aceita vários separados por vírgula só quando `filters=price_overview` | um por chamada | ✅ | Qual app consultar. |
| `l` | código de idioma (tabela 1.4) | `brazilian` | ✅ | Idioma dos textos descritivos na resposta. Não altera o campo `name`, que é sempre o nome oficial do produto. |
| `cc` | código de país ISO 3166-1 alfa-2, ex.: `br`, `us` | não enviado | ❌ | País para preço e disponibilidade. Relevante só para `price_overview`. |
| `filters` | lista separada por vírgula: `basic`, `price_overview`, `platforms`, `categories`, `genres`, `release_date`, `developers`, `publishers`, `metacritic`, `recommendations`, `achievements`, `screenshots`, `movies`, `dlc`, `packages`, `background`, `content_descriptors`, `ratings` | não enviado (devolve tudo) | ❌ | Restringe os campos da resposta. |

### 2.2 Resposta

```json
{ "1091500": { "success": true, "data": { ... } } }
```

A chave externa é o próprio appid em texto. `success` é `false` para appid inexistente ou app removido da loja, e nesse caso não há `data`.

Campos de `data` mais relevantes para o projeto:

| Campo | Tipo | Uso | Descrição |
|---|---|---|---|
| `name` | texto | ✅ salvo em `games.payload` | Nome oficial, pode conter `™` e `®`. |
| `steam_appid` | inteiro | ❌ | Confirma o appid. |
| `type` | `game`, `dlc`, `demo`, `mod`, `music`, `video`, `hardware` | ❌ | Vale para checar que o appid é um jogo e não uma DLC. |
| `supported_languages` | texto HTML | ❌ | Idiomas suportados, com marcação de quais têm áudio. **Útil para o aspecto `LOCALIZACAO`**: permite marcar automaticamente se o jogo tem PT-BR e se tem dublagem. |
| `release_date` | `{coming_soon, date}` | ❌ | Data de lançamento como texto localizado. |
| `genres` | lista de `{id, description}` | ❌ | Gêneros da loja. Gravado em `games.payload`. |
| `categories` | lista de `{id, description}` | ❌ | Ex.: um jogador, multijogador, compras dentro do app. |
| `metacritic` | `{score, url}` | ❌ | Nota da crítica, quando existe. |
| `developers`, `publishers` | listas de texto | ❌ | |
| `price_overview` | `{currency, initial, final, discount_percent, ...}` | ❌ | Preço em centavos na moeda do `cc`. Ausente em jogos gratuitos. |
| `is_free` | booleano | ❌ | |
| `recommendations.total` | inteiro | ❌ | Total de reviews do jogo em todos os idiomas. |
| `dlc` | lista de appids | ❌ | DLCs do jogo. |
| `pc_requirements` | `{minimum, recommended}` em HTML | ❌ | |
| `detailed_description`, `short_description`, `about_the_game` | texto HTML | ❌ | |
| `header_image`, `capsule_image`, `screenshots`, `movies` | URLs | ❌ | Podem servir para os slides. |

### 2.3 Limites observados

- Limite de taxa aproximado de **200 requisições a cada 5 minutos** por IP. Acima disso a API devolve `429` ou `success: false`. Com 42 jogos e uma chamada por jogo o coletor fica longe do limite.
- Alguns appids devolvem `success: false` por região; o coletor registra o problema no relatório da coleta e usa o nome de `configs/scraping.yaml`.

---

## 3. Outros endpoints relacionados, não usados

| URL | Para que serve | Por que não usamos |
|---|---|---|
| `https://api.steampowered.com/ISteamApps/GetAppList/v2/` | Lista todos os appids e nomes da Steam. | A seleção de jogos é manual e intencional (seção 2.4 do plano). |
| `https://store.steampowered.com/api/storesearch/?term=...&l=brazilian&cc=br` | Busca por nome na loja. | Só serviria para descobrir appids; já foram conferidos. |
| `https://steamspy.com/api.php?request=appdetails&appid=...` | Estimativas de donos e tempo médio de jogo (serviço de terceiros). | Não é da Valve e as estimativas são imprecisas. Poderia enriquecer a análise. |
| `https://store.steampowered.com/app/{appid}/` (HTML) | Página da loja. | Tudo que interessa vem pelas APIs JSON acima. |

---

## 4. Cabeçalhos e etiqueta

- Toda requisição envia `User-Agent: pesquisa-academica-pln (PUC; trabalho de PLN)` para identificar o uso acadêmico.
- Pausa entre requisições de 1,5 segundo por padrão.
- Os dados são públicos, mas contêm `steamid` do autor. Para publicação do corpus, remover ou anonimizar esse campo.
