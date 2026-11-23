# Guia de anotação

Guia para anotar as reviews no Label Studio (PROJETO.md D014, D015). Baseado na seção 5 do plano
(`plano_projeto_pln_steam.md` do projeto antigo), com a taxonomia versão 2 (D013).

## 1. O que se anota

A unidade de anotação é a **review inteira**, não a frase. Para cada review:

1. os **aspectos** mencionados (zero, um ou vários);
2. a **polaridade** de cada aspecto marcado: `POS`, `NEG` ou `NEU`;
3. se há **linguagem não literal** (ironia): sim ou não;
4. opcionalmente, um **comentário** sobre algo concreto que não coube em nenhum aspecto.

O `voted_up` (se o autor recomendou o jogo) e os votos de "engraçada" **não aparecem** durante a
anotação, de propósito: eles serão comparados com as anotações depois, e vê-los contaminaria o
experimento de ironia.

## 2. Aspectos

Este quadro é a taxonomia versão 2, a da interface usada em todas as amostras (piloto, ouro e
reanotação); anote por ele. Na versão 3 de `configs/aspects.yaml` (PROJETO.md D022), `BUGS` é
juntado a `DESEMPENHO` na leitura dos rótulos, sem mudar a anotação. As regras decididas na
calibração com o piloto (seção 8) valem por cima deste quadro.
No Label Studio, passar o mouse sobre cada aspecto mostra o que ele abrange.

| Código | Nome | Abrange | Fronteira |
|---|---|---|---|
| `DESEMPENHO` | Otimização e requisitos | FPS, engasgos, queda de desempenho, tempo de carregamento, otimização, requisitos de hardware e de sistema (inclusive TPM e secure boot exigidos pelo anti-cheat). | Lentidão, queda de FPS e travamentos momentâneos são DESEMPENHO; o jogo fechar, dar erro ou quebrar a progressão é BUGS. "Trava" sem outra pista é DESEMPENHO. |
| `JOGABILIDADE` | Mecânicas e controles | Mecânicas, combate, controles, responsividade, game feel, interface e menus. | Repetição e volume de atividades são CONTEUDO; quão difícil ou injusto o jogo é fica em DIFICULDADE. |
| `NARRATIVA` | História e personagens | Roteiro, enredo, final, personagens, escrita e atuação de voz como interpretação. | A qualidade da dublagem ou tradução em português é LOCALIZACAO; a atuação em si, em qualquer idioma, é NARRATIVA. |
| `ARTE` | Visual e som | Gráficos, direção de arte, cenários, trilha sonora e efeitos sonoros. | Gráficos bonitos são ARTE; gráficos que pesam ou derrubam o FPS são DESEMPENHO. |
| `DIFICULDADE` | Dificuldade e balanceamento | Curva de aprendizado, desafio, injustiça, chefes, grind e balanceamento de armas, classes ou personagens. | Desbalanceamento entre jogadores no competitivo é DIFICULDADE; trapaça é COMUNIDADE; vantagem comprada é MONETIZACAO. |
| `CONTEUDO` | Volume e duração | Quantidade de conteúdo, duração, rejogabilidade, repetição, mods e conteúdo adicionado por atualizações. | Elogiar ou criticar o conteúdo novo de uma atualização é CONTEUDO; a política de atualizações da desenvolvedora (ritmo, abandono, promessas) é SUPORTE. |
| `PRECO` | Custo-benefício | Preço do jogo, promoção, "vale a pena", "vale cada centavo". | Preço do jogo base é PRECO; cobranças adicionais dentro do jogo (DLC, passe, microtransação) são MONETIZACAO. |
| `BUGS` | Defeitos | Crash, erros, jogo que fecha ou não abre, travas de progressão, softlock, saves corrompidos, glitches. | Ver DESEMPENHO para lentidão; um defeito em si é BUGS, a demora da desenvolvedora em corrigi-lo é SUPORTE. |
| `COMUNIDADE` | Multijogador e social | Matchmaking, servidores, filas, cheaters, toxicidade, comunidade e a experiência de jogar com amigos. | Cheaters e anti-cheat que não funciona são COMUNIDADE; banimento injusto ou política de anti-cheat são SUPORTE. |
| `MONETIZACAO` | Cobrança extra | DLC, passe de batalha, microtransações, skins e loja, pay-to-win, caixas e gacha. | Cobrança concreta dentro do jogo é MONETIZACAO; acusação genérica de ganância da empresa, sem cobrança específica, é SUPORTE. |
| `LOCALIZACAO` | Português | Qualidade da tradução e da dublagem em português, legendas e ausência do idioma. | Só o que se refere ao português (ou à falta dele); atuação de voz em geral é NARRATIVA. |
| `SUPORTE` | Suporte e decisões da desenvolvedora | Postura da desenvolvedora ou publicadora - atualizações e correções (ou a falta delas), abandono do jogo, promessas, comunicação, banimentos e suporte ao jogador, launchers e contas obrigatórios, ganância como crítica genérica. | Criado na versão 2. Defeitos e lentidão em si são BUGS e DESEMPENHO; a reação da desenvolvedora a eles é SUPORTE. Cobrança concreta é MONETIZACAO. |

