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
