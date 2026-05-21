from repositories.learning_observations import LearningObservationRepository


class _UpdateResult:
    def __init__(self, upserted_id=None):
        self.upserted_id = upserted_id


class _Collection:
    def __init__(self):
        self.rows = []
        self.indexes = []

    def create_index(self, keys, **kwargs):
        self.indexes.append((tuple(keys), dict(kwargs)))
        return kwargs.get("name", "index")

    def update_one(self, filter_, update, upsert=False):
        assert upsert is True
        for row in self.rows:
            if (
                row["business_id"] == filter_["business_id"]
                and row["candidate_hash"] == filter_["candidate_hash"]
            ):
                row.update(update.get("$set", {}))
                for key, amount in update.get("$inc", {}).items():
                    row[key] = row.get(key, 0) + amount
                return _UpdateResult()

        document = dict(update["$setOnInsert"])
        document.update(update.get("$set", {}))
        for key, amount in update.get("$inc", {}).items():
            document[key] = document.get(key, 0) + amount
        self.rows.append(document)
        return _UpdateResult(upserted_id="new-id")


class _Mongo:
    auto_create_indexes = True

    def __init__(self, collection):
        self.db = {"learning_observations": collection}


def test_learning_observation_repository_upserts_and_counts_duplicate_sightings():
    collection = _Collection()
    repo = LearningObservationRepository(_Mongo(collection))
    document = {
        "business_id": "biz-1",
        "candidate_hash": "hash-1",
        "status": "observed",
        "text": "User prefers concise answers.",
        "seen_count": 0,
    }

    first = repo.upsert_many([document])
    second = repo.upsert_many([document])

    assert first == {"stored_count": 1, "duplicate_count": 0}
    assert second == {"stored_count": 0, "duplicate_count": 1}
    assert collection.rows[0]["seen_count"] == 2
    assert any(index[1].get("unique") is True for index in collection.indexes)