### Regras de aspecto

1. Marque um aspecto **só se houver menção explícita ou paráfrase clara**. Não infira. Decida
   pelo que está escrito, não pelo que você sabe do jogo (se tem dublagem em português, se foi
   atualizado etc.).
   - "trava demais" → `DESEMPENHO`.
   - "jogo ruim" → nenhum aspecto (opinião sobre o jogo todo, não sobre um aspecto).
2. Uma review pode não ter nenhum aspecto. Isso é válido e comum.
3. Expectativa futura sobre algo que existe conta; sobre algo que não existe, não. "Espero que
   corrijam os bugs" é `BUGS`; "deve ser bom quando lançar" não tem aspecto.
4. Comparação com outro jogo só conta se o comentário for sobre este jogo.

## 3. Polaridade

1. A polaridade é **em relação ao aspecto**, não ao jogo. "Os gráficos salvam esse desastre" é
   `ARTE` = `POS`, mesmo numa review negativa.
2. `NEU` é para menção factual, sem julgamento: "tem 40 horas de campanha" (`CONTEUDO` = `NEU`).
3. Reclamação condicional é `NEG`: "no PC fraco trava" (`DESEMPENHO` = `NEG`).
4. **Palavrão não determina polaridade.** "Esse jogo é foda demais" é positivo; "gráfico do
   caralho" é `ARTE` = `POS`.
5. Elogio e crítica ao mesmo aspecto na mesma review: escolha o que predomina; se estiverem
   equilibrados, use `NEU` e registre o caso no comentário.

## 4. Linguagem não literal (ironia)

Marque **sim** quando o sentido literal do texto contradiz a intenção evidente do autor. Sinais:
hipérbole absurda, autodepreciação humorística, "10/10" depois de uma lista de defeitos, elogio a
uma característica claramente ruim ("adoro pagar 300 reais para ver tela de carregamento").

Opinião mista por aspecto (elogia a história e critica o desempenho) **não** é ironia: é só uma
review com aspectos de polaridades diferentes.

Quando a review é irônica, anote a polaridade do aspecto pela **intenção** do autor, não pelo
sentido literal: em "ótima otimização, só 5 FPS", `DESEMPENHO` = `NEG`, ironia = sim.

## 5. Casos especiais

- **Review em formato de checklist** ("===Gráficos=== 🔲 Atari 🔲 Bom ✅ Ótimo…"): cada bloco
  com uma opção marcada conta como menção ao aspecto correspondente; a opção marcada dá a
  polaridade. Blocos genéricos (ex.: "público-alvo") não são aspecto.
- **Letras de música, hinos, histórias inventadas e memes** sem relação com o jogo: nenhum
  aspecto. Marque ironia = sim só se o texto usar o meme para dizer algo sobre o jogo pelo sentido
  oposto.
- **Opinião genérica** ("recomendo demais", "lixo", "obra-prima"): nenhum aspecto.
- **Texto que repete uma frase muitas vezes** ("lixo lixo lixo…"): anote pelo conteúdo da frase,
  uma vez só.
- **Review em outro idioma** que tenha escapado do filtro: nenhum aspecto, e escreva "idioma" no
  comentário.

## 6. Comentário "não coube em nenhum aspecto"

Use quando a review falar de algo **concreto** do jogo que nenhum aspecto cobre, ou quando ficar em
dúvida sobre em qual aspecto um trecho entra. Esses comentários são o principal sinal para rever a
taxonomia durante o piloto (D013). Não use para opinião genérica.

## 7. Processo

| Etapa | Reviews | Origem | Para que serve |
|---|---|---|---|
| piloto | 100 | validação | ajustar este guia e, até o fim do piloto, a taxonomia |
| ouro | 500 | teste | avaliação dos modelos (nunca usado para treino) |
| reanotação | 50 | parte do ouro | estabilidade do anotador (Kappa intra-anotador) |

1. **Piloto.** Anote as 100 reviews. Revise os comentários "não coube" e as dúvidas; ajuste este
   guia e, se necessário, a taxonomia (`configs/aspects.yaml`). Registre os casos decididos na
   seção 8. Mudança de taxonomia depois do piloto exige reanotar (D013).
