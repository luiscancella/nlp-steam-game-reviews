"""Rótulos de aspecto, polaridade e ironia por um LLM (Ollama local ou Claude via Claude Code).

O que faz:
    Monta o prompt a partir do configs/aspects.yaml e das regras do guia de
    anotação (docs/guia_anotacao.md), com quatro exemplos fictícios (nenhum tirado
    da base), e pede ao LLM uma resposta JSON restrita a um schema: a lista de
    aspectos mencionados, cada um com polaridade e o trecho da review que o
    menciona, e se há linguagem não literal. Aspecto cujo trecho não aparece na
    review é descartado: sem a evidência, o modelo de 7B listava aspectos não
    citados como NEU (PROJETO.md D017). Converte a resposta para o mesmo formato
    das anotações humanas (aspect_<CÓDIGO>, irony), para comparar com
    evaluation.agreement e treinar os classificadores. Resposta inválida é pedida
    de novo até `max_attempts`; depois, a review fica com o erro registrado e sem
    rótulos.

O que espera:
    Reviews com recommendationid, game_name e review; o dicionário de aspectos;
    um cliente com o método `chat(messages, schema) -> str` (OllamaClient,
    ClaudeCodeClient, ou um falso nos testes).

O que produz:
    Para cada review, um dicionário com recommendationid, irony, aspect_<CÓDIGO>,
    os aspectos descartados por falta de evidência, a resposta bruta do LLM, o
    número de tentativas e o erro (se houver).

    A resposta é limitada a `max_response_tokens` (sem limite, o modelo às vezes
    repetia texto até encher o contexto e a requisição estourava o tempo). Resposta
    cortada vira JSON inválido e é pedida de novo; estouro de tempo também conta
    como tentativa falha. Falha de conexão com o Ollama interrompe a execução.

    O ClaudeCodeClient roda `claude -p` (Claude Code sem interface, com o plano do
    usuário) uma vez por review: o prompt deste módulo substitui o prompt do Claude
    Code, sem ferramentas, sem plugins nem configurações do usuário, sem sessão
    salva e numa pasta temporária vazia, para o modelo ver só a review. Como o
    `claude -p` recebe uma única mensagem, os exemplos vão no fim do prompt de
    sistema em vez de pares usuário/assistente. Limite de uso do plano interrompe a
    execução (LabelerStopped); a próxima execução continua do progresso salvo.
"""

import json
import re
import subprocess
import tempfile
import unicodedata

import requests

POLARITIES = ("POS", "NEG", "NEU")


class LabelerError(Exception):
    """Falha de uma tentativa (resposta ausente, tempo esgotado); a review é pedida de novo."""


class LabelerStopped(RuntimeError):
    """O rotulador não pode continuar agora (ex.: limite de uso do plano); interrompe a execução."""

def _aspect(code: str, polarity: str, evidence: str) -> dict:
    return {"codigo": code, "polaridade": polarity, "trecho": evidence}


EXAMPLES = [
    ("Jogo X", "Roda liso no meu PC fraco, mas a história é fraca e o final decepciona.",
     {"aspectos": [_aspect("DESEMPENHO", "POS", "Roda liso no meu PC fraco"),
                   _aspect("NARRATIVA", "NEG", "a história é fraca e o final decepciona")], "ironia": False}),
    ("Jogo Y", "Adorei pagar 300 reais para ficar olhando tela de carregamento. 10/10, obra-prima.",
     {"aspectos": [_aspect("PRECO", "NEG", "Adorei pagar 300 reais"),
                   _aspect("DESEMPENHO", "NEG", "ficar olhando tela de carregamento")], "ironia": True}),
    ("Jogo Z", "Jogo foda demais, recomendo pra todo mundo!",
     {"aspectos": [], "ironia": False}),
    ("Jogo W", "A dublagem em português ficou ótima, mas a empresa abandonou o jogo e nunca corrigiu os crashes.",
     {"aspectos": [_aspect("LOCALIZACAO", "POS", "A dublagem em português ficou ótima"),
                   _aspect("SUPORTE", "NEG", "a empresa abandonou o jogo"),
                   _aspect("DESEMPENHO", "NEG", "nunca corrigiu os crashes")], "ironia": False}),
]


