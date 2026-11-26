from __future__ import annotations

import stat
import uuid
from dataclasses import asdict
from types import SimpleNamespace
from unittest.mock import Mock

from sqlalchemy.sql.elements import TextClause

import pytest

from tools.company_scope_preflight import (
    TenantFacts,
    _assert_schema_revision,
    _facts,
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
        "company_configuration_non_company_target_count": 1,
        "company_confirmation_scope_mismatch_count": 2,
        "company_confirmation_invalid_actor_count": 1,
        "stale_company_confirmation_count": 1,
        "companies_not_posting_ready": 0,
        "companies_with_incomplete_current_configuration_count": 1,
        "companies_missing_current_hierarchy_version_count": 1,
        "companies_with_current_parent_scope_mismatch_count": 2,
        "account_count": 12,
        "accounts_with_ledger_history": 8,
        "company_owned_accounts_with_ledger_history_count": 5,
        "already_owned_account_count": 0,
        "legacy_account_count": 12,
        "company_account_owner_type_mismatch_count": 1,
        "account_parent_company_scope_mismatch_count": 2,
        "company_account_rollup_mismatch_count": 3,
        "journal_entry_count": 20,
        "posted_entry_count": 18,
        "already_scoped_entry_count": 0,
        "legacy_journal_entry_count": 20,
        "journal_entry_non_company_owner_count": 1,
        "journal_line_count": 50,
        "journal_line_missing_tenant_entry_count": 1,
        "journal_line_missing_tenant_account_count": 1,
        "journal_line_account_scope_mismatch_count": 2,
        "journal_entry_missing_tenant_period_count": 1,
        "journal_period_scope_mismatch_count": 1,
        "fiscal_period_count": 6,
        "company_fiscal_period_count": 0,
        "legacy_tenant_fiscal_period_count": 6,
        "company_fiscal_period_non_company_owner_count": 1,
        "company_closed_period_count": 2,
        "close_run_missing_tenant_period_count": 1,
        "close_step_missing_tenant_run_count": 1,
        "company_closed_periods_missing_close_run_count": 1,
        "company_closed_periods_with_incomplete_close_steps_count": 1,
        "company_closed_periods_missing_approved_close_request_count": 1,
        "ar_document_count": 2,
        "ap_document_count": 3,
        "scoped_ar_document_count": 1,
        "legacy_ar_document_count": 1,
        "scoped_ap_document_count": 2,
        "legacy_ap_document_count": 1,
        "ar_ap_document_non_company_owner_count": 1,
        "ar_ap_document_missing_tenant_journal_count": 1,
        "ar_ap_document_journal_scope_mismatch_count": 1,
        "ar_ap_document_account_scope_mismatch_count": 2,
        "ar_ap_allocation_count": 6,
        "orphaned_ar_ap_allocation_count": 1,
        "ar_ap_allocation_missing_source_or_journal_count": 1,
        "company_ar_ap_allocation_count": 2,
        "legacy_ar_ap_allocation_count": 3,
        "ar_ap_allocation_scope_mismatch_count": 1,
        "ap_withholding_account_scope_mismatch_count": 1,
        "scoped_ar_documents_missing_company_control": 1,
        "scoped_ap_documents_missing_company_control": 2,
        "ar_ap_line_missing_tenant_document_count": 1,
        "ar_ap_line_missing_tenant_account_count": 1,
        "ar_line_account_scope_mismatch_count": 1,
        "ap_line_account_scope_mismatch_count": 2,
        "scoped_documents_missing_effective_currency": 1,
        "purchase_order_count": 4,
        "company_purchase_order_count": 1,
        "company_purchase_order_past_draft_count": 1,
        "company_purchase_order_approved_count": 1,
        "company_purchase_order_closed_count": 0,
        "legacy_purchase_order_count": 3,
        "purchase_order_line_account_scope_mismatch_count": 1,
        "procurement_non_company_owner_count": 2,
        "invoice_match_count": 3,
        "company_invoice_match_count": 1,
        "legacy_invoice_match_count": 1,
        "invoice_match_missing_parent_count": 1,
        "invoice_match_scope_mismatch_count": 1,
        "goods_receipt_count": 5,
        "company_goods_receipt_count": 1,
        "legacy_goods_receipt_count": 4,
        "goods_receipt_missing_tenant_order_count": 1,
        "receipt_scope_mismatch_count": 0,
        "goods_receipt_line_count": 6,
        "company_receipt_line_count": 1,
        "legacy_receipt_line_count": 5,
        "goods_receipt_line_missing_tenant_parent_count": 1,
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
        "gr_ir_release_missing_tenant_parent_count": 1,
        "gr_ir_release_scope_mismatch_count": 0,
        "gr_ir_restore_missing_tenant_target_count": 1,
        "gr_ir_restore_parent_mismatch_count": 1,
        "gr_ir_catch_up_count": 3,
        "company_gr_ir_catch_up_count": 0,
        "legacy_gr_ir_catch_up_count": 3,
        "gr_ir_catch_up_missing_tenant_parent_count": 1,
        "gr_ir_catch_up_scope_mismatch_count": 0,
        "company_gr_ir_control_count": 1,
        "company_gr_ir_control_scope_mismatch_count": 1,
        "company_gr_ir_control_company_type_mismatch_count": 1,
        "tenant_gr_ir_control_count": 2,
        "tenant_gr_ir_control_accounts_company_owned": 1,
        "tenant_gr_ir_control_accounts_legacy": 0,
        "tenant_gr_ir_control_missing_tenant_account_count": 1,
        "ar_control_row_count": 2,
        "ar_control_accounts_company_owned": 1,
        "ar_control_accounts_legacy": 0,
        "ar_control_missing_tenant_account_count": 1,
        "company_control_row_count": 2,
        "company_ar_ap_control_scope_mismatch_count": 1,
        "approval_policy_count": 4,
        "company_approval_policy_count": 2,
        "legacy_approval_policy_count": 2,
        "company_approval_policy_company_type_mismatch_count": 1,
        "approval_policy_invalid_permission_count": 1,
        "company_approval_policy_blocked_purchase_order_count": 1,
        "approval_request_count": 3,
        "company_approval_request_count": 1,
        "legacy_approval_request_count": 2,
        "approval_request_non_company_owner_count": 1,
        "approval_request_requester_tenant_mismatch_count": 1,
        "approval_request_decider_human_tenant_mismatch_count": 1,
        "approval_request_self_decision_with_second_human_required_count": 1,
        "approval_request_invalid_decision_evidence_count": 1,
        "approval_request_cancelled_by_non_requester_count": 1,
        "approval_request_missing_tenant_subject_count": 1,
        "approval_request_unrecognized_subject_count": 1,
        "approval_request_action_subject_mismatch_count": 1,
        "approval_request_scope_mismatch_count": 1,
        "company_matching_policy_count": 3,
        "company_matching_confirmation_count": 2,
        "companies_missing_company_matching_policy": 1,
        "company_matching_policy_not_currently_confirmed_count": 1,
        "company_matching_stale_confirmation_count": 1,
        "company_matching_invalid_confirmation_actor_count": 1,
        "company_matching_non_company_owner_count": 1,
        "companies_missing_effective_currency": 1,
        "companies_missing_customer_or_supplier_control": 1,
        "aging_configuration_row_count": 1,
        "company_aging_configuration_row_count": 2,
        "companies_missing_company_aging_configuration": 1,
        "company_aging_non_company_owner_count": 1,
        "posted_unbalanced_entry_count": 0,
    }
    values.update(overrides)
    return TenantFacts(**values)  # type: ignore[arg-type]


