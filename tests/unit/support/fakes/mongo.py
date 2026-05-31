"""Reusable MongoDB adapter fakes for repository unit tests."""


class FakeUpdateResult:
    def __init__(self, matched_count=0, deleted_count=0, modified_count=0, inserted_ids=None):
        self.matched_count = matched_count
        self.deleted_count = deleted_count
        self.modified_count = modified_count
        self.inserted_ids = inserted_ids or []


class FakeCursor:
    def __init__(self, rows=None):
        self._rows = list(rows or [])
        self.calls = []

    def sort(self, *args, **kwargs):
        self.calls.append(("sort", args, kwargs))
        return self

    def skip(self, *args, **kwargs):
        self.calls.append(("skip", args, kwargs))
        return self

    def limit(self, *args, **kwargs):
        self.calls.append(("limit", args, kwargs))
        return self

    def __iter__(self):
        return iter(self._rows)


class FakeMongoCollection:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.calls = []

    def _matches(self, doc, query):
        """
        Minimal query matcher for repository unit tests.

        Supports the operators needed by repository tests:
        - $in / $nin / $ne / $gte / $gt / $lt / $lte / $size
        - $regex with optional case-insensitive matching via $options: "i"
        - dotted path field access (e.g. "location.city")
        - logical $or clauses
        """
        for key, value in (query or {}).items():
            if key == "$or":
                if not any(self._matches(doc, clause) for clause in value):
                    return False
                continue
            if key == "$and":
                if not all(self._matches(doc, clause) for clause in value):
                    return False
                continue

            actual = doc
            exists = True
            for part in key.split("."):
                if isinstance(actual, dict) and part in actual:
                    actual = actual[part]
                else:
                    actual = None
                    exists = False
                    break

            if isinstance(value, dict):
                if "$exists" in value:
                    if exists is not bool(value["$exists"]):
                        return False
                elif "$in" in value:
                    if actual not in list(value["$in"]):
                        return False
                elif "$nin" in value:
                    if actual in list(value["$nin"]):
                        return False
                elif "$ne" in value:
                    if actual == value["$ne"]:
                        return False
                elif "$gte" in value:
                    if actual < value["$gte"]:
                        return False
                elif "$gt" in value:
                    if actual <= value["$gt"]:
                        return False
                elif "$lt" in value:
                    if actual >= value["$lt"]:
                        return False
                elif "$lte" in value:
                    if actual > value["$lte"]:
                        return False
                elif "$size" in value:
                    try:
                        if len(actual or []) != int(value["$size"]):
                            return False
                    except Exception:
                        return False
                elif "$not" in value and isinstance(value["$not"], dict) and "$regex" in value["$not"]:
                    pattern = str(value["$not"]["$regex"])
                    if str(actual or "").startswith(pattern.lstrip("^").replace("$", "")):
                        return False
                elif "$regex" in value:
                    pattern = str(value["$regex"])
                    candidate = str(actual or "")
                    options = str(value.get("$options", ""))
                    if "i" in options.lower():
                        candidate = candidate.lower()
                        pattern = pattern.lower()
                    if pattern not in candidate:
                        return False
                else:
                    # Fallback for any unsupported operator bundle
                    return False
            elif actual != value:
                return False
        return True

    def create_index(self, *args, **kwargs):
        self.calls.append(("create_index", args, kwargs))
        return "index_created"

    def count_documents(self, query):
        self.calls.append(("count_documents", query))
        return len([doc for doc in self.rows if self._matches(doc, query)])

    def find_one(self, query, *args, **kwargs):
        self.calls.append(("find_one", query, args, kwargs))
        for doc in self.rows:
            if self._matches(doc, query):
                return dict(doc)
        return None

    def find(self, query, projection=None):
        self.calls.append(("find", query, projection))
        matches = [doc for doc in self.rows if self._matches(doc, query)]
        return FakeCursor(matches)

    def find_many(self, query, *args, **kwargs):
        """Compatibility alias used by several repositories."""
        limit = kwargs.get("limit")
        matches = [doc for doc in self.rows if self._matches(doc, query)]
        if limit is not None:
            matches = matches[:limit]
        return [dict(doc) for doc in matches]

    def aggregate(self, pipeline):
        self.calls.append(("aggregate", tuple(pipeline)))
        return FakeCursor(self.rows)

    def insert_one(self, doc):
        self.calls.append(("insert_one", doc))
        self.rows.append(dict(doc))
        return FakeUpdateResult(inserted_ids=["inserted-id"])

    def find_one_and_update(self, query, update, return_document=False):
        self.calls.append(("find_one_and_update", query, update, return_document))
        for idx, doc in enumerate(self.rows):
            if self._matches(doc, query):
                # very small simulation of $set behavior used in repositories
                if "$set" in update and isinstance(update["$set"], dict):
                    doc.update(update["$set"])
                elif "$push" in update:
                    for field, value in update.get("$push", {}).items():
                        if not isinstance(doc.get(field), list):
                            doc[field] = []
                        doc[field].append(value)
                elif "$inc" in update:
                    for field, value in update["$inc"].items():
                        doc[field] = doc.get(field, 0) + value
                elif isinstance(update, dict):
                    doc.update(update)
                if "$unset" in update and isinstance(update["$unset"], dict):
                    for field in update["$unset"]:
                        doc.pop(field, None)
                self.rows[idx] = doc
                return dict(doc)
        return None

    def update_one(self, filter_, update, upsert=False):
        self.calls.append(("update_one", filter_, update, upsert))
        for idx, doc in enumerate(self.rows):
            if self._matches(doc, filter_):
                if "$set" in update and isinstance(update["$set"], dict):
                    doc.update(update["$set"])
                if "$unset" in update and isinstance(update["$unset"], dict):
                    for field in update["$unset"]:
                        doc.pop(field, None)
                self.rows[idx] = doc
                return FakeUpdateResult(matched_count=1, modified_count=1)
        return FakeUpdateResult(matched_count=0)

    def delete_one(self, filter_):
        self.calls.append(("delete_one", filter_))
        deleted = 0
        new_rows = []
        for doc in self.rows:
            if self._matches(doc, filter_):
                deleted += 1
            else:
                new_rows.append(doc)
        self.rows = new_rows
        return FakeUpdateResult(deleted_count=deleted)

    def insert_many(self, docs):
        self.calls.append(("insert_many", tuple(d.get("session_id") for d in docs)))
        start = len(self.rows)
        for doc in docs:
            self.rows.append(dict(doc))
        return FakeUpdateResult(inserted_ids=[f"id-{i}" for i in range(start, start + len(docs))])

    def delete_many(self, filter_):
        self.calls.append(("delete_many", filter_))
        deleted = 0
        new_rows = []
        for doc in self.rows:
            if self._matches(doc, filter_ or {}):
                deleted += 1
            else:
                new_rows.append(doc)
        self.rows = new_rows
        return FakeUpdateResult(deleted_count=deleted)

    def update_many(self, query, update):
        self.calls.append(("update_many", query, update))
        matched = 0
        for idx, doc in enumerate(self.rows):
            if not self._matches(doc, query):
                continue
            if "$set" in update and isinstance(update["$set"], dict):
                doc.update(update["$set"])
            if "$unset" in update and isinstance(update["$unset"], dict):
                for field in update["$unset"]:
                    doc.pop(field, None)
            self.rows[idx] = doc
            matched += 1
        return FakeUpdateResult(modified_count=matched)


