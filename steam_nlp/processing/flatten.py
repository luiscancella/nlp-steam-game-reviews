"""Conversão do raw (payload JSON) em tabelas tipadas de reviews e jogos.

O que faz:
    Lê o payload de cada review e de cada jogo e monta colunas com tipos
    definidos: timestamps epoch viram datetime UTC, `weighted_vote_score` vira
    número (texto no endpoint antigo, número no GetAppReviews; os dois são
    aceitos) e `author` é achatado em colunas `author_*`. Junta o nome do jogo às
    reviews e os totais da Steam (query_summary) aos jogos. Não altera o texto da
    review.

    Só as colunas listadas em REVIEW_COLUMNS e GAME_COLUMNS são produzidas.
    Ficam de fora (continuam no raw):
      - dados pessoais do autor (nome, avatar, link do perfil, status);
      - campos quase sempre vazios no projeto antigo (> 97% nulos):
        developer_response, timestamp_dev_responded, hardware e
        author.deck_playtime_at_review;
      - campos que o GetAppReviews não envia (ausentes nas 300 primeiras reviews
        coletadas, PROJETO.md D010): author.num_games_owned, app_release_date e
        reactions. Como colunas, ficariam sempre vazias; `reactions_total`
        daria 0 para todas, o que pareceria "nenhuma reação";
      - `language` do payload, igual ao idioma da consulta (coluna `language`).
    O `steamid` do autor é mantido como veio.

O que espera:
    As tabelas reviews, games e collection_state de um snapshot raw, e os
    idiomas (código da Steam) que devem entrar.

O que produz:
    (reviews, games): uma linha por review, com o texto original em
    `review_raw`; uma linha por jogo e idioma.
"""

import json

import pandas as pd

REVIEW_COLUMNS = [
    "recommendationid", "appid", "game_name", "language", "review_raw",
    "voted_up", "votes_up", "votes_funny", "comment_count", "weighted_vote_score",
    "steam_purchase", "received_for_free", "written_during_early_access", "refunded", "primarily_steam_deck",
    "timestamp_created", "timestamp_updated",
    "author_steamid", "author_num_reviews", "author_playtime_forever",
    "author_playtime_at_review", "author_playtime_last_two_weeks", "author_last_played",
    "last_collected_at",
]
GAME_COLUMNS = [
    "appid", "language", "name", "type", "is_free", "genres", "categories", "developers", "publishers",
    "release_date", "has_ptbr", "metacritic_score",
    "steam_total_reviews", "steam_total_positive", "steam_total_negative",
    "steam_review_score", "steam_review_score_desc", "collection_status",
]

_TIMESTAMP = "datetime64[us, UTC]"
_EPOCH_COLUMNS = ["timestamp_created", "timestamp_updated", "author_last_played"]
_INTEGER_COLUMNS = [
    "appid", "votes_up", "votes_funny", "comment_count",
    "author_num_reviews", "author_playtime_forever",
    "author_playtime_at_review", "author_playtime_last_two_weeks",
]
_BOOLEAN_COLUMNS = [
    "voted_up", "steam_purchase", "received_for_free", "written_during_early_access",
    "refunded", "primarily_steam_deck",
]
# Como a loja escreve PT-BR em supported_languages (appdetails pedido com l=brazilian ou em inglês).
_PTBR_LABELS = ("Português (Brasil)", "Portuguese - Brazil")


