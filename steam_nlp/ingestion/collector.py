"""Estratégia de coleta das reviews da Steam, jogo a jogo, com retomada.

O que faz:
    Para cada idioma e jogo do configs/scraping.yaml, grava os detalhes da loja e
    pagina as reviews em duas fases:
      1. topo: a partir das mais recentes (cursor "*"). Na primeira coleta do jogo
         desce até o teto `max_reviews_per_game`, salvando o cursor a cada página.
         Nas seguintes, para ao encontrar uma página sem nenhuma review nova
         (emendou com o que já está no banco).
      2. fundo: se o banco ainda está abaixo do teto, retoma do cursor salvo e
         desce para reviews mais antigas.
    O teto é verificado a cada página, então pode ser ultrapassado em até uma
    página; numa retomada, as reviews novas do topo também podem ultrapassá-lo,
    porque parar antes de emendar com o banco deixaria um buraco na sequência.
    Cada página é gravada assim que chega; interromper não perde nada.

    Correções em relação ao coletor antigo (PROJETO.md O001):
      - página vazia é pedida de novo (`empty_page_retries`) antes de ser aceita,
        exceto quando o banco já tem o total informado pela Steam;
      - o jogo só é marcado "complete" se o banco tem pelo menos
        `completeness_ratio` do `total_reviews` da Steam; uma página vazia longe
        do total deixa o jogo "interrupted", e ele é retomado na próxima coleta;
      - se o cursor salvo não devolve nada logo na retomada, ele é descartado e a
        próxima coleta recomeça do topo;
      - redirecionamento da Steam (SteamBlockedError) interrompe a coleta inteira.

O que espera:
    O dicionário do configs/scraping.yaml, um SteamClient e um MongoStorage (ou
    objetos com os mesmos métodos, nos testes).

O que produz:
    Reviews e jogos gravados no banco, estado da coleta em `collection_state` e
    uma lista de GameCollectionResult, um por jogo e idioma.
"""

import logging
import time
from dataclasses import dataclass, field

from steam_nlp.ingestion.steam_client import REVIEW_FILTER_CODES, SteamBlockedError, SteamRequestError

logger = logging.getLogger(__name__)

STATUS_COMPLETE = "complete"              # histórico inteiro do jogo no banco
STATUS_TARGET_REACHED = "target_reached"  # teto atingido; a Steam tem mais
STATUS_INTERRUPTED = "interrupted"        # parou antes do teto e do fim; retomar

ALLOWED_REVIEW_FILTERS = tuple(REVIEW_FILTER_CODES)   # "helpful" faz o cursor nunca terminar
REQUIRED_KEYS = (
    "languages", "max_reviews_per_game", "review_filter", "reviews_per_page",
    "user_agent", "sleep_between_requests_seconds", "request_timeout_seconds",
    "max_retries", "retry_initial_delay_seconds", "retry_max_delay_seconds",
    "empty_page_retries", "empty_page_retry_delay_seconds", "completeness_ratio",
    "store_details_language", "games",
)


@dataclass
class GameCollectionResult:
    appid: int
    name: str
    language: str
    status: str
    new_reviews: int
    reviews_in_db: int
    steam_total_reviews: int | None
    problems: list[str] = field(default_factory=list)
    blocked: bool = False   # a Steam redirecionou o endpoint; a coleta inteira para


def validate_scraping_config(config: dict):
    missing = [key for key in REQUIRED_KEYS if key not in config]
    if missing:
        raise ValueError(f"configs/scraping.yaml: faltam as chaves {missing}")

    errors = []
    if config["review_filter"] not in ALLOWED_REVIEW_FILTERS:
        errors.append(f"review_filter deve ser um de {ALLOWED_REVIEW_FILTERS}")
    if not 1 <= config["reviews_per_page"] <= 100:
        errors.append("reviews_per_page deve estar entre 1 e 100")
    if config["max_reviews_per_game"] <= 0:
        errors.append("max_reviews_per_game deve ser positivo")
    if not 0 < config["completeness_ratio"] <= 1:
        errors.append("completeness_ratio deve estar em (0, 1]")
    if not config["languages"]:
        errors.append("languages não pode ser vazio")
    appids = [game["appid"] for game in config["games"]]
    repeated = sorted({appid for appid in appids if appids.count(appid) > 1})
    if repeated:
        errors.append(f"appids repetidos em games: {repeated}")
    if errors:
        raise ValueError("configs/scraping.yaml inválido:\n  - " + "\n  - ".join(errors))


