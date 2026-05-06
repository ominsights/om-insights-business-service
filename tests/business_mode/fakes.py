from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


class FakePlanRepo:
    def __init__(self, docs: list[dict[str, Any]] | None = None):
        self.docs = docs or []

    def list_active(self):
        return list(self.docs)

    def find_by_code(self, plan_code: str):
        return next((doc for doc in self.docs if doc.get("plan_code") == plan_code), None)


class FakeSubscriptionRepo:
    def __init__(self, doc: dict[str, Any] | None = None):
        self.doc = doc

    def find_by_business(self, business_id: str):
        return dict(self.doc) if self.doc and self.doc.get("business_id") == business_id else None

    def upsert(self, business_id: str, fields: dict[str, Any]):
        now = datetime.now(timezone.utc)
        self.doc = {**(self.doc or {"business_id": business_id, "created_at": now}), **fields, "updated_at": now}
        return dict(self.doc)


class FakeGrantRepo:
    def __init__(self, grants: list[dict[str, Any]] | None = None):
        self.grants = grants or []

    def find_active(self, business_id: str, *, user_id=None, now=None):
        current = now or datetime.now(timezone.utc)
        return [
            grant for grant in self.grants
            if grant["business_id"] == business_id
            and grant["starts_at"] <= current < grant["expires_at"]
            and grant.get("revoked_at") is None
            and (grant.get("granted_to_user_id") in {None, user_id})
        ]

    def create(self, grant: dict[str, Any]):
        self.grants.append(grant)
        return grant


class FakeUsageRepo:
    def __init__(self):
        self.events = []
        self.summaries = {}
        self.active_matters = 0
        self.custom_tools = 0
        self.kb_entries = 0
        self.linked_docs = 0
        self.document_count = 0
        self.storage_bytes = 0
        self.marked = 0
        self.kb_deactivated = 0
        self.resource_counts = {}
        self.resource_event_keys = set()

    def insert_event_and_increment(self, event):
        self.events.append(event)
        key = (event["business_id"], event["cycle_key"])
        summary = self.summaries.setdefault(
            key,
            {
                "business_id": event["business_id"],
                "cycle_key": event["cycle_key"],
                "counters": {},
                "cost_units": {},
            },
        )
        action = event["action_key"].value if hasattr(event["action_key"], "value") else event["action_key"]
        summary["counters"][action] = summary["counters"].get(action, 0) + 1
        summary["cost_units"][action] = summary["cost_units"].get(action, 0) + event["cost_units"]
        return summary

    def get_summary(self, business_id: str, cycle_key: str):
        return self.summaries.get((business_id, cycle_key))

    def count_active_matters(self, business_id: str):
        return self.resource_counts.get((business_id, "active_matters"), self.active_matters)

    def count_linked_matter_documents(self, business_id: str):
        return self.linked_docs

    def matter_usage(self, business_id: str):
        return {"active_matters": self.active_matters, "linked_documents": self.linked_docs}

    def document_usage(self, business_id: str):
        return {"count": self.document_count, "bytes": self.storage_bytes}

    def count_kb_entries(self, business_id: str):
        return self.kb_entries

    def count_custom_tools(self, business_id: str):
        return self.resource_counts.get((business_id, "custom_tools"), self.custom_tools)

    def get_resource_count(self, business_id: str, resource: str):
        return self.resource_counts.get((business_id, resource))

    def set_resource_count(self, *, business_id: str, resource: str, count: int, source: str):
        self.resource_counts[(business_id, resource)] = max(int(count), 0)
        return {"business_id": business_id, "resource": resource, "count": self.resource_counts[(business_id, resource)], "source": source}

    def record_resource_delta(self, *, business_id, resource, delta, source, idempotency_key, metadata=None):
        if idempotency_key in self.resource_event_keys:
            return {
                "business_id": business_id,
                "resource": resource,
                "count": self.resource_counts.get((business_id, resource), 0),
                "source": source,
            }
        self.resource_event_keys.add(idempotency_key)
        current = self.resource_counts.get((business_id, resource), 0)
        self.resource_counts[(business_id, resource)] = max(current + int(delta), 0)
        return {
            "business_id": business_id,
            "resource": resource,
            "count": self.resource_counts[(business_id, resource)],
            "source": source,
        }

    def mark_over_limit_matters(self, business_id: str, keep_limit: int):
        self.marked = max(self.active_matters - keep_limit, 0)
        return self.marked

    def deactivate_over_limit_kb_entries(self, business_id: str, keep_limit: int):
        self.kb_deactivated = max(self.kb_entries - keep_limit, 0)
        return self.kb_deactivated

    def restore_over_limit_matters(self, business_id: str, target_limit: int):
        if target_limit == -1:
            restored = self.marked
        else:
            restored = min(self.marked, max(target_limit - self.active_matters, 0))
        self.marked = max(self.marked - restored, 0)
        return restored

    def restore_over_limit_kb_entries(self, business_id: str, target_limit: int):
        if target_limit == -1:
            restored = self.kb_deactivated
        else:
            restored = min(self.kb_deactivated, max(target_limit - self.kb_entries, 0))
        self.kb_deactivated = max(self.kb_deactivated - restored, 0)
        return restored


class FakeRateLimitRepo:
    def __init__(self):
        self.windows = {}

    def increment_window(self, *, window_key, business_id, user_id, scope, window_start, expires_at):
        self.windows[window_key] = self.windows.get(window_key, 0) + 1
        return self.windows[window_key]
