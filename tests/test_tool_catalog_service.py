from services.tool_catalog_service import ToolCatalogService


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
        FakeDb(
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
    service = ToolCatalogService(FakeDb([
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
    ]))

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
