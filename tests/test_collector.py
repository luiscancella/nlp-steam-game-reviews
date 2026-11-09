import copy

import pytest

from steam_nlp.ingestion import collector
from steam_nlp.ingestion.steam_client import SteamBlockedError, SteamRequestError


def review(recommendation_id):
    return {"recommendationid": recommendation_id, "review": f"texto {recommendation_id}", "voted_up": True}


class FakeSteamApi:
    """Steam simulada no formato do GetAppReviews (conteúdo de "response", sem "success").

    Reviews da mais recente para a mais antiga.

    O cursor aponta para a posição depois de uma review, como o da Steam, então
    reviews novas no topo não deslocam um cursor salvo. `expire_cursors()` invalida
    os cursores emitidos até ali (hipótese de cursor que expira, PROJETO.md O001).
    """

    def __init__(self, reviews_by_appid, total_reviews_by_appid=None):
        self.reviews_by_appid = {appid: list(reviews) for appid, reviews in reviews_by_appid.items()}
        self.total_reviews_by_appid = total_reviews_by_appid or {}
        self.generation = 0
        self.empty_responses = {}       # (appid, cursor) -> quantas vezes responder vazio antes do normal
        self.always_empty_after = {}    # appid -> recommendationid após o qual só vem página vazia
        self.repeat_cursor = set()      # appids cuja paginação devolve sempre o mesmo cursor
        self.errors = {}                # appid -> exceção levantada em qualquer chamada
        self.requests = []

    def add_new_reviews(self, appid, new_reviews):
        self.reviews_by_appid[appid] = list(new_reviews) + self.reviews_by_appid[appid]

    def expire_cursors(self):
        self.generation += 1

    def fetch_app_details(self, appid, language):
        if appid in self.errors:
            raise self.errors[appid]
        return {"name": f"Jogo {appid}", "steam_appid": appid}

    def fetch_reviews_page(self, appid, language, review_filter, cursor, reviews_per_page):
        self.requests.append((appid, cursor))
        if appid in self.errors:
            raise self.errors[appid]
        reviews = self.reviews_by_appid[appid]
        summary = {"num_reviews": 0}
        if cursor == "*":
            summary.update(total_reviews=self.total_reviews_by_appid.get(appid, len(reviews)),
                           review_score_desc="Mixed")
            start = 0
        else:
            generation, _, after_id = cursor.partition(":after:")
            if int(generation[1:]) < self.generation:
                return {"query_summary": summary, "reviews": [], "cursor": cursor}
            ids = [r["recommendationid"] for r in reviews]
            start = 10 if after_id == "fixo" else ids.index(after_id) + 1

        key = (appid, cursor)
        if self.empty_responses.get(key, 0) > 0:
            self.empty_responses[key] -= 1
            return {"query_summary": summary, "reviews": [], "cursor": cursor}

        page = reviews[start:start + reviews_per_page]
        if appid in self.always_empty_after and start > 0 and \
                reviews[start - 1]["recommendationid"] == self.always_empty_after[appid]:
            page = []
        summary["num_reviews"] = len(page)
        if appid in self.repeat_cursor:
            next_cursor = "g0:after:fixo"
        elif page:
            next_cursor = f"g{self.generation}:after:{page[-1]['recommendationid']}"
        else:
            next_cursor = cursor
        return {"query_summary": summary, "reviews": copy.deepcopy(page), "cursor": next_cursor}


class FakeStorage:
    def __init__(self):
        self.reviews = {}
        self.games = {}
        self.states = {}

    def upsert_game(self, appid, payload):
        self.games[appid] = payload

    def get_game_names(self):
        return {appid: payload["name"] for appid, payload in self.games.items()}

    def upsert_reviews(self, appid, language, reviews):
        new = 0
        for item in reviews:
            if item["recommendationid"] not in self.reviews:
                new += 1
            self.reviews[item["recommendationid"]] = {"appid": appid, "language": language, "payload": item}
        return new

    def count_reviews(self, appid, language):
        return sum(1 for r in self.reviews.values() if r["appid"] == appid and r["language"] == language)

    def count_reviews_by_game(self, language):
        counts = {}
        for item in self.reviews.values():
            if item["language"] == language:
                counts[item["appid"]] = counts.get(item["appid"], 0) + 1
        return counts

    def get_collection_state(self, appid, language, review_filter):
        return copy.deepcopy(self.states.get((appid, language, review_filter), {}))

    def save_collection_state(self, appid, language, review_filter, **fields):
        self.states.setdefault((appid, language, review_filter), {}).update(copy.deepcopy(fields))

    def ids_of(self, appid):
        return {rid for rid, item in self.reviews.items() if item["appid"] == appid}

    def state_of(self, appid):
        return self.states[(appid, "brazilian", "recent")]


