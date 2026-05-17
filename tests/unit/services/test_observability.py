from services.common.observability import (
    log_fingerprint,
    safe_filename_fields,
    safe_storage_key_fields,
)


def test_log_fingerprint_is_stable_and_short():
    assert log_fingerprint("secret-value") == log_fingerprint("secret-value")
    assert log_fingerprint("secret-value") != "secret-value"
    assert len(log_fingerprint("secret-value") or "") == 12


def test_safe_filename_fields_do_not_include_raw_filename():
    fields = safe_filename_fields("client contract final.pdf")

    assert fields["filename_present"] is True
    assert fields["filename_ext"] == "pdf"
    assert fields["filename_length"] == len("client contract final.pdf")
    assert fields["filename_hash"]
    assert "client contract final.pdf" not in fields.values()


def test_safe_storage_key_fields_do_not_include_raw_storage_key():
    storage_key = "documents/biz_1/doc_123.pdf"
    fields = safe_storage_key_fields(storage_key)

    assert fields["storage_key_present"] is True
    assert fields["storage_key_top_level"] == "documents"
    assert fields["storage_key_depth"] == 3
    assert fields["storage_key_ext"] == "pdf"
    assert fields["storage_key_hash"]
    assert storage_key not in fields.values()
