"""Leitura e escrita no MongoDB do projeto.

O que faz:
    Conecta ao MongoDB e grava ou lê três collections:
        reviews           uma review por documento:
                          {_id: recommendationid, appid, language,
                           first_collected_at, last_collected_at, payload}
        games             um jogo por documento: {_id: appid, collected_at, payload}
        collection_state  controle da coleta por jogo, idioma e filtro
                          (cursor de retomada, status, último query_summary)
    `payload` é o objeto exatamente como veio da API, nunca editado. Quando uma
    review é coletada de novo, o payload inteiro é substituído pela versão nova
    (PROJETO.md D004) e `first_collected_at` é preservado.

O que espera:
    Conexão via variáveis MONGO_USER, MONGO_PASSWORD, MONGO_HOST, MONGO_PORT e
    MONGO_DATABASE, lidas do ambiente ou do .env na raiz do projeto.

O que produz:
    Documentos gravados no banco e consultas usadas pela coleta e pelo export.
    As leituras para export (iter_*) têm ordem fixa, para que dois exports do
    mesmo banco gerem arquivos idênticos.
"""

import logging
import os
from datetime import datetime, timezone
from urllib.parse import quote_plus

from dotenv import load_dotenv
from pymongo import ASCENDING, MongoClient, UpdateOne

from steam_nlp.config import PROJECT_ROOT

logger = logging.getLogger(__name__)


def build_mongo_uri() -> str:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    user = os.environ.get("MONGO_USER")
    password = os.environ.get("MONGO_PASSWORD")
    if not user or not password:
        raise RuntimeError("defina MONGO_USER e MONGO_PASSWORD no .env (veja .env.example)")
    host = os.environ.get("MONGO_HOST", "localhost")
    port = os.environ.get("MONGO_PORT", "27017")
    return f"mongodb://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/?authSource=admin"


def default_database_name() -> str:
    load_dotenv(PROJECT_ROOT / ".env", override=False)
    return os.environ.get("MONGO_DATABASE", "steam_nlp")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _state_id(appid: int, language: str, review_filter: str) -> str:
    return f"{appid}:{language}:{review_filter}"


class MongoStorage:
    def __init__(self, uri: str | None = None, database_name: str | None = None):
        self.client = MongoClient(uri or build_mongo_uri(), serverSelectionTimeoutMS=5000, tz_aware=True)
        self.client.admin.command("ping")   # falha cedo se o banco estiver fora do ar
        self.database = self.client[database_name or default_database_name()]
        self.reviews = self.database["reviews"]
        self.games = self.database["games"]
        self.collection_state = self.database["collection_state"]
        self.reviews.create_index([("appid", ASCENDING), ("language", ASCENDING)])

    def close(self):
        self.client.close()

    # ------------------------------------------------------------------ jogos

    def upsert_game(self, appid: int, payload: dict):
        """Grava o `data` do appdetails como veio, substituindo a versão anterior."""
        self.games.update_one(
            {"_id": appid},
            {"$set": {"payload": payload, "collected_at": _now()}},
            upsert=True,
        )

    def iter_games(self):
        return self.games.find().sort("_id", ASCENDING)

    def get_game_names(self) -> dict[int, str]:
        return {
            game["_id"]: game["payload"].get("name")
            for game in self.games.find({}, {"payload.name": 1})
        }

    # ---------------------------------------------------------------- reviews

    def upsert_reviews(self, appid: int, language: str, reviews: list[dict]) -> int:
        """Grava as reviews de uma página. Devolve quantas ainda não estavam no banco."""
        collected_at = _now()
        reviews_by_id = {}
        for review in reviews:
            recommendation_id = review.get("recommendationid")
            if not recommendation_id:
                logger.warning("    review sem recommendationid ignorada no app %s", appid)
                continue
            # A API manda o id como texto; str() garante a mesma chave se vier como número.
            # O payload guarda o valor como veio.
            reviews_by_id[str(recommendation_id)] = review   # repetida na mesma página: fica a última

        if not reviews_by_id:
            return 0
        operations = [
            UpdateOne(
                {"_id": recommendation_id},
                {
                    "$set": {
                        "appid": appid,
                        "language": language,
                        "payload": review,
                        "last_collected_at": collected_at,
                    },
                    "$setOnInsert": {"first_collected_at": collected_at},
                },
                upsert=True,
            )
            for recommendation_id, review in reviews_by_id.items()
        ]
        result = self.reviews.bulk_write(operations, ordered=False)
        return result.upserted_count

    def iter_reviews(self):
        """Todas as reviews, ordenadas por jogo e recommendationid."""
        return (self.reviews.find()
                .sort([("appid", ASCENDING), ("_id", ASCENDING)])
                .allow_disk_use(True)
                .batch_size(10_000))

    def count_reviews(self, appid: int, language: str) -> int:
        return self.reviews.count_documents({"appid": appid, "language": language})

    def count_reviews_by_game(self, language: str) -> dict[int, int]:
        pipeline = [
            {"$match": {"language": language}},
            {"$group": {"_id": "$appid", "count": {"$sum": 1}}},
        ]
        return {row["_id"]: row["count"] for row in self.reviews.aggregate(pipeline)}

    # ------------------------------------------------------- estado da coleta

    def get_collection_state(self, appid: int, language: str, review_filter: str) -> dict:
        state = self.collection_state.find_one({"_id": _state_id(appid, language, review_filter)})
        return state or {}

    def iter_collection_states(self):
        return self.collection_state.find().sort("_id", ASCENDING)

    def save_collection_state(self, appid: int, language: str, review_filter: str, **fields):
        self.collection_state.update_one(
            {"_id": _state_id(appid, language, review_filter)},
            {
                "$set": {**fields, "updated_at": _now()},
                "$setOnInsert": {"appid": appid, "language": language, "review_filter": review_filter},
            },
            upsert=True,
        )