@pytest.fixture
def config():
    return {
        "languages": ["brazilian"],
        "max_reviews_per_game": 30,
        "review_filter": "recent",
        "reviews_per_page": 10,
        "user_agent": "teste",
        "sleep_between_requests_seconds": 0,
        "request_timeout_seconds": 1,
        "max_retries": 1,
        "retry_initial_delay_seconds": 0,
        "retry_max_delay_seconds": 0,
        "empty_page_retries": 2,
        "empty_page_retry_delay_seconds": 7,
        "completeness_ratio": 0.99,
        "store_details_language": "brazilian",
        "games": [{"appid": 1, "name": "A"}, {"appid": 2, "name": "B"}],
    }


def reviews_named(prefix, count):
    return [review(f"{prefix}{index}") for index in range(count)]


def run(config, api, storage, sleeps=None, **kwargs):
    return collector.run(config, api, storage, sleep=(sleeps if sleeps is not None else []).append, **kwargs)


def test_first_run_stops_at_target_and_resume_goes_deeper_without_duplicates(config):
    api = FakeSteamApi({1: reviews_named("r", 100)})
    storage = FakeStorage()

    [result] = run(config, api, storage, appids=[1])

    assert result.status == collector.STATUS_TARGET_REACHED
    assert storage.ids_of(1) == {f"r{i}" for i in range(30)}
    assert storage.state_of(1)["deep_cursor"] == "g0:after:r29"

    [result] = run(config, api, storage, appids=[1], max_reviews_per_game=50)

    assert result.status == collector.STATUS_TARGET_REACHED
    assert result.new_reviews == 20
    assert storage.ids_of(1) == {f"r{i}" for i in range(50)}
    # retomada: uma página do topo (já conhecida) e depois o fundo a partir do cursor salvo
    assert api.requests[3:5] == [(1, "*"), (1, "g0:after:r29")]


def test_resume_collects_new_reviews_on_top_before_going_deeper(config):
    api = FakeSteamApi({1: reviews_named("r", 100)})
    storage = FakeStorage()
    run(config, api, storage, appids=[1])
    api.add_new_reviews(1, reviews_named("novo", 15))

    [result] = run(config, api, storage, appids=[1], max_reviews_per_game=60)

    # topo: as 15 novas (emenda com o banco); fundo: páginas inteiras até passar do teto.
    # O teto é verificado por página, então pode ser ultrapassado em até uma página.
    assert storage.ids_of(1) == {f"novo{i}" for i in range(15)} | {f"r{i}" for i in range(50)}
    assert result.reviews_in_db == 65


def test_small_game_is_complete_without_retrying_the_final_empty_page(config):
    api = FakeSteamApi({1: reviews_named("r", 25)})
    storage = FakeStorage()
    sleeps = []

    [result] = run(config, api, storage, sleeps, appids=[1])

    assert result.status == collector.STATUS_COMPLETE
    assert result.reviews_in_db == 25
    assert sleeps == []
    assert storage.state_of(1)["query_summary"]["total_reviews"] == 25


def test_transient_empty_page_is_retried_instead_of_ending_the_history(config):
    api = FakeSteamApi({1: reviews_named("r", 100)})
    api.empty_responses[(1, "*")] = 1
    storage = FakeStorage()
    sleeps = []

    [result] = run(config, api, storage, sleeps, appids=[1])

    assert result.status == collector.STATUS_TARGET_REACHED
    assert result.reviews_in_db == 30
    assert sleeps == [7]