def run(raw_reviews: pd.DataFrame, raw_games: pd.DataFrame, raw_collection_state: pd.DataFrame,
        languages: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    games = flatten_games(raw_games, raw_collection_state, languages)
    game_names = dict(zip(games["appid"], games["name"]))
    selected = raw_reviews[raw_reviews["language"].isin(languages)]
    return flatten_reviews(selected, game_names), games


def flatten_reviews(raw_reviews: pd.DataFrame, game_names: dict[int, str]) -> pd.DataFrame:
    rows = [
        _review_row(row, game_names)
        for row in raw_reviews[["recommendationid", "appid", "language", "last_collected_at", "payload_json"]]
        .itertuples(index=False)
    ]
    reviews = pd.DataFrame(rows, columns=REVIEW_COLUMNS)
    for column in _EPOCH_COLUMNS:
        reviews[column] = pd.to_datetime(reviews[column], unit="s", utc=True).astype(_TIMESTAMP)
    reviews["last_collected_at"] = pd.to_datetime(reviews["last_collected_at"], utc=True).astype(_TIMESTAMP)
    reviews[_INTEGER_COLUMNS] = reviews[_INTEGER_COLUMNS].astype("Int64")
    reviews[_BOOLEAN_COLUMNS] = reviews[_BOOLEAN_COLUMNS].astype("boolean")
    reviews["weighted_vote_score"] = reviews["weighted_vote_score"].astype("Float64")
    return reviews


def _review_row(row, game_names: dict[int, str]) -> dict:
    payload = json.loads(row.payload_json)
    author = payload.get("author") or {}
    return {
        "recommendationid": row.recommendationid,
        "appid": row.appid,
        "game_name": game_names.get(row.appid),
        "language": row.language,
        "review_raw": payload.get("review") or "",
        "voted_up": payload.get("voted_up"),
        "votes_up": payload.get("votes_up"),
        "votes_funny": payload.get("votes_funny"),
        "comment_count": payload.get("comment_count"),
        "weighted_vote_score": _to_float(payload.get("weighted_vote_score")),
        "steam_purchase": payload.get("steam_purchase"),
        "received_for_free": payload.get("received_for_free"),
        "written_during_early_access": payload.get("written_during_early_access"),
        "refunded": payload.get("refunded"),
        "primarily_steam_deck": payload.get("primarily_steam_deck"),
        "timestamp_created": _to_epoch(payload.get("timestamp_created")),
        "timestamp_updated": _to_epoch(payload.get("timestamp_updated")),
        "author_steamid": author.get("steamid"),
        "author_num_reviews": _to_int(author.get("num_reviews")),
        "author_playtime_forever": _to_int(author.get("playtime_forever")),
        "author_playtime_at_review": _to_int(author.get("playtime_at_review")),
        "author_playtime_last_two_weeks": _to_int(author.get("playtime_last_two_weeks")),
        "author_last_played": _to_epoch(author.get("last_played")),
        "last_collected_at": row.last_collected_at,
    }


def flatten_games(raw_games: pd.DataFrame, raw_collection_state: pd.DataFrame, languages: list[str]) -> pd.DataFrame:
    """Uma linha por jogo e idioma, com metadados da loja e totais da Steam."""
    store_by_appid = {appid: json.loads(payload) for appid, payload in zip(raw_games["appid"], raw_games["payload_json"])}
    states = raw_collection_state[raw_collection_state["language"].isin(languages)].sort_values("updated_at")
    latest_state = {(row.appid, row.language): row for row in states.itertuples(index=False)}  # mais recente vence

    rows = []
    for appid, language in sorted(latest_state):
        store = store_by_appid.get(appid, {})
        state = latest_state[(appid, language)]
        summary = json.loads(state.query_summary_json) if isinstance(state.query_summary_json, str) else {}
        supported_languages = store.get("supported_languages") or ""
        rows.append({
            "appid": appid,
            "language": language,
            "name": store.get("name"),
            "type": store.get("type"),
            "is_free": store.get("is_free"),
            "genres": _descriptions(store.get("genres")),
            "categories": _descriptions(store.get("categories")),
            "developers": store.get("developers") or [],
            "publishers": store.get("publishers") or [],
            "release_date": (store.get("release_date") or {}).get("date"),
            "has_ptbr": any(label in supported_languages for label in _PTBR_LABELS) if store else None,
            "metacritic_score": (store.get("metacritic") or {}).get("score"),
            "steam_total_reviews": summary.get("total_reviews"),
            "steam_total_positive": summary.get("total_positive"),
            "steam_total_negative": summary.get("total_negative"),
            "steam_review_score": summary.get("review_score"),
            "steam_review_score_desc": summary.get("review_score_desc"),
            "collection_status": state.status,
        })
    games = pd.DataFrame(rows, columns=GAME_COLUMNS)
    integer_columns = ["appid", "metacritic_score", "steam_total_reviews", "steam_total_positive",
                       "steam_total_negative", "steam_review_score"]
    games[integer_columns] = games[integer_columns].astype("Int64")
    games[["is_free", "has_ptbr"]] = games[["is_free", "has_ptbr"]].astype("boolean")
    return games


def _descriptions(items) -> list[str]:
    return [item["description"] for item in items or [] if isinstance(item, dict) and item.get("description")]


def _to_int(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _to_float(value):
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _to_epoch(value):
    """Epoch em segundos; 0, vazio ou inválido viram ausente."""
    seconds = _to_int(value)
    return seconds if seconds else None
