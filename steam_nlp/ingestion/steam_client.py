"""Cliente HTTP das APIs públicas da Steam (reviews e detalhes da loja).

O que faz:
    Faz as requisições aos endpoints `IUserReviewsService/GetAppReviews/v1` (reviews)
    e `api/appdetails` (loja), respeitando uma pausa mínima entre requisições e
    repetindo com espera exponencial em erros de rede, 429, 5xx e respostas que não
    são JSON. Não decide nada sobre a coleta: só busca e valida respostas.

    O endpoint antigo de reviews (`store.steampowered.com/appreviews`) foi
    descontinuado pela Valve e redireciona para a página inicial da loja
    (PROJETO.md O002, D010). No novo, os parâmetros vão num JSON em `input_json`,
    filtro, tipo de compra e tipo de review são números, e a resposta vem dentro
    de `response`, sem o campo `success`.

O que espera:
    Os parâmetros de rede do configs/scraping.yaml (user_agent, timeouts, pausas,
    retries) e, em cada chamada, appid, idioma, filtro e cursor.

O que produz:
    Para reviews, o conteúdo de `response` (query_summary, reviews, cursor,
    total_matching), sem alteração; para a loja, o `data` do appdetails. Levanta
    SteamBlockedError quando a Steam redireciona o endpoint (nenhuma requisição
    seguinte vai funcionar, então não há retry) e SteamRequestError quando a
    requisição falha depois de todas as tentativas ou a resposta não tem o
    formato esperado.
"""

import json
import logging
import time

import requests

REVIEWS_URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"
APP_DETAILS_URL = "https://store.steampowered.com/api/appdetails"

# Enums do GetAppReviews (partner.steamgames.com/doc/webapi/IUserReviewsService).
# Só "recent" e "updated" são aceitos: "helpful" (0), como o antigo filter=all,
# ordena por utilidade e faz o cursor nunca terminar; "funny" (3) não é usado.
REVIEW_FILTER_CODES = {"recent": 1, "updated": 2}
PURCHASE_TYPE_ALL = 1   # 0 (o padrão da API) traria só compras na Steam e omitiria chaves externas
REVIEW_TYPE_ALL = 0     # positivas e negativas; os totais do query_summary só vêm com 0

logger = logging.getLogger(__name__)


class SteamRequestError(Exception):
    """Requisição à Steam falhou depois de todas as tentativas."""


class SteamBlockedError(SteamRequestError):
    """A Steam redirecionou o endpoint; a coleta inteira deve parar."""


class _RetryableError(Exception):
    """Falha transitória: a requisição pode ser repetida."""


class SteamClient:
    def __init__(
        self,
        user_agent: str,
        request_timeout_seconds: float,
        sleep_between_requests_seconds: float,
        max_retries: int,
        retry_initial_delay_seconds: float,
        retry_max_delay_seconds: float,
        session=None,
        sleep=time.sleep,
        clock=time.monotonic,
    ):
        self.headers = {"User-Agent": user_agent}
        self.request_timeout_seconds = request_timeout_seconds
        self.sleep_between_requests_seconds = sleep_between_requests_seconds
        self.max_retries = max_retries
        self.retry_initial_delay_seconds = retry_initial_delay_seconds
        self.retry_max_delay_seconds = retry_max_delay_seconds
        self.session = session or requests.Session()
        self._sleep = sleep
        self._clock = clock
        self._last_request_at = None

    @classmethod
    def from_config(cls, config: dict) -> "SteamClient":
        return cls(
            user_agent=config["user_agent"],
            request_timeout_seconds=config["request_timeout_seconds"],
            sleep_between_requests_seconds=config["sleep_between_requests_seconds"],
            max_retries=config["max_retries"],
            retry_initial_delay_seconds=config["retry_initial_delay_seconds"],
            retry_max_delay_seconds=config["retry_max_delay_seconds"],
        )

    def fetch_reviews_page(self, appid: int, language: str, review_filter: str,
                           cursor: str, reviews_per_page: int) -> dict:
        """Uma página de reviews: o conteúdo de `response` (reviews, cursor, query_summary)."""
        if review_filter not in REVIEW_FILTER_CODES:
            raise ValueError(f"review_filter deve ser um de {sorted(REVIEW_FILTER_CODES)}")
        request_body = {
            "appid": appid,
            "filter": REVIEW_FILTER_CODES[review_filter],
            "languages": [language],
            "num_per_page": reviews_per_page,
            "purchase_type": PURCHASE_TYPE_ALL,
            "review_type": REVIEW_TYPE_ALL,
            "cursor": cursor,
        }
        # requests faz o URL-encode do JSON (o cursor tem +, / e =)
        data = self._get_json(REVIEWS_URL, {"input_json": json.dumps(request_body)})
        response = data.get("response") if isinstance(data, dict) else None
        if not isinstance(response, dict):
            raise SteamRequestError(f"GetAppReviews do app {appid} respondeu sem o objeto 'response': "
                                    f"{str(data)[:200]}")
        return response

    def fetch_app_details(self, appid: int, language: str) -> dict | None:
        """Objeto `data` do appdetails como veio da loja, ou None se a loja não tem o app."""
        response = self._get_json(APP_DETAILS_URL, {"appids": appid, "l": language})
        # A Steam às vezes responde com a chave de outro app (ex.: uma DLC) e o
        # steam_appid certo dentro de data; por isso aceita a única entrada que vier.
        entry = response.get(str(appid))
        if entry is None and len(response) == 1:
            entry = next(iter(response.values()))
        if not entry or not entry.get("success") or not entry.get("data"):
            return None
        return entry["data"]

    def _get_json(self, url: str, params: dict) -> dict:
        delay = self.retry_initial_delay_seconds
        for attempt in range(1, self.max_retries + 1):
            try:
                return self._request_once(url, params)
            except _RetryableError as error:
                if attempt == self.max_retries:
                    raise SteamRequestError(f"{url}: {error} (após {attempt} tentativas)") from error
                logger.warning("    tentativa %d falhou (%s); aguardando %.0fs", attempt, error, delay)
                self._sleep(delay)
                delay = min(delay * 2, self.retry_max_delay_seconds)
        raise AssertionError("inalcançável")

    def _request_once(self, url: str, params: dict) -> dict:
        self._wait_minimum_interval()
        try:
            response = self.session.get(
                url, params=params, headers=self.headers,
                timeout=self.request_timeout_seconds,
                allow_redirects=False,   # redirecionamento indica bloqueio, não deve ser seguido
            )
        except requests.RequestException as error:
            raise _RetryableError(f"erro de rede: {error}") from error

        status = response.status_code
        if 300 <= status < 400:
            location = response.headers.get("Location", "?")
            raise SteamBlockedError(
                f"a Steam redirecionou {url} para {location} (HTTP {status}); "
                "o endpoint provavelmente foi descontinuado ou mudou de endereço "
                "(o antigo appreviews passou a redirecionar assim; veja docs/steam_api.md)"
            )
        if status == 429 or status >= 500:
            raise _RetryableError(f"HTTP {status}")
        if status != 200:
            raise SteamRequestError(f"{url}: HTTP {status}")
        try:
            return response.json()
        except ValueError as error:
            raise _RetryableError("resposta não é JSON") from error

    def _wait_minimum_interval(self):
        now = self._clock()
        if self._last_request_at is not None:
            remaining = self.sleep_between_requests_seconds - (now - self._last_request_at)
            if remaining > 0:
                self._sleep(remaining)
                now = self._clock()
        self._last_request_at = now
