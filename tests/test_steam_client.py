import json

import pytest
import requests

from steam_nlp.ingestion.steam_client import SteamBlockedError, SteamClient, SteamRequestError


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, headers=None):
        self.status_code = status_code
        self._json_data = json_data
        self.headers = headers or {}

    def json(self):
        if self._json_data is None:
            raise ValueError("não é JSON")
        return self._json_data


class FakeSession:
    """Devolve as respostas na ordem; um item Exception é levantado em vez de devolvido."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def make_client(responses, sleeps, max_retries=4, sleep_between_requests_seconds=0, clock=lambda: 0.0):
    session = FakeSession(responses)
    client = SteamClient(
        user_agent="teste", request_timeout_seconds=1,
        sleep_between_requests_seconds=sleep_between_requests_seconds,
        max_retries=max_retries, retry_initial_delay_seconds=5, retry_max_delay_seconds=8,
        session=session, sleep=sleeps.append, clock=clock,
    )
    return client, session


# Formato do GetAppReviews: tudo dentro de "response", sem "success".
REVIEWS_RESPONSE = {
    "query_summary": {"num_reviews": 1, "total_reviews": 97955, "review_score_desc": "Overwhelmingly Positive"},
    "reviews": [{"recommendationid": "239320484", "weighted_vote_score": 0.52, "refunded": False}],
    "cursor": "AoJw8dqO0qEDfMD2kAc=",
    "total_matching": 97955,
}
REVIEWS_OK = {"response": REVIEWS_RESPONSE}


def test_fetch_reviews_page_sends_parameters_as_input_json_without_following_redirects():
    client, session = make_client([FakeResponse(json_data=REVIEWS_OK)], sleeps=[])

    client.fetch_reviews_page(730, "brazilian", "recent", "AoJ+/=", 100)

    call = session.calls[0]
    assert call["url"] == "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"
    assert list(call["params"]) == ["input_json"]
    assert json.loads(call["params"]["input_json"]) == {
        "appid": 730,
        "filter": 1,                 # recent
        "languages": ["brazilian"],
        "num_per_page": 100,
        "purchase_type": 1,          # todas as compras (0, o padrão da API, omite chaves externas)
        "review_type": 0,            # positivas e negativas
        "cursor": "AoJ+/=",
    }
    assert call["allow_redirects"] is False
    assert call["headers"] == {"User-Agent": "teste"}


def test_fetch_reviews_page_returns_the_response_object_unchanged():
    client, _ = make_client([FakeResponse(json_data=REVIEWS_OK)], sleeps=[])

    assert client.fetch_reviews_page(730, "brazilian", "recent", "*", 100) == REVIEWS_RESPONSE


def test_updated_filter_is_sent_as_its_enum_code():
    client, session = make_client([FakeResponse(json_data=REVIEWS_OK)], sleeps=[])

    client.fetch_reviews_page(730, "brazilian", "updated", "*", 100)

    assert json.loads(session.calls[0]["params"]["input_json"])["filter"] == 2


@pytest.mark.parametrize("review_filter", ["all", "helpful", "funny"])
def test_filters_that_never_end_or_are_unused_are_rejected_before_any_request(review_filter):
    client, session = make_client([], sleeps=[])

    with pytest.raises(ValueError, match="review_filter"):
        client.fetch_reviews_page(730, "brazilian", review_filter, "*", 100)
    assert session.calls == []


def test_retries_rate_limit_and_server_errors_with_exponential_delay():
    sleeps = []
    client, session = make_client(
        [FakeResponse(429), FakeResponse(503), requests.ConnectionError("caiu"), FakeResponse(json_data=REVIEWS_OK)],
        sleeps,
    )

    assert client.fetch_reviews_page(1, "brazilian", "recent", "*", 100) == REVIEWS_RESPONSE
    assert len(session.calls) == 4
    assert sleeps == [5, 8, 8]   # dobra a cada tentativa, limitado a retry_max_delay_seconds


def test_gives_up_after_max_retries_on_non_json_response():
    sleeps = []
    client, session = make_client([FakeResponse(json_data=None)] * 4, sleeps)

    with pytest.raises(SteamRequestError, match="não é JSON"):
        client.fetch_reviews_page(1, "brazilian", "recent", "*", 100)
    assert len(session.calls) == 4


def test_redirect_raises_blocked_error_without_retrying():
    client, session = make_client(
        [FakeResponse(302, headers={"Location": "https://store.steampowered.com/"})], sleeps=[])

    with pytest.raises(SteamBlockedError, match="descontinuado"):
        client.fetch_reviews_page(1, "brazilian", "recent", "*", 100)
    assert len(session.calls) == 1


def test_client_error_is_not_retried():
    client, session = make_client([FakeResponse(404)], sleeps=[])

    with pytest.raises(SteamRequestError, match="HTTP 404"):
        client.fetch_reviews_page(1, "brazilian", "recent", "*", 100)
    assert len(session.calls) == 1


@pytest.mark.parametrize("body", [{"success": 1, "reviews": []}, {"response": []}, []])
def test_reviews_response_without_response_object_is_an_error(body):
    client, _ = make_client([FakeResponse(json_data=body)], sleeps=[])

    with pytest.raises(SteamRequestError, match="'response'"):
        client.fetch_reviews_page(1, "brazilian", "recent", "*", 100)


def test_empty_response_object_is_returned_for_the_collector_to_decide():
    client, _ = make_client([FakeResponse(json_data={"response": {}})], sleeps=[])

    assert client.fetch_reviews_page(1, "brazilian", "recent", "*", 100) == {}


def test_waits_minimum_interval_between_requests():
    sleeps = []
    times = iter([10.0, 10.5, 11.5])
    client, _ = make_client([FakeResponse(json_data=REVIEWS_OK)] * 2, sleeps,
                            sleep_between_requests_seconds=1.5, clock=lambda: next(times))

    client.fetch_reviews_page(1, "brazilian", "recent", "*", 100)
    client.fetch_reviews_page(1, "brazilian", "recent", "abc", 100)

    assert sleeps == [1.0]   # 1,5 s de intervalo menos os 0,5 s já passados


def test_fetch_app_details_returns_data_as_received():
    data = {"name": "Hades", "steam_appid": 1145360, "genres": [{"id": "25"}]}
    client, _ = make_client([FakeResponse(json_data={"1145360": {"success": True, "data": data}})], sleeps=[])

    assert client.fetch_app_details(1145360, "brazilian") == data


def test_fetch_app_details_accepts_single_entry_under_another_key():
    data = {"name": "Jogo", "steam_appid": 10}
    client, _ = make_client([FakeResponse(json_data={"99": {"success": True, "data": data}})], sleeps=[])

    assert client.fetch_app_details(10, "brazilian") == data


def test_fetch_app_details_returns_none_when_store_has_no_data():
    client, _ = make_client([FakeResponse(json_data={"10": {"success": False}})], sleeps=[])

    assert client.fetch_app_details(10, "brazilian") is None