class FakeMongo:
    def __init__(self, collection_name="chat_sessions", collection=None):
        self.collection = collection or FakeMongoCollection()
        self.db = {collection_name: self.collection}
        self.calls = []

    def __getitem__(self, key):
        return self.db[key]

    def get_collection(self, collection_name):
        self.calls.append(("get_collection", collection_name))
        return self.db[collection_name]

    def ensure_collection_exists(self, collection_name, indexes):
        self.calls.append(("ensure_collection_exists", collection_name, indexes))
        return None

    def insert_one(self, collection_name, doc):
        self.calls.append(("adapter_insert_one", collection_name, doc))
        return self.db[collection_name].insert_one(doc)

    def find_one(self, collection_name, query):
        self.calls.append(("adapter_find_one", collection_name, query))
        return self.db[collection_name].find_one(query)

    def find_many(self, collection_name, query, *args, **kwargs):
        self.calls.append(("adapter_find_many", collection_name, query, args, kwargs))
        return self.collection.find_many(query)

    def update_one(self, collection_name, filter_, updates, upsert=False):
        self.calls.append(("adapter_update_one", collection_name, filter_, updates, upsert))
        return self.db[collection_name].update_one(filter_, updates, upsert=upsert)

    def delete_one(self, collection_name, query):
        self.calls.append(("adapter_delete_one", collection_name, query))
        return self.db[collection_name].delete_one(query)
