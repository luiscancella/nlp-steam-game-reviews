# Possíveis trabalhos futuros

Escopos alternativos avaliados em 03/11/2026, durante a reestruturação do projeto.
Na época foi mantido o escopo completo do plano (`plano_projeto_pln_steam.md` do
projeto antigo): extração de aspectos, sentimento por aspecto, detecção de ironia
e sumarização, com anotação humana (ouro), rótulos de LLM open source local (prata)
e `voted_up` (bronze). As opções abaixo ficam registradas como desdobramentos ou
como alternativa caso o escopo completo precise ser reduzido.

## Opção B — Recorte sem anotação manual

Usa apenas rótulos que já vêm da Steam (`voted_up`) e técnicas que rodam em CPU.

1. **Classificação de sentimento sobre `voted_up`.**
   TF-IDF com Naive Bayes, Regressão Logística e SVM linear, comparados nas mesmas
   features. Avaliação por F1 macro, matriz de confusão e resultado por jogo (para
   detectar memorização do jogo, observada na EDA antiga como vazamento de
   vocabulário). Tratamento do desbalanceamento (~12 positivas para 1 negativa).

2. **Descoberta de aspectos por modelagem de tópicos.**
   LDA sobre contagens e NMF sobre TF-IDF, com comparação qualitativa entre os
   tópicos encontrados e a taxonomia de 11 aspectos do plano. Responde se a
   taxonomia cobre o que aparece nos dados (a EDA antiga já indicou um tema não
   previsto: secure boot/TPM em jogos de tiro). BERTopic com embeddings
   multilíngues como comparação opcional.

3. **Experimento de ironia sem anotação.**
   Um analisador de sentimento treinado fora do domínio classifica as reviews; a
   taxa de discordância com `voted_up` mede o problema. Cruzamento com
   `votes_funny`, que na EDA antiga se mostrou associado à discordância.
   Opcionalmente, comparação PT-BR × inglês com coleta em `language=english`.

**Limitação:** os aspectos ficam como "tópicos descobertos", sem validação
supervisionada, e não há conjunto ouro para medir a queda de desempenho no
subconjunto irônico.

## Opção C — Opção B com anotação reduzida

Opção B mais um conjunto pequeno (~200 a 300 reviews) anotado por uma única
pessoa, seguindo o guia de anotação do plano, usado apenas para avaliação.

**Ganho:** permite medir F1 por aspecto e o desempenho no subconjunto marcado como
irônico, mesmo com poucos exemplos.

**Limitação:** com um único anotador não há concordância entre anotadores (Kappa
de Cohen, Alfa de Krippendorff), então a qualidade do rótulo não pode ser medida.

## Comparar os tópicos do LDA com BERTopic

A modelagem de tópicos foi feita com LDA e NMF (PROJETO.md D012, O004) e fundamentou a taxonomia
versão 2 (D013). Aspectos raros ou espalhados (BUGS, MONETIZACAO, LOCALIZACAO) não viraram tópico
em nenhuma das execuções, até 20 tópicos. O BERTopic agrupa por significado, com embeddings, e
encontra grupos pequenos, então poderia isolar esses temas e confirmar (ou contestar) a taxonomia
por outro caminho. Custo: PyTorch, que entra de qualquer forma na etapa do BERTimbau, e um modelo
de embeddings multilíngue (~0,5 GB).


## Anotação por três anotadores com medida de concordância

**Situação:** o plano previa três anotadores, com 100 reviews de calibração em comum e 500
anotadas de forma independente pelos três, reportando Kappa de Cohen par a par e Alfa de
Krippendorff. Por decisão do autor (PROJETO.md D014), a anotação é feita por uma pessoa só.

**O que se perde sem isso:** não há como medir a confiabilidade dos rótulos ouro entre pessoas
(o plano tratava Kappa abaixo de 0,4 como sinal de guia ruim), nem comparar a concordância
LLM-humano com a humano-humano, que era a justificativa para usar os rótulos prata no treino.

**Como acrescentar depois:**
- Novos anotadores anotam as mesmas reviews do conjunto ouro, cada um num projeto próprio do
  Label Studio, para não ver as anotações dos outros.
- Calcular Kappa de Cohen par a par e Alfa de Krippendorff (nominal) por aspecto, pela polaridade
  dos aspectos marcados em comum e pela marca de ironia.
- Reconciliar as divergências, ou usar a maioria como rótulo final, e registrar o critério.
- Comparar a concordância LLM-humano (rótulos prata) com a humano-humano.

## Reanotação cega para medir a estabilidade do anotador

**Situação:** prevista na D015 (50 reviews do ouro reanotadas pelo menos uma semana depois, com
Kappa intra-anotador) e não executada por falta de prazo (PROJETO.md D016). A amostra
`reanotacao` foi gerada e continua em `data/annotations/<snapshot>/reanotacao/`.

**Como fazer depois:** pelo menos uma semana após terminar o ouro, anotar a etapa `reanotacao` num
projeto separado do Label Studio, sem consultar as anotações do ouro, importar com
`annotation-import --stage reanotacao` e rodar
`annotation-agreement --first ouro --second reanotacao`. Reanotar no mesmo dia foi descartado: a
memória das próprias respostas infla o Kappa.

## Fine-tuning do BERTimbau

**Situação:** implementado com os parâmetros do plano e treinado primeiro nos 1.472 rótulos prata
(PROJETO.md D019), depois nos 2.951 da prata combinada (D020), que levaram o F1 de menção no ouro
de 0,46 para 0,50, ainda abaixo do LLM (0,54). Na primeira execução marcou aspectos demais (3,7 por review, contra 1,8 do
anotador) e ficou abaixo do TF-IDF no ouro. O limiar por aspecto, escolhido na validação da prata,
não mudou o F1 (0,464 × 0,464 nas mesmas probabilidades): o modelo aprende a densidade de menções
do LLM (2,3 a 2,5 por review), maior que a do anotador. Próximos passos, em ordem:
- rótulos de treino mais próximos do humano: anotar o piloto (100 reviews da validação) e usá-lo
  para escolher época e limiares, ou ajustar o prompt do LLM para marcar só menções explícitas;