def system_prompt(aspects: dict) -> str:
    aspect_lines = "\n".join(
        f"- {code} ({aspect['name']}): {aspect['covers']} Fronteira: {' '.join(aspect['boundaries'].split())}"
        for code, aspect in aspects.items())
    return f"""Você anota reviews de jogos da Steam escritas em português do Brasil.

Para a review, identifique os ASPECTOS mencionados e a POLARIDADE de cada um, e diga se há linguagem não literal.

Aspectos possíveis:
{aspect_lines}

Regras:
1. Marque um aspecto só se houver menção explícita ou paráfrase clara. Não infira. Decida só pelo que está escrito na review, sem usar o que você sabe sobre o jogo (se tem dublagem em português, se foi atualizado etc.). Opinião genérica sobre o jogo todo ("jogo ruim", "recomendo demais", "obra-prima", "divertido", "gostoso de jogar", "viciante") não tem aspecto. Zero aspectos é válido e comum.
   Liste SOMENTE os aspectos mencionados. Aspecto não mencionado não aparece no JSON: nunca use NEU para dizer que o aspecto não foi citado.
2. Polaridade em relação ao aspecto, não ao jogo: POS (elogio), NEG (crítica) ou NEU (menção factual sem julgamento). "Os gráficos salvam esse desastre" é ARTE POS.
3. Reclamação condicional sobre um defeito é NEG ("no PC fraco trava"); recomendação por perfil de jogador é NEU ("se você quer zerar rápido, nem vale a pena comprar"). Palavrão não determina polaridade ("foda demais" é elogio).
4. Elogio e crítica equilibrados ao mesmo aspecto: NEU. Crítica relativizada pelo próprio autor também é NEU ("mesmo com fases repetitivas, não chega a ser um problema", "trama batida, mas ok"). Compensação vinda de outro aspecto não neutraliza ("a variedade de áreas deixou a desejar, porém compensa com a trama" é CONTEUDO NEG e NARRATIVA POS).
5. ironia = true quando o sentido literal contradiz a intenção evidente do autor (hipérbole absurda, autodepreciação humorística, "10/10" depois de uma lista de defeitos, elogio a algo claramente ruim). Opinião mista por aspecto não é ironia. Em review irônica, a polaridade segue a intenção do autor, não o sentido literal.
6. Review em formato de checklist (caixinhas marcadas para gráficos, dificuldade etc.): cada item marcado conta como menção ao aspecto, e a opção marcada dá a polaridade.
7. Letras de música, hinos e histórias inventadas sem relação com o jogo não têm aspecto. Piada ou referência a algo do jogo sem opinião explícita também não. Especulação ou teoria sobre o futuro do jogo ("estão até teorizando que vai ter mais vocações") não tem aspecto: avalie o jogo pelo que a review diz que ele é.

Para cada aspecto, copie em "trecho" as palavras exatas da review que o mencionam. Se não houver trecho que mencione o aspecto, não liste o aspecto.

Responda só com JSON: {{"aspectos": [{{"codigo": "CÓDIGO", "polaridade": "POS|NEG|NEU", "trecho": "palavras exatas da review"}}, ...], "ironia": true|false}}, usando apenas os códigos acima."""


def response_schema(aspects: dict) -> dict:
    return {
        "type": "object",
        "properties": {
            "aspectos": {"type": "array", "items": {
                "type": "object",
                "properties": {"codigo": {"type": "string", "enum": list(aspects)},
                               "polaridade": {"type": "string", "enum": list(POLARITIES)},
                               "trecho": {"type": "string"}},
                "required": ["codigo", "polaridade", "trecho"]}},
            "ironia": {"type": "boolean"},
        },
        "required": ["aspectos", "ironia"],
    }


def _normalize(text: str) -> str:
    text = "".join(c for c in unicodedata.normalize("NFKD", str(text).lower()) if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def has_evidence(evidence: str, review: str) -> bool:
    """O trecho citado aparece na review (ignorando caixa, acentos, pontuação e espaços)?"""
    evidence = _normalize(evidence)
    return bool(evidence) and evidence in _normalize(review)


def user_message(game: str, review: str) -> str:
    return f'Jogo: {game}\nReview:\n"""\n{review}\n"""'


def messages_for(aspects: dict, game: str, review: str) -> list[dict]:
    messages = [{"role": "system", "content": system_prompt(aspects)}]
    for example_game, example_review, answer in EXAMPLES:
        messages += [{"role": "user", "content": user_message(example_game, example_review)},
                     {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}]
    messages.append({"role": "user", "content": user_message(game, review)})
    return messages


def parse_response(text: str, aspects: dict, review: str) -> dict:
    """Converte a resposta em aspect_<CÓDIGO> e irony, descartando aspectos sem evidência.

    Levanta ValueError se a resposta for inválida. Se o mesmo aspecto vier mais de uma
    vez, vale a primeira ocorrência com evidência.
    """
    try:
        answer = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"resposta não é JSON: {error}") from error
    if not isinstance(answer, dict) or not isinstance(answer.get("aspectos"), list) \
            or not isinstance(answer.get("ironia"), bool):
        raise ValueError("resposta sem 'aspectos' (lista) ou 'ironia' (booleano)")
    labels, discarded = {}, []
    for item in answer["aspectos"]:
        if not isinstance(item, dict) or item.get("codigo") not in aspects or item.get("polaridade") not in POLARITIES:
            raise ValueError(f"item de aspecto inválido: {item}")
        if not has_evidence(item.get("trecho", ""), review):
            discarded.append(item["codigo"])
        elif item["codigo"] not in labels:
            labels[item["codigo"]] = item["polaridade"]
    return {"irony": answer["ironia"], **{f"aspect_{code}": labels.get(code) for code in aspects},
            "discarded_without_evidence": discarded}


