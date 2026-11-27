"""Read-only evidence for the E48 legacy-company ownership migration.

This instrument runs against the admin database role and makes no changes. It inventories
what can be copied from the existing tenant settings, how much ledger/subledger history is
present, and whether the proposed first-wave account/journal ownership is still unassigned.
It deliberately does not turn tenant name, slug, or region into legal identity, and does not
claim the result proves live migration safety; the output is an input to the reviewed migration.
The tenant inventory remains one statement in the companion SQL file to preserve a consistent snapshot.

Usage (from ``backend/`` after migration 0048 or a later numeric revision):

    python tools/company_scope_preflight.py
    python tools/company_scope_preflight.py --out /secure/path/company-scope-preflight.json
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

_BACKEND = Path(__file__).resolve().parent.parent
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

_CURRENCY = re.compile(r"^[A-Z]{3}$")
_MINIMUM_SCHEMA_REVISION = 48
_MINIMUM_SCHEMA_REVISION_LABEL = f"{_MINIMUM_SCHEMA_REVISION:04d}"
_SCHEMA_REQUIREMENT = (
    f"numeric Alembic revision {_MINIMUM_SCHEMA_REVISION_LABEL} or later "
    "with company PO approval and receipt-accrual guards enabled"
)
_FACTS_QUERY_PATH = Path(__file__).with_suffix(".sql")


def _validate_schema_revisions(revisions: Sequence[str]) -> None:
    """Refuse incomplete/stale schema snapshots instead of emitting a partial ownership report."""
    if not revisions:
        raise RuntimeError("Cannot run company-scope preflight: alembic_version contains no active revision.")
    try:
        numeric_revisions = [int(revision) for revision in revisions]
    except ValueError as exc:
        raise RuntimeError(
            "Cannot verify schema age: Alembic revision IDs are not numeric; review this tool before proceeding."
        ) from exc
    stale = [
        revision
        for revision, numeric in zip(revisions, numeric_revisions, strict=True)
        if numeric < _MINIMUM_SCHEMA_REVISION
    ]
    if stale:
        raise RuntimeError(
            f"Company-scope preflight requires numeric revision {_MINIMUM_SCHEMA_REVISION_LABEL} or later; "
            f"active revision(s) are {', '.join(stale)}."
        )


@dataclass(frozen=True, slots=True)
class TenantFacts:
    tenant_id: uuid.UUID
    slug: str
    tenant_name: str
    currency_setting: str | None
    fiscal_year_variant_setting: str | None
    existing_company_count: int
    confirmed_company_count: int
    company_configuration_row_count: int
    company_confirmation_row_count: int
    company_configuration_non_company_target_count: int
    company_confirmation_scope_mismatch_count: int
    company_confirmation_invalid_actor_count: int
    stale_company_confirmation_count: int
    companies_not_posting_ready: int
    companies_with_incomplete_current_configuration_count: int
    companies_missing_current_hierarchy_version_count: int
    companies_with_current_parent_scope_mismatch_count: int
    account_count: int
    accounts_with_ledger_history: int
    company_owned_accounts_with_ledger_history_count: int
    already_owned_account_count: int
    legacy_account_count: int
    company_account_owner_type_mismatch_count: int
    account_parent_company_scope_mismatch_count: int
    company_account_rollup_mismatch_count: int
    journal_entry_count: int
    posted_entry_count: int
    already_scoped_entry_count: int
    legacy_journal_entry_count: int
    journal_entry_non_company_owner_count: int
    journal_line_count: int
    journal_line_missing_tenant_entry_count: int
    journal_line_missing_tenant_account_count: int
    journal_line_account_scope_mismatch_count: int
    journal_entry_missing_tenant_period_count: int
    journal_period_scope_mismatch_count: int
    fiscal_period_count: int
    company_fiscal_period_count: int
    legacy_tenant_fiscal_period_count: int
    company_fiscal_period_non_company_owner_count: int
    company_closed_period_count: int
    close_run_missing_tenant_period_count: int
    close_step_missing_tenant_run_count: int
    company_closed_periods_missing_close_run_count: int
    company_closed_periods_with_incomplete_close_steps_count: int
    company_closed_periods_missing_approved_close_request_count: int
    ar_document_count: int
    ap_document_count: int
    scoped_ar_document_count: int
    legacy_ar_document_count: int
    scoped_ap_document_count: int
    legacy_ap_document_count: int
    ar_ap_document_non_company_owner_count: int
    ar_ap_document_missing_tenant_journal_count: int
    ar_ap_document_journal_scope_mismatch_count: int
    ar_ap_document_account_scope_mismatch_count: int
    ar_ap_allocation_count: int
    orphaned_ar_ap_allocation_count: int
    ar_ap_allocation_missing_source_or_journal_count: int
    company_ar_ap_allocation_count: int
    legacy_ar_ap_allocation_count: int
    ar_ap_allocation_scope_mismatch_count: int
    ap_withholding_account_scope_mismatch_count: int
    scoped_ar_documents_missing_company_control: int
    scoped_ap_documents_missing_company_control: int
    ar_ap_line_missing_tenant_document_count: int
    ar_ap_line_missing_tenant_account_count: int
    ar_line_account_scope_mismatch_count: int
    ap_line_account_scope_mismatch_count: int
    scoped_documents_missing_effective_currency: int
    purchase_order_count: int
    company_purchase_order_count: int
    company_purchase_order_past_draft_count: int
    company_purchase_order_approved_count: int
    company_purchase_order_closed_count: int
    legacy_purchase_order_count: int
    purchase_order_line_account_scope_mismatch_count: int
    procurement_non_company_owner_count: int
    invoice_match_count: int
    company_invoice_match_count: int
    legacy_invoice_match_count: int
    invoice_match_missing_parent_count: int
    invoice_match_scope_mismatch_count: int
    goods_receipt_count: int
    company_goods_receipt_count: int
    legacy_goods_receipt_count: int
    goods_receipt_missing_tenant_order_count: int
    receipt_scope_mismatch_count: int
    goods_receipt_line_count: int
    company_receipt_line_count: int
    legacy_receipt_line_count: int
    goods_receipt_line_missing_tenant_parent_count: int
    receipt_line_scope_mismatch_count: int
    gr_ir_write_off_restore_count: int
    company_gr_ir_write_off_restore_count: int
    legacy_gr_ir_write_off_restore_count: int
    gr_ir_write_off_count: int
    company_gr_ir_write_off_count: int
    legacy_gr_ir_write_off_count: int
    gr_ir_restore_count: int
    company_gr_ir_restore_count: int
    legacy_gr_ir_restore_count: int
    gr_ir_release_missing_tenant_parent_count: int
    gr_ir_release_scope_mismatch_count: int
    gr_ir_restore_missing_tenant_target_count: int
    gr_ir_restore_parent_mismatch_count: int
    gr_ir_catch_up_count: int
    company_gr_ir_catch_up_count: int
    legacy_gr_ir_catch_up_count: int
    gr_ir_catch_up_missing_tenant_parent_count: int
    gr_ir_catch_up_scope_mismatch_count: int
    company_gr_ir_control_count: int
    company_gr_ir_control_scope_mismatch_count: int
    company_gr_ir_control_company_type_mismatch_count: int
    tenant_gr_ir_control_count: int
    tenant_gr_ir_control_accounts_company_owned: int
    tenant_gr_ir_control_accounts_legacy: int
    tenant_gr_ir_control_missing_tenant_account_count: int
    ar_control_row_count: int
    ar_control_accounts_company_owned: int
    ar_control_accounts_legacy: int
    ar_control_missing_tenant_account_count: int
    company_control_row_count: int
    company_ar_ap_control_scope_mismatch_count: int
    approval_policy_count: int
    company_approval_policy_count: int
    legacy_approval_policy_count: int
    company_approval_policy_company_type_mismatch_count: int
    approval_policy_invalid_permission_count: int
    company_approval_purchase_order_policy_count: int
    approval_request_count: int
    company_approval_request_count: int
    legacy_approval_request_count: int
    approval_request_non_company_owner_count: int
    approval_request_requester_tenant_mismatch_count: int
    approval_request_decider_human_tenant_mismatch_count: int
    approval_request_self_decision_with_second_human_required_count: int
    approval_request_invalid_decision_evidence_count: int
    approval_request_cancelled_by_non_requester_count: int
    approval_request_missing_tenant_subject_count: int
    approval_request_unrecognized_subject_count: int
    approval_request_action_subject_mismatch_count: int
    approval_request_scope_mismatch_count: int
    company_matching_policy_count: int
    company_matching_confirmation_count: int
    companies_missing_company_matching_policy: int
    company_matching_policy_not_currently_confirmed_count: int
    company_matching_stale_confirmation_count: int
    company_matching_invalid_confirmation_actor_count: int
    company_matching_non_company_owner_count: int
    companies_missing_effective_currency: int
    companies_missing_customer_or_supplier_control: int
    aging_configuration_row_count: int
    company_aging_configuration_row_count: int
    companies_missing_company_aging_configuration: int
    company_aging_non_company_owner_count: int
    posted_unbalanced_entry_count: int


def _count_report(facts: TenantFacts) -> dict[str, int]:
    """Map raw inventory columns to stable report count names."""
    return {
        "existing_company_units": facts.existing_company_count,
        "companies_marked_confirmed": facts.confirmed_company_count,
        "company_configuration_versions": facts.company_configuration_row_count,
        "company_confirmation_records": facts.company_confirmation_row_count,
        "company_configurations_with_non_company_target": facts.company_configuration_non_company_target_count,
        "company_confirmations_with_scope_mismatch": facts.company_confirmation_scope_mismatch_count,
        "company_confirmations_with_invalid_actor": facts.company_confirmation_invalid_actor_count,
        "company_confirmations_with_stale_account_fingerprint": facts.stale_company_confirmation_count,
        "companies_not_currently_posting_ready": facts.companies_not_posting_ready,
        "companies_with_incomplete_current_configuration": facts.companies_with_incomplete_current_configuration_count,
        "companies_missing_current_hierarchy_version": facts.companies_missing_current_hierarchy_version_count,
        "companies_with_current_parent_scope_mismatch": facts.companies_with_current_parent_scope_mismatch_count,
        "accounts": facts.account_count,
        "accounts_with_posted_or_draft_ledger_lines": facts.accounts_with_ledger_history,
        "company_owned_accounts_with_ledger_history": facts.company_owned_accounts_with_ledger_history_count,
        "accounts_already_company_owned": facts.already_owned_account_count,
        "legacy_tenant_accounts": facts.legacy_account_count,
        "company_owned_accounts_with_non_company_owner": facts.company_account_owner_type_mismatch_count,
        "accounts_with_parent_company_scope_mismatch": facts.account_parent_company_scope_mismatch_count,
        "company_account_rollup_mismatch_rows": facts.company_account_rollup_mismatch_count,
        "journal_entries": facts.journal_entry_count,
        "posted_entries": facts.posted_entry_count,
        "journal_entries_already_company_scoped": facts.already_scoped_entry_count,
        "legacy_tenant_journal_entries": facts.legacy_journal_entry_count,
        "company_scoped_journal_entries_with_non_company_owner": facts.journal_entry_non_company_owner_count,
        "journal_lines": facts.journal_line_count,
        "journal_lines_with_missing_tenant_entry": facts.journal_line_missing_tenant_entry_count,
        "journal_lines_with_missing_tenant_account": facts.journal_line_missing_tenant_account_count,
        "journal_lines_with_company_scope_mismatch": facts.journal_line_account_scope_mismatch_count,
        "journal_entries_with_missing_tenant_period": facts.journal_entry_missing_tenant_period_count,
        "journal_entries_with_period_scope_mismatch": facts.journal_period_scope_mismatch_count,
        "fiscal_periods": facts.fiscal_period_count,
        "company_owned_fiscal_periods": facts.company_fiscal_period_count,
        "legacy_tenant_fiscal_periods": facts.legacy_tenant_fiscal_period_count,
        "company_fiscal_periods_with_non_company_owner": facts.company_fiscal_period_non_company_owner_count,
        "company_closed_periods": facts.company_closed_period_count,
        "close_runs_with_missing_tenant_period": facts.close_run_missing_tenant_period_count,
        "close_steps_with_missing_tenant_run": facts.close_step_missing_tenant_run_count,
        "company_closed_periods_without_closed_run": facts.company_closed_periods_missing_close_run_count,
        "company_closed_periods_with_incomplete_checklist": facts.company_closed_periods_with_incomplete_close_steps_count,
        "company_closed_periods_missing_required_approval": facts.company_closed_periods_missing_approved_close_request_count,
        "ar_documents": facts.ar_document_count,
        "ap_documents": facts.ap_document_count,
        "company_scoped_ar_documents": facts.scoped_ar_document_count,
        "legacy_tenant_ar_documents": facts.legacy_ar_document_count,
        "company_scoped_ap_documents": facts.scoped_ap_document_count,
        "legacy_tenant_ap_documents": facts.legacy_ap_document_count,
        "company_scoped_ar_ap_documents_with_non_company_owner": facts.ar_ap_document_non_company_owner_count,
        "ar_ap_documents_with_missing_tenant_journal": facts.ar_ap_document_missing_tenant_journal_count,
        "ar_ap_documents_with_journal_scope_mismatch": facts.ar_ap_document_journal_scope_mismatch_count,
        "ar_ap_documents_with_control_or_tax_account_scope_mismatch": facts.ar_ap_document_account_scope_mismatch_count,
        "ar_ap_allocations": facts.ar_ap_allocation_count,
        "ar_ap_allocations_with_missing_target_document": facts.orphaned_ar_ap_allocation_count,
        "ar_ap_allocations_with_missing_source_or_journal": facts.ar_ap_allocation_missing_source_or_journal_count,
        "company_scoped_ar_ap_allocations": facts.company_ar_ap_allocation_count,
        "legacy_tenant_ar_ap_allocations": facts.legacy_ar_ap_allocation_count,
        "ar_ap_allocations_with_parent_scope_mismatch": facts.ar_ap_allocation_scope_mismatch_count,
        "ap_allocations_with_withholding_account_scope_mismatch": facts.ap_withholding_account_scope_mismatch_count,
        "scoped_ar_documents_missing_company_control": facts.scoped_ar_documents_missing_company_control,
        "scoped_ap_documents_missing_company_control": facts.scoped_ap_documents_missing_company_control,
        "ar_ap_lines_with_missing_tenant_document": facts.ar_ap_line_missing_tenant_document_count,
        "ar_ap_lines_with_missing_tenant_account": facts.ar_ap_line_missing_tenant_account_count,
        "ar_lines_with_account_scope_mismatch": facts.ar_line_account_scope_mismatch_count,
        "ap_lines_with_account_scope_mismatch": facts.ap_line_account_scope_mismatch_count,
        "scoped_documents_missing_effective_currency": facts.scoped_documents_missing_effective_currency,
        "purchase_orders": facts.purchase_order_count,
        "company_owned_purchase_orders": facts.company_purchase_order_count,
        "company_purchase_orders_approved_or_closed": facts.company_purchase_order_past_draft_count,
        "company_purchase_orders_approved": facts.company_purchase_order_approved_count,
        "company_purchase_orders_closed": facts.company_purchase_order_closed_count,
        "legacy_tenant_purchase_orders": facts.legacy_purchase_order_count,
        "purchase_order_lines_with_account_scope_mismatch": facts.purchase_order_line_account_scope_mismatch_count,
        "procurement_rows_with_non_company_owner": facts.procurement_non_company_owner_count,
        "invoice_matches": facts.invoice_match_count,
        "company_scoped_invoice_matches": facts.company_invoice_match_count,
        "legacy_tenant_invoice_matches": facts.legacy_invoice_match_count,
        "invoice_matches_with_missing_tenant_parents": facts.invoice_match_missing_parent_count,
        "invoice_matches_with_parent_scope_mismatch": facts.invoice_match_scope_mismatch_count,
        "goods_receipts": facts.goods_receipt_count,
        "company_owned_goods_receipts": facts.company_goods_receipt_count,
        "legacy_tenant_goods_receipts": facts.legacy_goods_receipt_count,
        "goods_receipts_with_missing_tenant_order": facts.goods_receipt_missing_tenant_order_count,
        "goods_receipts_with_parent_scope_mismatch": facts.receipt_scope_mismatch_count,
        "goods_receipt_lines": facts.goods_receipt_line_count,
        "company_owned_goods_receipt_lines": facts.company_receipt_line_count,
        "legacy_tenant_goods_receipt_lines": facts.legacy_receipt_line_count,
        "goods_receipt_lines_with_missing_tenant_parent": facts.goods_receipt_line_missing_tenant_parent_count,
        "goods_receipt_lines_with_parent_scope_mismatch": facts.receipt_line_scope_mismatch_count,
        "gr_ir_write_off_and_restore_rows": facts.gr_ir_write_off_restore_count,
        "company_owned_gr_ir_write_off_and_restore_rows": facts.company_gr_ir_write_off_restore_count,
        "legacy_tenant_gr_ir_write_off_and_restore_rows": facts.legacy_gr_ir_write_off_restore_count,
        "gr_ir_write_off_rows": facts.gr_ir_write_off_count,
        "company_owned_gr_ir_write_off_rows": facts.company_gr_ir_write_off_count,
        "legacy_tenant_gr_ir_write_off_rows": facts.legacy_gr_ir_write_off_count,
        "gr_ir_restore_rows": facts.gr_ir_restore_count,
        "company_owned_gr_ir_restore_rows": facts.company_gr_ir_restore_count,
        "legacy_tenant_gr_ir_restore_rows": facts.legacy_gr_ir_restore_count,
        "gr_ir_release_rows_with_missing_tenant_parent": facts.gr_ir_release_missing_tenant_parent_count,
        "gr_ir_release_rows_with_parent_scope_mismatch": facts.gr_ir_release_scope_mismatch_count,
        "gr_ir_restores_with_missing_tenant_target": facts.gr_ir_restore_missing_tenant_target_count,
        "gr_ir_restores_with_parent_mismatch": facts.gr_ir_restore_parent_mismatch_count,
        "gr_ir_catch_up_rows": facts.gr_ir_catch_up_count,
        "company_owned_gr_ir_catch_up_rows": facts.company_gr_ir_catch_up_count,
        "legacy_tenant_gr_ir_catch_up_rows": facts.legacy_gr_ir_catch_up_count,
        "gr_ir_catch_up_rows_with_missing_tenant_parent": facts.gr_ir_catch_up_missing_tenant_parent_count,
        "gr_ir_catch_up_rows_with_parent_scope_mismatch": facts.gr_ir_catch_up_scope_mismatch_count,
        "company_gr_ir_control_declarations": facts.company_gr_ir_control_count,
        "company_gr_ir_controls_with_account_scope_mismatch": facts.company_gr_ir_control_scope_mismatch_count,
        "company_gr_ir_controls_with_non_company_target": facts.company_gr_ir_control_company_type_mismatch_count,
        "tenant_level_gr_ir_control_rows": facts.tenant_gr_ir_control_count,
        "tenant_level_gr_ir_controls_on_company_owned_accounts": facts.tenant_gr_ir_control_accounts_company_owned,
        "tenant_level_gr_ir_controls_on_legacy_accounts": facts.tenant_gr_ir_control_accounts_legacy,
        "tenant_gr_ir_controls_with_missing_tenant_account": facts.tenant_gr_ir_control_missing_tenant_account_count,
        "tenant_level_ar_ap_control_rows": facts.ar_control_row_count,
        "tenant_level_ar_ap_controls_on_company_owned_accounts": facts.ar_control_accounts_company_owned,
        "tenant_level_ar_ap_controls_on_legacy_accounts": facts.ar_control_accounts_legacy,
        "tenant_ar_ap_controls_with_missing_tenant_account": facts.ar_control_missing_tenant_account_count,
        "company_level_control_rows": facts.company_control_row_count,
        "company_ar_ap_controls_with_scope_mismatch": facts.company_ar_ap_control_scope_mismatch_count,
        "approval_policies": facts.approval_policy_count,
        "company_scoped_approval_policies": facts.company_approval_policy_count,
        "legacy_tenant_approval_policies": facts.legacy_approval_policy_count,
        "company_approval_policies_with_non_company_target": facts.company_approval_policy_company_type_mismatch_count,
        "approval_policies_with_missing_or_non_human_permission": facts.approval_policy_invalid_permission_count,
        "company_approval_policies_for_purchase_orders": facts.company_approval_purchase_order_policy_count,
        "approval_requests": facts.approval_request_count,
        "company_scoped_approval_requests": facts.company_approval_request_count,
        "legacy_tenant_approval_requests": facts.legacy_approval_request_count,
        "approval_requests_with_non_company_owner": facts.approval_request_non_company_owner_count,
        "approval_requesters_missing_or_outside_tenant": facts.approval_request_requester_tenant_mismatch_count,
        "approved_or_rejected_requests_with_invalid_decider": facts.approval_request_decider_human_tenant_mismatch_count,
        "approval_requests_with_self_decision_where_second_human_required": facts.approval_request_self_decision_with_second_human_required_count,
        "approval_requests_with_invalid_decision_evidence": facts.approval_request_invalid_decision_evidence_count,
        "approval_requests_cancelled_by_non_requester": facts.approval_request_cancelled_by_non_requester_count,
        "approval_requests_with_missing_tenant_subject": facts.approval_request_missing_tenant_subject_count,
        "approval_requests_with_unrecognized_subject_type": facts.approval_request_unrecognized_subject_count,
        "approval_requests_with_action_subject_mismatch": facts.approval_request_action_subject_mismatch_count,
        "approval_requests_with_subject_scope_mismatch": facts.approval_request_scope_mismatch_count,
        "company_matching_policies": facts.company_matching_policy_count,
        "company_matching_confirmations": facts.company_matching_confirmation_count,
        "companies_missing_company_matching_policy": facts.companies_missing_company_matching_policy,
        "company_matching_policies_not_currently_confirmed": facts.company_matching_policy_not_currently_confirmed_count,
        "company_matching_stale_confirmations": facts.company_matching_stale_confirmation_count,
        "company_matching_confirmations_with_invalid_actor": facts.company_matching_invalid_confirmation_actor_count,
        "company_matching_rows_with_non_company_owner": facts.company_matching_non_company_owner_count,
        "companies_missing_effective_functional_currency": facts.companies_missing_effective_currency,
        "companies_missing_customer_or_supplier_control": facts.companies_missing_customer_or_supplier_control,
        "tenant_level_aging_configuration_rows": facts.aging_configuration_row_count,
        "company_aging_configuration_rows": facts.company_aging_configuration_row_count,
        "companies_missing_company_aging_configuration": facts.companies_missing_company_aging_configuration,
        "company_aging_rows_with_non_company_owner": facts.company_aging_non_company_owner_count,
        "posted_entries_failing_balance_check": facts.posted_unbalanced_entry_count,
    }


def _missing_company_configuration_fields(facts: TenantFacts) -> list[str]:
    """List required source values that cannot be inferred from tenant display metadata."""
    missing = ["legal_name", "jurisdiction_code", "tax_registration_set", "sealing_dates", "lock_dates"]
    if facts.currency_setting is None or not _CURRENCY.fullmatch(facts.currency_setting):
        missing.append("functional_currency")
    if not facts.fiscal_year_variant_setting:
        missing.append("fiscal_calendar_variant")
    if facts.account_count == 0:
        missing.append("chart_of_accounts")
    return missing


def _source_values(facts: TenantFacts) -> dict[str, Any]:
    """Return only explicitly sourced tenant settings; never infer legal identity."""
    return {
        "functional_currency": {
            "value": facts.currency_setting,
            "source": "platform.tenant_setting[currency]" if facts.currency_setting is not None else None,
            "valid_format": bool(facts.currency_setting and _CURRENCY.fullmatch(facts.currency_setting)),
        },
        "fiscal_calendar_variant": {
            "value": facts.fiscal_year_variant_setting,
            "source": "platform.tenant_setting[fiscal_year_variant]"
            if facts.fiscal_year_variant_setting is not None
            else None,
        },
    }


def _row_report(facts: TenantFacts) -> dict[str, Any]:
    """Derive explicit unknowns and safe next-step flags without inventing source data."""
    missing = _missing_company_configuration_fields(facts)
    ownership_clear = facts.existing_company_count == 0 and facts.already_owned_account_count == 0
    journal_scope_clear = facts.already_scoped_entry_count == 0
    return {
        "tenant_id": str(facts.tenant_id),
        "tenant_slug": facts.slug,
        # Display-only context; never used as legal identity.
        "tenant_display_name": facts.tenant_name,
        "provisional_company_legal_identity": None,
        "source_values": _source_values(facts),
        "required_company_configuration_still_missing": missing,
        "counts": _count_report(facts),
        "first_wave_ownership_unassigned": ownership_clear and journal_scope_clear,
        "account_backfill_needs_controlled_history_path": facts.accounts_with_ledger_history > 0,
        "safe_to_auto_confirm": False,
        "writes_performed": False,
    }


def _assert_schema_revision(conn: Any) -> None:
    try:
        revisions = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
    except SQLAlchemyError as exc:
        raise RuntimeError(
            f"Cannot verify Alembic schema revision; apply migration {_MINIMUM_SCHEMA_REVISION_LABEL} "
            "before running company-scope preflight."
        ) from exc
    _validate_schema_revisions(revisions)
    _assert_company_procurement_guards_enabled(conn)


def _assert_company_procurement_guards_enabled(conn: Any) -> None:
    """Require the current direct PO-approval and receipt-accrual guards before inventory."""
    try:
        guard_enabled = conn.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1
                      FROM pg_trigger tr
                      JOIN pg_class tbl ON tbl.oid = tr.tgrelid
                      JOIN pg_namespace ns ON ns.oid = tbl.relnamespace
                      JOIN pg_proc fn ON fn.oid = tr.tgfoid
                      JOIN pg_namespace fns ON fns.oid = fn.pronamespace
                     WHERE ns.nspname = 'prc'
                       AND tbl.relname = 'purchase_order'
                       AND tr.tgname = 'trg_company_purchase_order_approval_actor'
                       AND fns.nspname = 'prc'
                       AND fn.proname = 'assert_company_purchase_order_approval_actor'
                       AND NOT tr.tgisinternal
                       AND tr.tgenabled IN ('O', 'A')
                ) AND EXISTS (
                    SELECT 1
                      FROM pg_trigger tr
                      JOIN pg_class tbl ON tbl.oid = tr.tgrelid
                      JOIN pg_namespace ns ON ns.oid = tbl.relnamespace
                      JOIN pg_proc fn ON fn.oid = tr.tgfoid
                      JOIN pg_namespace fns ON fns.oid = fn.pronamespace
                     WHERE ns.nspname = 'prc'
                       AND tbl.relname = 'goods_receipt'
                       AND tr.tgname = 'trg_goods_receipt_accrued'
                       AND fns.nspname = 'prc'
                       AND fn.proname = 'assert_receipt_accrued'
                       AND NOT tr.tgisinternal
                       AND tr.tgenabled IN ('O', 'A')
                )
                """
            )
        ).scalar_one()
    except SQLAlchemyError as exc:
        raise RuntimeError("Cannot verify the company procurement approval/accrual guards.") from exc
    if not guard_enabled:
        raise RuntimeError(
            "Company-scope preflight requires enabled company PO-approval and receipt-accrual guards."
        )