def select_games(config: dict, appids: list[int] | None) -> list[dict]:
    """Jogos a coletar: todos do config, ou só os appids pedidos (que devem estar no config)."""
    if not appids:
        return list(config["games"])
    games_by_appid = {game["appid"]: game for game in config["games"]}
    unknown = [appid for appid in appids if appid not in games_by_appid]
    if unknown:
        raise ValueError(f"appids fora de configs/scraping.yaml: {unknown}; adicione-os lá para coletar")
    return [games_by_appid[appid] for appid in appids]


def run(config: dict, client, storage, appids: list[int] | None = None,
        max_reviews_per_game: int | None = None, sleep=time.sleep) -> list[GameCollectionResult]:
    """Coleta os jogos selecionados. Para tudo se a Steam redirecionar o endpoint."""
    validate_scraping_config(config)
    games = select_games(config, appids)
    target = max_reviews_per_game or config["max_reviews_per_game"]

    results = []
    for language in config["languages"]:
        for game in games:
            result = _collect_game(config, client, storage, game, language, target, sleep)
            results.append(result)
            if result.blocked:
                logger.error("\nColeta interrompida: %s", result.problems[-1])
                return results
    return results


def collection_status(config: dict, storage) -> list[dict]:
    """Uma linha por jogo e idioma: reviews no banco, total na Steam e status da coleta."""
    names = storage.get_game_names()
    rows = []
    for language in config["languages"]:
        counts = storage.count_reviews_by_game(language)
        for game in config["games"]:
            appid = game["appid"]
            state = storage.get_collection_state(appid, language, config["review_filter"])
            summary = state.get("query_summary") or {}
            rows.append({
                "appid": appid,
                "name": names.get(appid) or game["name"],
                "language": language,
                "reviews_in_db": counts.get(appid, 0),
                "steam_total_reviews": summary.get("total_reviews"),
                "review_score_desc": summary.get("review_score_desc"),
                "status": state.get("status", "não coletado"),
            })
    return rows


# --------------------------------------------------------------------------

def _collect_game(config, client, storage, game, language, target, sleep) -> GameCollectionResult:
    appid = game["appid"]
    name = game["name"]
    problems = []
    blocked = False
    collection = _GameCollection(config, client, storage, appid, language, target, sleep, problems)
    try:
        name = _store_app_details(config, client, storage, appid, problems) or name
        logger.info("[%s] %s (%s)", appid, name, language)
        status = collection.run()
    except SteamBlockedError as error:
        problems.append(f"bloqueio: {error}")
        blocked = True
        status = STATUS_INTERRUPTED
    except SteamRequestError as error:
        problems.append(f"erro na requisição: {error}")
        status = STATUS_INTERRUPTED
    except KeyboardInterrupt:
        collection.save(status=STATUS_INTERRUPTED, last_run={"problems": ["interrompido pelo usuário"]})
        raise

    collection.save(status=status, last_run={
        "max_reviews_per_game": target,
        "new_reviews": collection.new_reviews,
        "status": status,
        "problems": problems,
    })
    steam_total = collection.steam_total_reviews if collection.steam_total_reviews is not None else "?"
    logger.info("    %s: +%d novas, %d no banco, %s na Steam",
                status, collection.new_reviews, collection.reviews_in_db, steam_total)
    for problem in problems:
        logger.warning("    problema: %s", problem)
    return GameCollectionResult(appid, name, language, status, collection.new_reviews,
                                collection.reviews_in_db, collection.steam_total_reviews, problems, blocked)


def _store_app_details(config, client, storage, appid, problems) -> str | None:
    """Grava o appdetails do jogo. Falha aqui não impede a coleta das reviews."""
    try:
        details = client.fetch_app_details(appid, config["store_details_language"])
    except SteamBlockedError:
        raise
    except SteamRequestError as error:
        problems.append(f"appdetails falhou: {error}")
        return None
    if details is None:
        problems.append("appdetails sem dados (app removido da loja ou indisponível na região)")
        return None
    if details.get("steam_appid") != appid:
        problems.append(f"appdetails devolveu steam_appid {details.get('steam_appid')} para o app {appid}")
    storage.upsert_game(appid, details)
    return details.get("name")