def test_facts_executes_companion_sql_as_one_statement() -> None:
    expected = facts()
    connection = Mock()
    connection.execute.return_value = [SimpleNamespace(_mapping=asdict(expected))]

    assert _facts(connection) == [expected]
    connection.execute.assert_called_once()
    statement = connection.execute.call_args.args[0]
    assert isinstance(statement, TextClause)
    assert "FROM platform.tenant t" in str(statement)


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
    with pytest.raises(RuntimeError, match="requires numeric revision 0045"):
        _validate_schema_revisions(["0043"])
    with pytest.raises(RuntimeError, match="requires numeric revision 0045"):
        _validate_schema_revisions(["0044"])
    with pytest.raises(RuntimeError, match="revision IDs are not numeric"):
        _validate_schema_revisions(["unknown-head"])

    _validate_schema_revisions(["0045"])


def test_preflight_requires_enabled_company_po_approval_block_trigger() -> None:
    revision_result = Mock()
    revision_result.scalars.return_value.all.return_value = ["0045"]
    trigger_result = Mock()
    trigger_result.scalar_one.return_value = False
    missing_trigger_conn = Mock()
    missing_trigger_conn.execute.side_effect = [revision_result, trigger_result]

    with pytest.raises(
        RuntimeError, match="requires the enabled company purchase-order approval block trigger"
    ):
        _assert_schema_revision(missing_trigger_conn)

    trigger_result.scalar_one.return_value = True
    enabled_trigger_conn = Mock()
    enabled_trigger_conn.execute.side_effect = [revision_result, trigger_result]
    _assert_schema_revision(enabled_trigger_conn)