def test_persistent_empty_page_far_from_total_leaves_game_interrupted(config):
    api = FakeSteamApi({1: reviews_named("r", 100)})
    api.always_empty_after[1] = "r19"
    storage = FakeStorage()
    sleeps = []

    [result] = run(config, api, storage, sleeps, appids=[1])

    assert result.status == collector.STATUS_INTERRUPTED
    assert result.reviews_in_db == 20
    assert sleeps == [7, 7]   # empty_page_retries = 2
    assert any("página vazia persistente com 20 de 100" in problem for problem in result.problems)
    assert storage.state_of(1)["status"] == collector.STATUS_INTERRUPTED


def test_saved_cursor_that_returns_nothing_is_discarded_and_next_run_restarts_from_top(config):
    api = FakeSteamApi({1: reviews_named("r", 100)})
    storage = FakeStorage()
    run(config, api, storage, appids=[1], max_reviews_per_game=20)
    api.expire_cursors()

    [result] = run(config, api, storage, appids=[1], max_reviews_per_game=40)

    assert result.status == collector.STATUS_INTERRUPTED
    assert storage.state_of(1)["deep_cursor"] is None
    assert any("cursor salvo não devolveu reviews" in problem for problem in result.problems)

    [result] = run(config, api, storage, appids=[1], max_reviews_per_game=40)

    assert result.status == collector.STATUS_TARGET_REACHED
    assert storage.ids_of(1) == {f"r{i}" for i in range(40)}


def test_repeated_cursor_stops_pagination(config):
    api = FakeSteamApi({1: reviews_named("r", 100)})
    api.repeat_cursor.add(1)
    storage = FakeStorage()

    [result] = run(config, api, storage, appids=[1])

    assert result.status == collector.STATUS_INTERRUPTED
    assert any("repetiu o cursor" in problem for problem in result.problems)


def test_blocked_endpoint_stops_the_whole_run(config):
    api = FakeSteamApi({1: reviews_named("a", 5), 2: reviews_named("b", 5)})
    api.errors[1] = SteamBlockedError("a Steam redirecionou")
    storage = FakeStorage()

    results = run(config, api, storage)

    assert [r.appid for r in results] == [1]
    assert results[0].blocked
    assert all(appid != 2 for appid, _ in api.requests)


def test_request_error_interrupts_only_that_game(config):
    api = FakeSteamApi({1: reviews_named("a", 5), 2: reviews_named("b", 5)})
    api.errors[1] = SteamRequestError("HTTP 404")
    storage = FakeStorage()

    first, second = run(config, api, storage)

    assert first.status == collector.STATUS_INTERRUPTED and not first.blocked
    assert second.status == collector.STATUS_COMPLETE
    assert storage.ids_of(2) == {f"b{i}" for i in range(5)}


def test_collection_status_reports_each_configured_game(config):
    api = FakeSteamApi({1: reviews_named("a", 5)})
    storage = FakeStorage()
    run(config, api, storage, appids=[1])

    rows = collector.collection_status(config, storage)

    assert rows[0] | {} == {"appid": 1, "name": "Jogo 1", "language": "brazilian", "reviews_in_db": 5,
                            "steam_total_reviews": 5, "review_score_desc": "Mixed", "status": "complete"}
    assert rows[1]["status"] == "não coletado" and rows[1]["reviews_in_db"] == 0


def test_select_games_rejects_appids_outside_the_config(config):
    with pytest.raises(ValueError, match=r"\[999\]"):
        collector.select_games(config, [1, 999])


@pytest.mark.parametrize("key, value, message", [
    ("review_filter", "all", "review_filter"),
    ("reviews_per_page", 101, "reviews_per_page"),
    ("max_reviews_per_game", 0, "max_reviews_per_game"),
    ("completeness_ratio", 1.5, "completeness_ratio"),
    ("games", [{"appid": 1, "name": "A"}, {"appid": 1, "name": "A de novo"}], "repetidos"),
])
def test_validate_scraping_config_rejects_invalid_values(config, key, value, message):
    config[key] = value

    with pytest.raises(ValueError, match=message):
        collector.validate_scraping_config(config)


def test_validate_scraping_config_reports_missing_keys(config):
    del config["empty_page_retries"]

    with pytest.raises(ValueError, match="empty_page_retries"):
        collector.validate_scraping_config(config)


def test_project_scraping_config_is_valid():
    from steam_nlp.config import load_config

    collector.validate_scraping_config(load_config("scraping"))