class _GameCollection:
    """Estado de uma coleta de um jogo em um idioma, durante uma execução."""

    def __init__(self, config, client, storage, appid, language, target, sleep, problems):
        self.config = config
        self.client = client
        self.storage = storage
        self.appid = appid
        self.language = language
        self.review_filter = config["review_filter"]
        self.target = target
        self.sleep = sleep
        self.problems = problems

        state = storage.get_collection_state(appid, language, self.review_filter)
        self.deep_cursor = state.get("deep_cursor")
        self.steam_total_reviews = (state.get("query_summary") or {}).get("total_reviews")
        self.reviews_in_db = storage.count_reviews(appid, language)
        self.new_reviews = 0
        self.reached_empty_page = False

    def save(self, **fields):
        self.storage.save_collection_state(self.appid, self.language, self.review_filter, **fields)

    def run(self) -> str:
        resuming = self.deep_cursor is not None
        logger.info("    no banco: %d; teto %d; %s",
                    self.reviews_in_db, self.target, "retomando" if resuming else "primeira coleta")
        self._collect_from_top(resuming)
        if resuming and not self.reached_empty_page and self.reviews_in_db < self.target \
                and not self._is_complete():
            self._collect_from_deep_cursor()
        return self._final_status()

    def _collect_from_top(self, resuming: bool):
        cursor, seen_cursors, page_number = "*", {"*"}, 0
        while True:
            reviews, next_cursor = self._fetch_page(cursor)
            if not reviews:
                return
            page_number += 1
            new = self._store_page(reviews, "topo", page_number)
            if resuming and new == 0:
                return                          # emendou com o que já está no banco
            if not resuming:
                self.deep_cursor = next_cursor  # topo contíguo: é o ponto de retomada
                self.save(deep_cursor=next_cursor)
                if self.reviews_in_db >= self.target:
                    return
            # Numa retomada o teto não interrompe o topo: parar antes de emendar
            # deixaria um buraco entre as reviews novas e as já gravadas.
            if not self._is_new_cursor(next_cursor, seen_cursors):
                return
            cursor = next_cursor

    def _collect_from_deep_cursor(self):
        cursor, seen_cursors, page_number = self.deep_cursor, {self.deep_cursor}, 0
        while self.reviews_in_db < self.target:
            reviews, next_cursor = self._fetch_page(cursor)
            if not reviews:
                if page_number == 0 and not self._is_complete():
                    self.problems.append("o cursor salvo não devolveu reviews; foi descartado e "
                                         "a próxima coleta recomeça do topo")
                    self.deep_cursor = None
                    self.save(deep_cursor=None)
                return
            page_number += 1
            self._store_page(reviews, "fundo", page_number)
            if not self._is_new_cursor(next_cursor, seen_cursors):
                return
            self.deep_cursor = next_cursor
            self.save(deep_cursor=next_cursor)
            cursor = next_cursor

    def _fetch_page(self, cursor: str) -> tuple[list[dict], str | None]:
        """Reviews e próximo cursor. Lista vazia só depois de confirmada."""
        retries = self.config["empty_page_retries"]
        for attempt in range(retries + 1):
            response = self.client.fetch_reviews_page(
                self.appid, self.language, self.review_filter, cursor, self.config["reviews_per_page"])
            self._record_query_summary(response.get("query_summary") or {})
            reviews = response.get("reviews") or []
            if reviews:
                return reviews, response.get("cursor")
            if self._is_complete():
                break                           # vazio esperado: o banco já tem tudo
            if attempt < retries:
                delay = self.config["empty_page_retry_delay_seconds"]
                logger.warning("    página vazia com %d de %s no banco; nova tentativa em %ss",
                               self.reviews_in_db, self.steam_total_reviews, delay)
                self.sleep(delay)
        self.reached_empty_page = True
        return [], None

    def _record_query_summary(self, summary: dict):
        # Só a primeira página (cursor "*") traz os totais; as demais trazem só num_reviews.
        if "total_reviews" in summary:
            self.steam_total_reviews = summary["total_reviews"]
            self.save(query_summary=summary)

    def _store_page(self, reviews: list[dict], phase: str, page_number: int) -> int:
        new = self.storage.upsert_reviews(self.appid, self.language, reviews)
        self.new_reviews += new
        self.reviews_in_db += new
        logger.info("    %-5s pág %3d: %3d recebidas, +%3d novas, banco %d",
                    phase, page_number, len(reviews), new, self.reviews_in_db)
        return new

    def _is_new_cursor(self, next_cursor: str | None, seen_cursors: set) -> bool:
        if not next_cursor or next_cursor in seen_cursors:
            self.problems.append("a Steam repetiu o cursor; paginação interrompida para evitar loop")
            return False
        seen_cursors.add(next_cursor)
        return True

    def _is_complete(self) -> bool:
        if self.steam_total_reviews is None:
            return False
        return self.reviews_in_db >= self.config["completeness_ratio"] * self.steam_total_reviews

    def _final_status(self) -> str:
        if self._is_complete():
            return STATUS_COMPLETE
        if self.reviews_in_db >= self.target:
            return STATUS_TARGET_REACHED
        if self.reached_empty_page:
            self.problems.append(f"página vazia persistente com {self.reviews_in_db} de "
                                 f"{self.steam_total_reviews} reviews no banco")
        return STATUS_INTERRUPTED