- mais épocas: o F1 de menção na validação ainda subia na 4ª, também com a prata combinada.

## Sumarização por jogo (camada 3)

**Situação:** prevista no plano e deixada de fora pelo prazo (D017). Ordem sugerida: baseline por
template a partir da distribuição de aspectos e polaridades por jogo, depois geração com o LLM
local a partir da tabela agregada; métrica de fidelidade (erro absoluto médio entre a distribuição
de aspectos afirmada no resumo e a real) e avaliação humana de 30 resumos. Fine-tuning LoRA de um
modelo de 7B não cabe na máquina de desenvolvimento (16 GB de RAM).

## Rótulos prata em escala e qualidade do LLM

**Situação:** a prata foi reduzida para 1.500 reviews pelo prazo (D017) e depois completada até as
3.000 do plano com a etapa `prata_extra` (2.951 rótulos válidos, D020). Próximos passos: comparar
modelos maiores ou mais novos, e usar a
concordância LLM × humano no ouro para decidir se a prata serve para treino ou só para pré-treino.

## Pré-processamento do modelo de tweets

O `pysentimiento/bertweet-pt-sentiment` foi treinado com emojis convertidos em texto pela
biblioteca `emoji`, que não foi instalada (D017). Repetir o experimento de ironia com essa
conversão (ou com o pré-processamento da biblioteca pysentimiento) e ver se a discordância muda.


## Completar o conjunto ouro

**Situação:** o ouro previa 500 reviews do teste; os resultados da entrega usaram só as 100 primeiras
anotadas (PROJETO.md D018), e o autor continuou anotando depois (399 em 16/11/2026). A decisão foi por tempo, na véspera da entrega, não por um critério
estatístico. As outras 400 continuam na amostra `ouro` e no mesmo projeto do Label Studio.

**Por que 100 é pouco:**
- LOCALIZACAO tem 5 menções, DIFICULDADE 9, BUGS e COMUNIDADE 10: uma review a mais ou a menos muda
  a precisão ou a revocação desses aspectos em 10 a 20 pontos.
- A ironia tem 13 reviews: a queda de F1 no subconjunto irônico (parte B) pode estar muito maior ou
  menor que a real.
- Não dá para separar resultado por jogo, nem as reviews das cotas das proporcionais, com
  segurança.

**Sinais de que o recorte para 100 pode estar por trás de um problema (suspeitos):**
- Métrica de um aspecto em 0 ou em 1,0, ou acurácia de polaridade alta com F1 macro baixo: com
  poucos exemplos, uma classe rara (NEG ou MIX) com uma ou duas reviews decide o número.
- A ordem entre abordagens (palavras-chave, LLM, TF-IDF na prata) muda de um aspecto para outro
  sem padrão, ou muda quando mais reviews do ouro são anotadas.
- Kappa LLM × humano muito diferente entre aspectos com número parecido de menções.
- Resultado de ironia que vira de sinal (irônicas melhores que não irônicas) ou muda muito com
  poucas reviews a mais.
- Conclusão sobre um aspecto que depende das reviews das cotas: das 100, 44 vieram de cotas por
  palavra-chave, o que já favorece a abordagem de palavras-chave nesses aspectos.
- Viés de ordem: as 100 são as primeiras tarefas, anotadas enquanto o guia ainda estava sendo
  aprendido (por exemplo, a regra de DLC foi decidida durante a anotação). Discordâncias
  concentradas nas primeiras tarefas apontam para isso.

**Atualização (16/11/2026, PROJETO.md O005):** o ouro chegou a 399 reviews. O que os sinais acima
mostraram:
- **Confirmado: viés de ordem na ironia.** Irônicas por bloco de 100 tarefas: 13, 5, 4 e 1
  (p = 0,0009 entre as 100 primeiras e as seguintes); reviews sem aspecto também sobem (24 → 35). O
  critério de ironia mudou durante a anotação. O autor revisou as marcações no mesmo dia (400
  reviews, 27 irônicas): por bloco ficaram 10, 9, 4 e 4, e a diferença entre as metades ainda
  aparece (19 × 8, p = 0,04).
- **Não confirmado nos aspectos:** a ordem das abordagens é a mesma com 100 e com 400 reviews, e o
  aspecto mais raro tem agora 25 menções. Palavras-chave continuam favorecidas (40% do ouro de
  cotas).

**Próximos passos para a ironia:** escrever no guia um critério de ironia com exemplos reais e
reler às cegas uma amostra das duas metades (sem ver as marcações anteriores), medindo a
concordância com a marcação original; ou reportar a parte B separando as metades.

**Como completar depois:**
- Continuar no mesmo projeto do Label Studio, sem olhar os rótulos do LLM
  (`data/annotations/<snapshot>/ouro/llm/`). Faltam 101 tarefas, incluindo a 398, que ficou pulada.
- Exportar o projeto inteiro e importar com `annotation-import --stage ouro`; rodar de novo
  `irony` e `aspects`. A importação anterior continua guardada, então dá para comparar os
  resultados com 100 e com 500.
- Reportar intervalos de confiança (bootstrap sobre as reviews) para as métricas por aspecto e para
  a parte B da ironia, para que a variância apareça no resultado.
- Revisar as primeiras 100 depois de anotar as 500, à luz das regras decididas no caminho.
