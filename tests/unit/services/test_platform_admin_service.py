from services.platform_admin.platform_admin_service import PlatformAdminBusinessService


class FakeProfileService:
    def __init__(self):
        self.deleted = []

    def delete_profile(self, business_id):
        self.deleted.append(business_id)
        return business_id == "biz_1"


class FakeStatusService:
    pass


class FakeToolConfigService:
    pass


class FakeUserRepo:
    def __init__(self):
        self.unlinked = []

    def unlink_business(self, business_id):
        self.unlinked.append(business_id)
        return 2


def test_platform_admin_delete_business_soft_deletes_and_unlinks_users():
    profile_service = FakeProfileService()
    user_repo = FakeUserRepo()
    service = PlatformAdminBusinessService(
        profile_service=profile_service,
        status_service=FakeStatusService(),
        tool_config_service=FakeToolConfigService(),
        user_repo=user_repo,
    )

    assert service.delete_business("biz_1") is True
    assert profile_service.deleted == ["biz_1"]
    assert user_repo.unlinked == ["biz_1"]
