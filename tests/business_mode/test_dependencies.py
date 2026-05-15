from api.v1.billing.dependencies import BusinessModeScope


def test_business_mode_scope_from_user_prefers_sub_claim():
    scope = BusinessModeScope.from_user(
        {
            "business_id": "biz_1",
            "sub": "sub_1",
            "user_id": "user_1",
            "id": "id_1",
            "role": "member",
        }
    )

    assert scope.business_id == "biz_1"
    assert scope.user_id == "sub_1"
    assert scope.user_role == "member"


def test_business_mode_scope_from_user_allows_verified_scope_overrides():
    user = {"business_id": "wrong_biz", "sub": "wrong_user", "role": "owner"}

    scope = BusinessModeScope.from_user(
        user, business_id="biz_2", user_id="user_2", user_role="admin"
    )

    assert scope.business_id == "biz_2"
    assert scope.user_id == "user_2"
    assert scope.user_role == "admin"
    assert scope.user is user
