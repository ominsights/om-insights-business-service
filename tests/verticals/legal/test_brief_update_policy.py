from services.verticals.legal.matters.source_context.brief_update_policy import decide_brief_update


def _item(change_class: str = "source_added", *, role: str | None = None) -> dict:
    value = {"change_class": change_class}
    if role:
        value["role"] = role
    return value


def test_high_impact_lawyer_document_is_substantial_by_itself():
    decision = decide_brief_update({"documents": [_item(role="order")]})

    assert decision.can_refresh is True
    assert decision.status == "brief_update_available"
    assert decision.source_count == 1
    assert decision.score == 7
    assert decision.reason_codes == ["order_document_changed"]


def test_generic_documents_need_threshold_score_before_brief_update():
    below_threshold = decide_brief_update({"documents": [_item(), _item(), _item()]})
    at_threshold = decide_brief_update({"documents": [_item(), _item(), _item(), _item()]})

    assert below_threshold.can_refresh is False
    assert below_threshold.source_count == 0
    assert below_threshold.score == 6
    assert at_threshold.can_refresh is True
    assert at_threshold.source_count == 4
    assert at_threshold.score == 8


def test_lawyer_notes_need_threshold_score_before_brief_update():
    below_threshold = decide_brief_update({"lawyer_notes": [_item() for _ in range(6)]})
    at_threshold = decide_brief_update({"lawyer_notes": [_item() for _ in range(7)]})

    assert below_threshold.can_refresh is False
    assert below_threshold.source_count == 0
    assert below_threshold.score == 6
    assert at_threshold.can_refresh is True
    assert at_threshold.source_count == 7
    assert at_threshold.score == 7


def test_court_changes_and_initial_import_ready_do_not_offer_brief_update():
    decision = decide_brief_update(
        {
            "court_snapshot_changes": [_item("court_record_changed")],
            "documents": [_item("initial_import_settling", role="order")],
        }
    )

    assert decision.can_refresh is False
    assert decision.status == "initial_import_settling"
    assert decision.source_count == 0
    assert decision.score == 0


def test_representation_change_and_removed_material_are_always_substantial():
    representation = decide_brief_update({"representation_context": [_item("context_changed")]})
    removed = decide_brief_update({"removed_sources": [_item("source_removed")]})

    assert representation.can_refresh is True
    assert representation.reason_codes == ["representation_context_changed"]
    assert removed.can_refresh is True
    assert removed.reason_codes == ["checked_material_removed"]