def test_report_is_explicitly_read_only_and_carries_limitations() -> None:
    report = build_report([facts()])

    assert report["read_only"] is True
    assert (
        report["schema_requirement"]
        == "numeric Alembic revision 0045 or later with enabled company PO approval block trigger"
    )
    assert report["tenant_count"] == 1
    assert report["tenants"][0]["writes_performed"] is False
    counts = report["tenants"][0]["counts"]
    assert counts["existing_company_units"] == 0
    assert counts["companies_marked_confirmed"] == 0
    assert counts["companies_not_currently_posting_ready"] == 0
    assert counts["companies_with_incomplete_current_configuration"] == 1
    assert counts["company_configurations_with_non_company_target"] == 1
    assert counts["company_confirmations_with_scope_mismatch"] == 2
    assert counts["company_confirmations_with_invalid_actor"] == 1
    assert counts["company_confirmations_with_stale_account_fingerprint"] == 1
    assert counts["companies_missing_current_hierarchy_version"] == 1
    assert counts["companies_with_current_parent_scope_mismatch"] == 2
    assert counts["company_owned_accounts_with_non_company_owner"] == 1
    assert counts["accounts_with_parent_company_scope_mismatch"] == 2
    assert counts["company_owned_accounts_with_ledger_history"] == 5
    assert counts["accounts"] == (counts["accounts_already_company_owned"] + counts["legacy_tenant_accounts"])
    assert counts["company_account_rollup_mismatch_rows"] == 3
    assert counts["company_owned_fiscal_periods"] == 0
    assert counts["legacy_tenant_fiscal_periods"] == 6
    assert counts["fiscal_periods"] == (
        counts["company_owned_fiscal_periods"] + counts["legacy_tenant_fiscal_periods"]
    )
    assert counts["company_fiscal_periods_with_non_company_owner"] == 1
    assert counts["company_closed_periods"] == 2
    assert counts["close_runs_with_missing_tenant_period"] == 1
    assert counts["close_steps_with_missing_tenant_run"] == 1
    assert counts["company_closed_periods_without_closed_run"] == 1
    assert counts["company_closed_periods_with_incomplete_checklist"] == 1
    assert counts["company_closed_periods_missing_required_approval"] == 1
    assert counts["journal_lines_with_company_scope_mismatch"] == 2
    assert counts["journal_lines_with_missing_tenant_entry"] == 1
    assert counts["journal_lines_with_missing_tenant_account"] == 1
    assert counts["journal_entries_with_period_scope_mismatch"] == 1
    assert counts["journal_entries_with_missing_tenant_period"] == 1
    assert counts["company_scoped_journal_entries_with_non_company_owner"] == 1
    assert counts["journal_entries"] == (
        counts["journal_entries_already_company_scoped"] + counts["legacy_tenant_journal_entries"]
    )
    assert counts["tenant_level_ar_ap_control_rows"] == 2
    assert counts["tenant_level_gr_ir_controls_on_company_owned_accounts"] == 1
    assert counts["tenant_ar_ap_controls_with_missing_tenant_account"] == 1
    assert counts["tenant_level_ar_ap_controls_on_company_owned_accounts"] == 1
    assert counts["tenant_level_ar_ap_controls_on_legacy_accounts"] == 0
    assert counts["tenant_level_ar_ap_control_rows"] == (
        counts["tenant_level_ar_ap_controls_on_company_owned_accounts"]
        + counts["tenant_level_ar_ap_controls_on_legacy_accounts"]
        + counts["tenant_ar_ap_controls_with_missing_tenant_account"]
    )
    assert counts["company_level_control_rows"] == 2
    assert counts["company_ar_ap_controls_with_scope_mismatch"] == 1
    assert counts["approval_policies"] == 4
    assert counts["company_scoped_approval_policies"] == 2
    assert counts["legacy_tenant_approval_policies"] == 2
    assert counts["approval_policies"] == (
        counts["company_scoped_approval_policies"] + counts["legacy_tenant_approval_policies"]
    )
    assert counts["company_approval_policies_with_non_company_target"] == 1
    assert counts["approval_policies_with_missing_or_non_human_permission"] == 1
    assert counts["company_approval_policies_with_blocked_purchase_order_action"] == 1
    assert counts["approval_requests"] == 3
    assert counts["company_scoped_approval_requests"] == 1
    assert counts["legacy_tenant_approval_requests"] == 2
    assert counts["approval_requests"] == (
        counts["company_scoped_approval_requests"] + counts["legacy_tenant_approval_requests"]
    )
    assert counts["approval_requests_with_non_company_owner"] == 1
    assert counts["approval_requesters_missing_or_outside_tenant"] == 1
    assert counts["approved_or_rejected_requests_with_invalid_decider"] == 1
    assert counts["approval_requests_with_self_decision_where_second_human_required"] == 1
    assert counts["approval_requests_with_invalid_decision_evidence"] == 1
    assert counts["approval_requests_cancelled_by_non_requester"] == 1
    assert counts["approval_requests_with_missing_tenant_subject"] == 1
    assert counts["approval_requests_with_unrecognized_subject_type"] == 1
    assert counts["approval_requests_with_action_subject_mismatch"] == 1
    assert counts["approval_requests_with_subject_scope_mismatch"] == 1
    assert counts["company_matching_policies"] == 3
    assert counts["company_matching_confirmations"] == 2
    assert counts["companies_missing_company_matching_policy"] == 1
    assert counts["company_matching_policies_not_currently_confirmed"] == 1
    assert counts["company_matching_stale_confirmations"] == 1
    assert counts["company_matching_confirmations_with_invalid_actor"] == 1
    assert counts["company_matching_rows_with_non_company_owner"] == 1
    assert counts["company_aging_configuration_rows"] == 2
    assert counts["companies_missing_company_aging_configuration"] == 1
    assert counts["company_aging_rows_with_non_company_owner"] == 1
    assert counts["companies_missing_effective_functional_currency"] == 1
    assert counts["company_scoped_ar_documents"] == 1
    assert counts["legacy_tenant_ar_documents"] == 1
    assert counts["ar_documents"] == (
        counts["company_scoped_ar_documents"] + counts["legacy_tenant_ar_documents"]
    )
    assert counts["company_scoped_ap_documents"] == 2
    assert counts["legacy_tenant_ap_documents"] == 1
    assert counts["ap_documents"] == (
        counts["company_scoped_ap_documents"] + counts["legacy_tenant_ap_documents"]
    )
    assert counts["company_scoped_ar_ap_documents_with_non_company_owner"] == 1
    assert counts["ar_ap_documents_with_journal_scope_mismatch"] == 1
    assert counts["ar_ap_documents_with_missing_tenant_journal"] == 1
    assert counts["ar_ap_documents_with_control_or_tax_account_scope_mismatch"] == 2
    assert counts["ar_ap_allocations"] == 6
    assert counts["ar_ap_allocations_with_missing_target_document"] == 1
    assert counts["ar_ap_allocations_with_missing_source_or_journal"] == 1
    assert counts["company_scoped_ar_ap_allocations"] == 2
    assert counts["legacy_tenant_ar_ap_allocations"] == 3
    assert counts["ar_ap_allocations"] == (
        counts["company_scoped_ar_ap_allocations"]
        + counts["legacy_tenant_ar_ap_allocations"]
        + counts["ar_ap_allocations_with_missing_target_document"]
    )
    assert counts["ar_ap_allocations_with_parent_scope_mismatch"] == 1
    assert counts["ap_allocations_with_withholding_account_scope_mismatch"] == 1
    assert counts["scoped_ar_documents_missing_company_control"] == 1
    assert counts["scoped_ap_documents_missing_company_control"] == 2
    assert counts["ar_ap_lines_with_missing_tenant_document"] == 1
    assert counts["ar_ap_lines_with_missing_tenant_account"] == 1
    assert counts["ar_lines_with_account_scope_mismatch"] == 1
    assert counts["ap_lines_with_account_scope_mismatch"] == 2
    assert counts["scoped_documents_missing_effective_currency"] == 1
    assert counts["company_owned_purchase_orders"] == 1
    assert counts["company_purchase_orders_approved_or_closed"] == 1
    assert counts["company_purchase_orders_approved"] == 1
    assert counts["company_purchase_orders_closed"] == 0
    assert counts["company_purchase_orders_approved_or_closed"] == (
        counts["company_purchase_orders_approved"] + counts["company_purchase_orders_closed"]
    )
    assert counts["legacy_tenant_purchase_orders"] == 3
    assert counts["purchase_orders"] == (
        counts["company_owned_purchase_orders"] + counts["legacy_tenant_purchase_orders"]
    )
    assert counts["purchase_order_lines_with_account_scope_mismatch"] == 1
    assert counts["procurement_rows_with_non_company_owner"] == 2
    assert counts["invoice_matches"] == 3
    assert counts["company_scoped_invoice_matches"] == 1
    assert counts["legacy_tenant_invoice_matches"] == 1
    assert counts["invoice_matches_with_missing_tenant_parents"] == 1
    assert counts["invoice_matches_with_parent_scope_mismatch"] == 1
    assert counts["invoice_matches"] == (
        counts["company_scoped_invoice_matches"]
        + counts["legacy_tenant_invoice_matches"]
        + counts["invoice_matches_with_parent_scope_mismatch"]
    )
    assert counts["company_owned_goods_receipts"] == 1
    assert counts["legacy_tenant_goods_receipts"] == 4
    assert counts["goods_receipts"] == (
        counts["company_owned_goods_receipts"] + counts["legacy_tenant_goods_receipts"]
    )
    assert counts["goods_receipts_with_missing_tenant_order"] == 1
    assert counts["goods_receipts_with_parent_scope_mismatch"] == 0
    assert counts["goods_receipt_lines_with_missing_tenant_parent"] == 1
    assert counts["goods_receipt_lines"] == (
        counts["company_owned_goods_receipt_lines"] + counts["legacy_tenant_goods_receipt_lines"]
    )
    assert counts["gr_ir_write_off_and_restore_rows"] == 4
    assert counts["company_owned_gr_ir_write_off_and_restore_rows"] == 2
    assert counts["legacy_tenant_gr_ir_write_off_and_restore_rows"] == 2
    assert counts["gr_ir_write_off_and_restore_rows"] == (
        counts["company_owned_gr_ir_write_off_and_restore_rows"]
        + counts["legacy_tenant_gr_ir_write_off_and_restore_rows"]
    )
    assert counts["gr_ir_write_off_rows"] == 2
    assert counts["company_owned_gr_ir_write_off_rows"] == 1
    assert counts["legacy_tenant_gr_ir_write_off_rows"] == 1
    assert counts["gr_ir_restore_rows"] == 2
    assert counts["company_owned_gr_ir_restore_rows"] == 1
    assert counts["legacy_tenant_gr_ir_restore_rows"] == 1
    assert counts["gr_ir_write_off_and_restore_rows"] == (
        counts["gr_ir_write_off_rows"] + counts["gr_ir_restore_rows"]
    )
    assert counts["gr_ir_restores_with_missing_tenant_target"] == 1
    assert counts["gr_ir_restores_with_parent_mismatch"] == 1
    assert counts["gr_ir_release_rows_with_missing_tenant_parent"] == 1
    assert counts["gr_ir_catch_up_rows"] == 3
    assert counts["company_owned_gr_ir_catch_up_rows"] == 0
    assert counts["legacy_tenant_gr_ir_catch_up_rows"] == 3
    assert counts["gr_ir_catch_up_rows_with_missing_tenant_parent"] == 1
    assert counts["gr_ir_catch_up_rows"] == (
        counts["company_owned_gr_ir_catch_up_rows"] + counts["legacy_tenant_gr_ir_catch_up_rows"]
    )
    assert counts["company_gr_ir_control_declarations"] == 1
    assert counts["company_gr_ir_controls_with_account_scope_mismatch"] == 1
    assert counts["company_gr_ir_controls_with_non_company_target"] == 1
    assert counts["tenant_level_gr_ir_control_rows"] == 2
    assert counts["tenant_level_gr_ir_controls_on_company_owned_accounts"] == 1
    assert counts["tenant_level_gr_ir_controls_on_legacy_accounts"] == 0
    assert counts["tenant_gr_ir_controls_with_missing_tenant_account"] == 1
    assert counts["tenant_level_gr_ir_control_rows"] == (
        counts["tenant_level_gr_ir_controls_on_company_owned_accounts"]
        + counts["tenant_level_gr_ir_controls_on_legacy_accounts"]
        + counts["tenant_gr_ir_controls_with_missing_tenant_account"]
    )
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