2. **Ouro.** Anote as 500 reviews com o guia já fechado.
3. **Reanotação.** Pelo menos **uma semana** depois de terminar o ouro, anote as 50 reviews da
   etapa `reanotacao`, num projeto separado, **sem consultar** as anotações do ouro.
4. Rode `python -m steam_nlp.cli annotation-agreement --first ouro --second reanotacao`.

### Passo a passo no Label Studio

```bash
docker compose -f docker/docker-compose.yaml --env-file .env up -d label-studio
python -m steam_nlp.cli annotation-sample --stage piloto     # se a amostra ainda não existir
```

1. Abra `http://localhost:8080` e entre com `LABEL_STUDIO_USERNAME` e `LABEL_STUDIO_PASSWORD`
   do `.env`.
2. **Create Project** com o nome da etapa (ex.: `piloto`).
3. Em **Labeling Setup**, escolha **Custom template** e cole o conteúdo de
   `data/annotations/<snapshot>/<etapa>/label_config.xml` na aba **Code**.
4. Em **Data Import**, envie `data/annotations/<snapshot>/<etapa>/tasks.json`.
5. Anote pela ordem das tarefas (a amostra já vem embaralhada).
6. Ao terminar (ou para salvar o progresso), use **Export** → **JSON** e importe no projeto:

```bash
python -m steam_nlp.cli annotation-import --stage piloto --file ~/Downloads/<arquivo exportado>.json
```

A importação guarda o arquivo exportado sem alteração, mostra quantas reviews faltam e aponta
problemas (aspecto marcado sem polaridade, ironia não marcada). Corrija no Label Studio, exporte e
importe de novo; vale sempre a importação mais recente.

## 8. Casos decididos durante a anotação

Os casos de DLC foram decididos durante a anotação do ouro, sem mudar a taxonomia (o piloto ainda
não tinha sido anotado, PROJETO.md D018). Os da calibração vieram da comparação do piloto, anotado
depois, com os rótulos do Opus (PROJETO.md D025).

### Calibração com o piloto