def label_review(client, aspects: dict, recommendation_id: str, game: str, review: str, max_attempts: int) -> dict:
    messages = messages_for(aspects, game, review)
    schema = response_schema(aspects)
    error = None
    raw = None
    for attempt in range(1, max_attempts + 1):
        try:
            raw = client.chat(messages, schema)
        except requests.Timeout as timeout:
            error = f"tempo esgotado: {timeout}"
            continue
        except requests.HTTPError as server_error:
            # o Ollama responde 500 quando aborta uma resposta em repetição ("token repeat limit reached")
            body = server_error.response.text[:200] if server_error.response is not None else ""
            error = f"erro do servidor: {server_error} {body}".strip()
            continue
        except LabelerError as failure:
            error = str(failure)
            continue
        try:
            return {"recommendationid": recommendation_id, **parse_response(raw, aspects, review),
                    "raw_response": raw, "attempts": attempt, "error": None}
        except ValueError as problem:
            error = str(problem)
    return {"recommendationid": recommendation_id, "irony": None, **{f"aspect_{code}": None for code in aspects},
            "discarded_without_evidence": [], "raw_response": raw, "attempts": max_attempts, "error": error}


class OllamaClient:
    def __init__(self, model: str, url: str, temperature: float, seed: int, timeout_seconds: float,
                 max_response_tokens: int):
        self.model = model
        self.url = url.rstrip("/")
        self.options = {"temperature": temperature, "seed": seed, "num_predict": max_response_tokens}
        self.timeout_seconds = timeout_seconds

    @classmethod
    def from_config(cls, settings: dict) -> "OllamaClient":
        return cls(settings["model"], settings["url"], settings["temperature"], settings["seed"],
                   settings["timeout_seconds"], settings["max_response_tokens"])

    def chat(self, messages: list[dict], schema: dict) -> str:
        response = requests.post(f"{self.url}/api/chat", timeout=self.timeout_seconds, json={
            "model": self.model, "messages": messages, "format": schema, "stream": False,
            "options": self.options, "keep_alive": "30m"})
        response.raise_for_status()
        return response.json()["message"]["content"]


def single_prompt(messages: list[dict]) -> tuple[str, str]:
    """Converte as mensagens em (prompt de sistema com os exemplos no fim, mensagem final do usuário)."""
    system, *examples, last = messages
    pairs = [(examples[i]["content"], examples[i + 1]["content"]) for i in range(0, len(examples), 2)]
    rendered = "\n\n".join(f"{question}\nResposta: {reply}" for question, reply in pairs)
    return f"{system['content']}\n\n# Exemplos\n\n{rendered}", last["content"]


class ClaudeCodeClient:
    def __init__(self, model: str, effort: str, timeout_seconds: float, executable: str = "claude"):
        self.model = model
        self.effort = effort
        self.timeout_seconds = timeout_seconds
        self.executable = executable

    @classmethod
    def from_config(cls, settings: dict) -> "ClaudeCodeClient":
        return cls(settings["model"], settings["effort"], settings["timeout_seconds"])

    def command(self, system: str, prompt: str, schema: dict) -> list[str]:
        return [self.executable, "-p", "--safe-mode", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
                "--model", self.model, "--effort", self.effort, "--output-format", "json",
                "--system-prompt", system, "--json-schema", json.dumps(schema, ensure_ascii=False), prompt]

    def chat(self, messages: list[dict], schema: dict) -> str:
        system, prompt = single_prompt(messages)
        with tempfile.TemporaryDirectory() as empty_dir:
            try:
                finished = subprocess.run(self.command(system, prompt, schema), cwd=empty_dir, capture_output=True,
                                          text=True, encoding="utf-8", timeout=self.timeout_seconds)
            except subprocess.TimeoutExpired as timeout:
                raise LabelerError(f"tempo esgotado: {timeout}") from timeout
        try:
            result = json.loads(finished.stdout)
        except json.JSONDecodeError as error:
            raise LabelerError(f"saída do claude não é JSON (código {finished.returncode}): "
                               f"{(finished.stderr or finished.stdout)[:200]}") from error
        if result.get("is_error"):
            message = str(result.get("result", ""))[:200]
            if result.get("api_error_status") == 429 or "limit" in message.lower():
                raise LabelerStopped(f"limite de uso do Claude: {message}")
            raise LabelerError(f"erro do claude: {result.get('subtype')} {message}".strip())
        if result.get("structured_output") is None:
            raise LabelerError(f"resposta sem saída estruturada: {str(result.get('result', ''))[:200]}")
        return json.dumps(result["structured_output"], ensure_ascii=False)
