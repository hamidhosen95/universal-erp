from __future__ import annotations

import stat
import uuid

import pytest

from tools.company_scope_preflight import (
    TenantFacts,
    _row_report,
    _validate_schema_revisions,
    _write_report_file,
    build_report,
)


def facts(**overrides: object) -> TenantFacts:
    values: dict[str, object] = {
        "tenant_id": uuid.UUID(int=10),
        "slug": "legacy-tenant",
        "tenant_name": "Display name only",
        "currency_setting": "BDT",
        "fiscal_year_variant_setting": "jul-jun",
        "existing_company_count": 0,
        "confirmed_company_count": 0,
        "company_configuration_row_count": 0,
        "company_confirmation_row_count": 0,
        "companies_not_posting_ready": 0,
        "account_count": 12,
        "accounts_with_ledger_history": 8,
        "already_owned_account_count": 0,
        "journal_entry_count": 20,
        "posted_entry_count": 18,
        "already_scoped_entry_count": 0,
        "journal_line_count": 50,
        "fiscal_period_count": 6,
        "company_fiscal_period_count": 0,
        "legacy_tenant_fiscal_period_count": 6,
        "ar_document_count": 2,
        "ap_document_count": 3,
        "scoped_ar_document_count": 1,
        "scoped_ap_document_count": 2,
        "scoped_ar_documents_missing_company_control": 1,
        "scoped_ap_documents_missing_company_control": 2,
        "scoped_ar_line_account_scope_mismatch_count": 1,
        "scoped_ap_line_account_scope_mismatch_count": 2,
        "scoped_documents_missing_effective_currency": 1,
        "purchase_order_count": 4,
        "company_purchase_order_count": 1,
        "legacy_purchase_order_count": 3,
        "purchase_order_line_account_scope_mismatch_count": 1,
        "invoice_match_count": 2,
        "company_invoice_match_count": 1,
        "legacy_invoice_match_count": 1,
        "invoice_match_scope_mismatch_count": 1,
        "goods_receipt_count": 5,
        "company_goods_receipt_count": 1,
        "legacy_goods_receipt_count": 4,
        "receipt_scope_mismatch_count": 0,
        "goods_receipt_line_count": 6,
        "company_receipt_line_count": 1,
        "legacy_receipt_line_count": 5,
        "receipt_line_scope_mismatch_count": 0,
        "gr_ir_write_off_restore_count": 4,
        "company_gr_ir_write_off_restore_count": 2,
        "legacy_gr_ir_write_off_restore_count": 2,
        "gr_ir_write_off_count": 2,
        "company_gr_ir_write_off_count": 1,
        "legacy_gr_ir_write_off_count": 1,
        "gr_ir_restore_count": 2,
        "company_gr_ir_restore_count": 1,
        "legacy_gr_ir_restore_count": 1,
        "gr_ir_release_scope_mismatch_count": 0,
        "gr_ir_restore_parent_mismatch_count": 1,
        "gr_ir_catch_up_count": 3,
        "company_gr_ir_catch_up_count": 0,
        "legacy_gr_ir_catch_up_count": 3,
        "gr_ir_catch_up_scope_mismatch_count": 0,
        "company_gr_ir_control_count": 1,
        "company_gr_ir_control_scope_mismatch_count": 1,
        "company_gr_ir_control_company_type_mismatch_count": 1,
        "ar_control_row_count": 2,
        "ar_control_accounts_company_owned": 1,
        "company_control_row_count": 2,
        "company_ar_ap_control_scope_mismatch_count": 1,
        "companies_missing_effective_currency": 1,
        "companies_missing_customer_or_supplier_control": 1,
        "aging_configuration_row_count": 1,
        "posted_unbalanced_entry_count": 0,
    }
    values.update(overrides)
    return TenantFacts(**values)  # type: ignore[arg-type]


def test_preflight_never_infers_legal_identity_and_requires_history_backfill_path() -> None:
    report = _row_report(facts())

    assert report["tenant_display_name"] == "Display name only"
    assert report["provisional_company_legal_identity"] is None
    assert report["account_backfill_needs_controlled_history_path"] is True
    assert report["safe_to_auto_confirm"] is False
    assert report["writes_performed"] is False
    assert report["required_company_configuration_still_missing"] == [
        "legal_name",
        "jurisdiction_code",
        "tax_registration_set",
        "sealing_dates",
        "lock_dates",
    ]


def test_preflight_flags_invalid_or_absent_tenant_defaults_without_substituting_defaults() -> None:
    report = _row_report(facts(currency_setting="bdt", fiscal_year_variant_setting=None))

    assert report["source_values"]["functional_currency"]["valid_format"] is False
    assert report["source_values"]["functional_currency"]["value"] == "bdt"
    assert report["source_values"]["fiscal_calendar_variant"]["value"] is None
    assert "functional_currency" in report["required_company_configuration_still_missing"]
    assert "fiscal_calendar_variant" in report["required_company_configuration_still_missing"]


