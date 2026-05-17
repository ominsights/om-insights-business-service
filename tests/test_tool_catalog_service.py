from services.tools.tool_catalog_service import ToolCatalogService


class FakeCursor:
    def __init__(self, docs):
        self.docs = docs

    def sort(self, field, direction):
        return iter(sorted(self.docs, key=lambda doc: doc.get(field, 0)))


class FakeToolsCollection:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query):
        return FakeCursor([doc for doc in self.docs if _matches(doc, query)])

    def find_one(self, query):
        return next((doc for doc in self.docs if _matches(doc, query)), None)

    def distinct(self, field, query):
        return sorted({doc.get(field) for doc in self.docs if _matches(doc, query)})


class FakeDb:
    def __init__(self, docs):
        self.tools = FakeToolsCollection(docs)

    def __getitem__(self, name):
        assert name == "tools"
        return self.tools


class FakeToolCatalogRepository:
    def __init__(self, docs):
        self._tools = FakeToolsCollection(docs)

    def list_system_tools(self, *, user_vertical, category=None, include_disabled=False):
        query = {"created_by": "system", "$or": [{"vertical": user_vertical}, {"vertical": "all"}]}
        if not include_disabled:
            query["enabled"] = True
        if category:
            query["category"] = category
        return list(self._tools.find(query).sort("display_order", 1))

    def list_business_visible_tools(self, *, business_id, business_domain, category=None):
        query = {
            "enabled": True,
            "$or": [
                {"created_by": "system", "vertical": {"$in": [business_domain, "all"]}},
                {"business_id": business_id, "created_by": {"$ne": "system"}},
            ],
        }
        if category:
            query["category"] = category
        return list(self._tools.find(query).sort("display_order", 1))

    def find_system_tool(self, tool_slug):
        return self._tools.find_one({"slug": tool_slug, "enabled": True, "created_by": "system"})

    def find_business_visible_tool(self, *, tool_slug, business_id, business_domain):
        return self._tools.find_one(
            {
                "slug": tool_slug,
                "enabled": True,
                "$or": [
                    {"created_by": "system", "vertical": {"$in": [business_domain, "all"]}},
                    {"business_id": business_id, "created_by": {"$ne": "system"}},
                ],
            }
        )

    def list_enabled_categories(self):
        return self._tools.distinct("category", {"enabled": True})


def _matches(doc, query):
    for key, expected in query.items():
        if key == "$or":
            if not any(_matches(doc, branch) for branch in expected):
                return False
            continue
        actual = doc.get(key)
        if isinstance(expected, dict):
            if "$in" in expected and actual not in expected["$in"]:
                return False
            if "$ne" in expected and actual == expected["$ne"]:
                return False
            continue
        if actual != expected:
            return False
    return True


def test_business_catalog_reads_system_and_owned_custom_tools():
    service = ToolCatalogService(
        FakeToolCatalogRepository(
            [
                {
                    "_id": "sys_free",
                    "slug": "free",
                    "name": "Free",
                    "created_by": "system",
                    "vertical": "legal",
                    "tier": "free",
                    "enabled": True,
                    "display_order": 1,
                },
                {
                    "_id": "sys_pro",
                    "slug": "pro",
                    "name": "Pro",
                    "created_by": "system",
                    "vertical": "legal",
                    "tier": "pro",
                    "enabled": True,
                    "display_order": 2,
                },
                {
                    "_id": "custom",
                    "slug": "custom",
                    "name": "Custom",
                    "created_by": "owner",
                    "business_id": "biz_1",
                    "tier": "enterprise",
                    "enabled": True,
                    "display_order": 3,
                },
                {
                    "_id": "other",
                    "slug": "other",
                    "name": "Other",
                    "created_by": "owner",
                    "business_id": "biz_2",
                    "enabled": True,
                    "display_order": 4,
                },
            ]
        )
    )

    result = service.get_business_catalog(business_id="biz_1", user_tier="free", business_domain="legal")

    assert [tool["slug"] for tool in result["tools"]] == ["free", "pro", "custom"]
    assert result["tools"][0]["available"] is True
    assert result["tools"][1]["available"] is False
    assert result["tools"][2]["available"] is True
    assert result["total_available"] == 2
    assert result["total_locked"] == 1


def test_business_tool_details_are_formatted_inside_service():
    service = ToolCatalogService(
        FakeToolCatalogRepository(
            [
                {
                    "_id": "sys_pro",
                    "slug": "pro",
                    "name": "Pro",
                    "created_by": "system",
                    "vertical": "legal",
                    "tier": "pro",
                    "enabled": True,
                    "requires": ["evidence_chunks"],
                    "input_schema": {"type": "object"},
                },
            ]
        )
    )

    tool = service.get_business_tool(
        tool_slug="pro",
        business_id="biz_1",
        user_tier="pro",
        business_domain="legal",
    )

    assert tool is not None
    assert tool["available"] is True
    assert tool["requires_document"] is True
    assert tool["input_schema"] == {"type": "object"}


def test_optional_scoped_evidence_tool_does_not_require_document_in_catalog():
    service = ToolCatalogService(
        FakeToolCatalogRepository(
            [
                {
                    "_id": "research",
                    "slug": "research",
                    "name": "Research",
                    "created_by": "system",
                    "vertical": "legal",
                    "tier": "free",
                    "enabled": True,
                    "requires": ["request_context"],
                    "input_contract": {"accepted_context": {"evidence_chunks": {"mode": "optional_when_scoped"}}},
                },
            ]
        )
    )

    tool = service.get_business_tool(
        tool_slug="research",
        business_id="biz_1",
        user_tier="free",
        business_domain="legal",
    )

    assert tool is not None
    assert tool["requires_document"] is False
    assert tool["use_document_context"] is False


def test_evidence_provider_requires_document_scope_in_catalog():
    service = ToolCatalogService(
        FakeToolCatalogRepository(
            [
                {
                    "_id": "document_search",
                    "slug": "document_search",
                    "name": "Document Search",
                    "created_by": "system",
                    "vertical": "all",
                    "tier": "free",
                    "enabled": True,
                    "requires": [],
                    "provides": ["evidence_chunks"],
                },
            ]
        )
    )

    tool = service.get_business_tool(
        tool_slug="document_search",
        business_id="biz_1",
        user_tier="free",
        business_domain="legal",
    )

    assert tool is not None
    assert tool["requires_document"] is True