def _facts(conn: Any) -> list[TenantFacts]:
    """Read tenant settings and ownership/history counts using one stable SQL snapshot."""
    query = _FACTS_QUERY_PATH.read_text(encoding="utf-8")
    result = conn.execute(text(query))
    return [TenantFacts(**dict(row._mapping)) for row in result]


def build_report(rows: list[TenantFacts]) -> dict[str, Any]:
    return {
        "report": "E48 legacy company ownership preflight",
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "schema_requirement": _SCHEMA_REQUIREMENT,
        "read_only": True,
        "tenant_count": len(rows),
        "tenants": [_row_report(row) for row in rows],
        "limitations": [
            "Tenant name, slug, and region are not legal identity and are not copied into company legal fields.",
            "Counts do not prove balance preservation; the reviewed migration must compare before/after ledger answers.",
            "This report does not backfill AP/AR, procurement, fiscal periods, approvals, or GR/IR ownership.",
            "Procurement and GR/IR counts describe stored ownership and parent-scope consistency only; they do not authorize writes or backfills.",
            "Company-vs-legacy fiscal-period counts describe current metadata only; they do not authorize period reassignment.",
            "Company control and currency counts are configuration-readiness indicators, not proof of posting or balance preservation.",
            "Tenant and company aging configurations are separate; company aging does not fall back to tenant edges, and counts do not assess bucket suitability.",
            "Run against the production-equivalent database with the admin role and retain the output with migration evidence.",
        ],
    }


def _write_report_file(path: Path, payload: str) -> None:
    """Create protected evidence without clobbering a prior preflight report."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(payload)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _engine() -> Engine:
    from app.platform.config import get_settings

    settings = get_settings()
    return create_engine(str(settings.database_admin_url), poolclass=NullPool, future=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="optional JSON output path; stdout remains quiet")
    args = parser.parse_args(argv)
    engine = _engine()
    try:
        with engine.connect() as conn, conn.begin():
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            _assert_schema_revision(conn)
            rows = _facts(conn)
    finally:
        engine.dispose()
    payload = json.dumps(build_report(rows), indent=2, sort_keys=True) + "\n"
    if args.out:
        try:
            _write_report_file(args.out, payload)
        except FileExistsError:
            parser.error(f"refusing to overwrite existing evidence file: {args.out}")
        print(f"Wrote read-only E48 preflight for {len(rows)} tenants to {args.out}")  # noqa: T201
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