def test_preflight_marks_partial_or_existing_ownership_for_review() -> None:
    partial = _row_report(facts(already_owned_account_count=1))
    existing_company = _row_report(facts(existing_company_count=1))

    assert partial["first_wave_ownership_unassigned"] is False
    assert existing_company["first_wave_ownership_unassigned"] is False


def test_preflight_requires_current_scope_migrations() -> None:
    with pytest.raises(RuntimeError, match="contains no active revision"):
        _validate_schema_revisions([])
    with pytest.raises(RuntimeError, match="requires numeric revision 0044"):
        _validate_schema_revisions(["0043"])
    with pytest.raises(RuntimeError, match="revision IDs are not numeric"):
        _validate_schema_revisions(["unknown-head"])

    _validate_schema_revisions(["0044"])
    _validate_schema_revisions(["0045"])


def test_report_is_explicitly_read_only_and_carries_limitations() -> None:
    report = build_report([facts()])

    assert report["read_only"] is True
    assert report["schema_requirement"] == "numeric Alembic revision 0044 or later (company_period_close)"
    assert report["tenant_count"] == 1
    assert report["tenants"][0]["writes_performed"] is False
    counts = report["tenants"][0]["counts"]
    assert counts["existing_company_units"] == 0
    assert counts["companies_marked_confirmed"] == 0
    assert counts["companies_not_currently_posting_ready"] == 0
    assert counts["company_owned_fiscal_periods"] == 0
    assert counts["legacy_tenant_fiscal_periods"] == 6
    assert counts["tenant_level_ar_ap_control_rows"] == 2
    assert counts["company_level_control_rows"] == 2
    assert counts["company_ar_ap_controls_with_scope_mismatch"] == 1
    assert counts["companies_missing_effective_functional_currency"] == 1
    assert counts["company_scoped_ar_documents"] == 1
    assert counts["company_scoped_ap_documents"] == 2
    assert counts["scoped_ar_documents_missing_company_control"] == 1
    assert counts["scoped_ap_documents_missing_company_control"] == 2
    assert counts["scoped_ar_lines_with_account_scope_mismatch"] == 1
    assert counts["scoped_ap_lines_with_account_scope_mismatch"] == 2
    assert counts["scoped_documents_missing_effective_currency"] == 1
    assert counts["company_owned_purchase_orders"] == 1
    assert counts["legacy_tenant_purchase_orders"] == 3
    assert counts["purchase_order_lines_with_account_scope_mismatch"] == 1
    assert counts["invoice_matches"] == 2
    assert counts["company_scoped_invoice_matches"] == 1
    assert counts["legacy_tenant_invoice_matches"] == 1
    assert counts["invoice_matches_with_parent_scope_mismatch"] == 1
    assert counts["company_owned_goods_receipts"] == 1
    assert counts["goods_receipts_with_parent_scope_mismatch"] == 0
    assert counts["gr_ir_write_off_and_restore_rows"] == 4
    assert counts["company_owned_gr_ir_write_off_and_restore_rows"] == 2
    assert counts["legacy_tenant_gr_ir_write_off_and_restore_rows"] == 2
    assert counts["gr_ir_write_off_rows"] == 2
    assert counts["company_owned_gr_ir_write_off_rows"] == 1
    assert counts["legacy_tenant_gr_ir_write_off_rows"] == 1
    assert counts["gr_ir_restore_rows"] == 2
    assert counts["company_owned_gr_ir_restore_rows"] == 1
    assert counts["legacy_tenant_gr_ir_restore_rows"] == 1
    assert counts["gr_ir_restores_with_parent_mismatch"] == 1
    assert counts["gr_ir_catch_up_rows"] == 3
    assert counts["company_gr_ir_control_declarations"] == 1
    assert counts["company_gr_ir_controls_with_account_scope_mismatch"] == 1
    assert counts["company_gr_ir_controls_with_non_company_target"] == 1
    assert any("do not prove balance preservation" in item for item in report["limitations"])
    assert any("do not authorize writes or backfills" in item for item in report["limitations"])


def test_preflight_evidence_output_is_private_and_never_overwrites(tmp_path) -> None:  # type: ignore[no-untyped-def]
    destination = tmp_path / "preflight.json"
    original = '{"evidence": "original"}\n'
    _write_report_file(destination, original)

    assert destination.read_text(encoding="utf-8") == original
    assert stat.S_IMODE(destination.stat().st_mode) & 0o077 == 0
    with pytest.raises(FileExistsError):
        _write_report_file(destination, '{"evidence": "replacement"}\n')
    assert destination.read_text(encoding="utf-8") == original
