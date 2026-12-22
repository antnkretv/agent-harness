"""Masking of secrets."""

from core.api import journal


def test_mask_replaces_secret_values(in_project, monkeypatch):
    monkeypatch.setenv("AH_FAKE_TOKEN", "s3cret-value")
    masked = journal.mask("Authorization: s3cret-value")
    assert "s3cret-value" not in masked
    assert masked.startswith("Authorization: ")