| Caso | Aspecto |
|---|---|
| Balanceamento de armas, classes, personagens ou equipes ("personagem quebrado", "arma apelona", "desbalanceado") | `JOGABILIDADE` (não `DIFICULDADE`) |
| "Vale a pena" ligado à compra ou ao preço ("vale a pena comprar", "na promoção vale a pena") | `PRECO` |
| "Vale a pena" como recomendação geral ("pra quem gosta de história vale a pena") | nenhum aspecto por causa da expressão |
| Jogar com amigos ou em cooperativo ("joguei com meu irmão e foi divertido"), mesmo sem falar de servidores | `COMUNIDADE` |
| O jogo receber ou não atualizações e correções ("estão corrigindo os bugs", "os updates são bons") | `SUPORTE` |
| O que uma atualização trouxe (modos, mapas, itens) | `CONTEUDO` |
| Desrespeito ou descaso com o consumidor e com os jogadores ("o desrespeito é tanto", "descaso com os jogadores") | `SUPORTE` |
| Cobrança concreta com acusação de desrespeito ("DLC de armadura de cavalo… o desrespeito é tanto") | `MONETIZACAO` e `SUPORTE` |
| "Vale cada centavo", "valeu meu dinheiro", mesmo sem citar o preço | `PRECO` |
| Elogio ou crítica curta à jogabilidade ("boa jogabilidade", "gameplay legal", "gostei do combate") | `JOGABILIDADE` |
| Dublagem, tradução ou legendas no idioma do jogador (português), ou a falta delas | `LOCALIZACAO` |
| Progressão (evolução do personagem, níveis, desbloqueios) | `JOGABILIDADE` |
| Variedade de builds (combinações de habilidades, equipamentos e atributos): é a profundidade do sistema de jogo | `JOGABILIDADE` |
| Grind: repetir atividades para conseguir avançar | `DIFICULDADE` |
| Dificuldade reclamada com carinho explícito, quando o autor deixa claro que gosta ("VAI TOMAR NO C*, JOGO DIFÍCIL DA PORRA. Mas eu amo :3", "apanho, apanho, mas é dahora") | `DIFICULDADE` = `POS` |
| Dificuldade citada sem reclamação nem carinho explícito ("muito bom e viciante e difícil também") | `DIFICULDADE` = `NEU` (`NEG` só quando o autor reclama da dificuldade) |
| Batalhas de chefe elogiadas ou criticadas como luta ("amei cada uma das batalhas de boss") | `JOGABILIDADE` (`DIFICULDADE` só quando fala do desafio) |
| Ficar sem missão, o jogo não mostrar como avançar: falha de design de missões e de orientação do jogador | `JOGABILIDADE` |
| Reaproveitamento visual ("a única crítica é as re-skins de bosses"): crítica à direção de arte | `ARTE` (não `CONTEUDO`) |
| Piada ou referência à história sem opinião explícita ("dá pra levar chicotada da Megaera na cama 10/10") | nenhum aspecto (não é `NARRATIVA`) |
| Especulação ou teoria da comunidade sobre o futuro do jogo ("estão até teorizando que vai ter mais vocações"): nada concreto | nenhum aspecto |
| Manter ou perder o interesse depois de zerar, platinar ou fazer runs ("mesmo depois de platinar dá vontade de jogar mais", "depois da segunda run não me prendeu mais", NG+1, NG+2) | `CONTEUDO` (rejogabilidade) |
| End game, jogo incompleto ou "feito pela metade" | `CONTEUDO` |
| Tamanho da base de jogadores ("o jogo não cresce em número de players") | `COMUNIDADE` |
| Ganância da empresa | `SUPORTE`, e também `MONETIZACAO` quando vem com cobrança concreta ("ganância corporativa, o jogo é repleto de microtransação") |
| Crítica relativizada pelo próprio autor ("mesmo com fases repetitivas, não chega a ser um problema", "trama batida, mas ok") | polaridade `NEU` |
| Crítica compensada por outro aspecto ("a variedade de áreas deixou a desejar, porém compensa com a trama") | cada aspecto com a sua polaridade (`CONTEUDO` = `NEG`, `NARRATIVA` = `POS`) |
| O que o personagem faz na jogatina ("o protagonista tem uma única interação") | `JOGABILIDADE` (não `NARRATIVA`) |
| Anúncio dos devs sobre o que vem por aí ("já disseram o que vai ser alterado") | no máximo `SUPORTE` (promessa), nunca `CONTEUDO` nem `JOGABILIDADE` |
| Fechamento ou falência do jogo falando da atitude da empresa | `SUPORTE` = `NEG`; só a notícia ("o jogo já faliu") não tem aspecto |
| Decisão do estúdio de tirar ou mudar algo ("remover a classe assassino foi cagada do estúdio") | `SUPORTE` |
| Deslocamento pelo mapa e viagem rápida ("tem que andar vários quilômetros", fast travel) | `JOGABILIDADE` |
| "Divertido", "gostoso de jogar", "viciante" sozinhos | nenhum aspecto (elogio geral; `JOGABILIDADE` precisa nomear jogabilidade, combate, mecânica ou controles) |
| Microtransação que o autor diz não atrapalhar ("as microtransações são completamente ignoráveis") | `MONETIZACAO` = `POS` |
| Preço citado como fato, sem avaliação ("paguei 70 reais") | nenhum aspecto |
| Recomendação por perfil de jogador ("se você quer zerar rápido, nem vale a pena comprar") | `PRECO` = `NEU`; defeito sob condição ("no PC fraco trava") continua `NEG` |
| Rejogabilidade dita sobre o jogo ("dá para zerar algumas vezes testando builds", NG+) | `CONTEUDO` |
| Horas que o jogador passou ("joguei mais de 100 horas") | nenhum aspecto por causa disso |
| "Dublagem" ou "dubladores" sem dizer o idioma ("a dublagem é ótima") | `LOCALIZACAO` (decida pelo texto, não pelo que se sabe do jogo) |
| Vozes que o texto diz serem em outro idioma ("dublagem (inglês)", "vozes originais") | `NARRATIVA` |

### DLC

Muitas reviews falam de DLC. Não há aspecto próprio para DLC: o que decide é **do que a review
reclama ou elogia**.

| A review fala de | Aspecto |
|---|---|
| Cobrança da DLC: preço, "jogo picotado em DLC", conteúdo que deveria vir no jogo base | `MONETIZACAO` |
| Conteúdo da DLC: quantidade, novas áreas, missões, se vale pelo que traz | `CONTEUDO` |
| Outra qualidade da DLC: história, dificuldade, bugs, desempenho | o aspecto dessa qualidade (`NARRATIVA`, `DIFICULDADE`, `BUGS`...) |
| As duas coisas ("a DLC é ótima, mas cara demais") | os dois aspectos, cada um com sua polaridade |
| Só cita a DLC, sem opinião sobre ela ("joguei com a DLC") | nenhum aspecto por causa da DLC |

Na dúvida, marque o aspecto mais próximo e explique no comentário "não coube". Se esses
comentários se acumularem, separar DLC do jogo base vira candidato a trabalho futuro.

Os rótulos do LLM (ouro e prata) foram gerados antes desta regra e não a recebem no prompt, para
não misturar duas versões de rótulo; o prompt já tratava DLC como cobrança (`MONETIZACAO`) pela
fronteira do `configs/aspects.yaml`.
