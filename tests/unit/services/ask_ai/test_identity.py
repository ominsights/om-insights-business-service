from services.ask_ai.types import AskAiIdentity


def test_ask_ai_identity_uses_user_id_for_context_engine_when_sub_missing():
    identity = AskAiIdentity.from_user(
        {"user_id": "user-legacy", "role": "owner"},
        business_id="business-1",
    )

    assert identity.entitlement_user_id == "user-legacy"
    assert identity.ce_user_id == "user-legacy"

