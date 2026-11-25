"""Read-only evidence for the E48 legacy-company ownership migration.

This instrument runs against the admin database role and makes no changes. It inventories
what can be copied from the existing tenant settings, how much ledger/subledger history is
present, and whether the proposed first-wave account/journal ownership is still unassigned.
It deliberately does not turn tenant name, slug, or region into legal identity, and does not
claim the result proves live migration safety; the output is an input to the reviewed migration.

Usage (from ``backend/`` after migration 0044 or a later numeric revision):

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
_MINIMUM_SCHEMA_REVISION = 44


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
            "Company-scope preflight requires numeric revision 0044 or later; "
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
    companies_not_posting_ready: int
    account_count: int
    accounts_with_ledger_history: int
    already_owned_account_count: int
    journal_entry_count: int
    posted_entry_count: int
    already_scoped_entry_count: int
    journal_line_count: int
    fiscal_period_count: int
    company_fiscal_period_count: int
    legacy_tenant_fiscal_period_count: int
    ar_document_count: int
    ap_document_count: int
    scoped_ar_document_count: int
    scoped_ap_document_count: int
    scoped_ar_documents_missing_company_control: int
    scoped_ap_documents_missing_company_control: int
    scoped_ar_line_account_scope_mismatch_count: int
    scoped_ap_line_account_scope_mismatch_count: int
    scoped_documents_missing_effective_currency: int
    purchase_order_count: int
    company_purchase_order_count: int
    legacy_purchase_order_count: int
    purchase_order_line_account_scope_mismatch_count: int
    invoice_match_count: int
    company_invoice_match_count: int
    legacy_invoice_match_count: int
    invoice_match_scope_mismatch_count: int
    goods_receipt_count: int
    company_goods_receipt_count: int
    legacy_goods_receipt_count: int
    receipt_scope_mismatch_count: int
    goods_receipt_line_count: int
    company_receipt_line_count: int
    legacy_receipt_line_count: int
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
    gr_ir_release_scope_mismatch_count: int
    gr_ir_restore_parent_mismatch_count: int
    gr_ir_catch_up_count: int
    company_gr_ir_catch_up_count: int
    legacy_gr_ir_catch_up_count: int
    gr_ir_catch_up_scope_mismatch_count: int
    company_gr_ir_control_count: int
    company_gr_ir_control_scope_mismatch_count: int
    company_gr_ir_control_company_type_mismatch_count: int
    ar_control_row_count: int
    ar_control_accounts_company_owned: int
    company_control_row_count: int
    company_ar_ap_control_scope_mismatch_count: int
    companies_missing_effective_currency: int
    companies_missing_customer_or_supplier_control: int
    aging_configuration_row_count: int
    posted_unbalanced_entry_count: int


def _row_report(facts: TenantFacts) -> dict[str, Any]:
    """Derive explicit unknowns and safe next-step flags without inventing source data."""
    missing: list[str] = [
        "legal_name",
        "jurisdiction_code",
        "tax_registration_set",
        "sealing_dates",
        "lock_dates",
    ]
    if facts.currency_setting is None or not _CURRENCY.fullmatch(facts.currency_setting):
        missing.append("functional_currency")
    if not facts.fiscal_year_variant_setting:
        missing.append("fiscal_calendar_variant")
    if facts.account_count == 0:
        missing.append("chart_of_accounts")
    ownership_clear = facts.existing_company_count == 0 and facts.already_owned_account_count == 0
    journal_scope_clear = facts.already_scoped_entry_count == 0
    return {
        "tenant_id": str(facts.tenant_id),
        "tenant_slug": facts.slug,
        # Display-only context; never used as legal identity.
        "tenant_display_name": facts.tenant_name,
        "provisional_company_legal_identity": None,
        "source_values": {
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
        },
        "required_company_configuration_still_missing": missing,
        "counts": {
            "existing_company_units": facts.existing_company_count,
            "companies_marked_confirmed": facts.confirmed_company_count,
            "company_configuration_versions": facts.company_configuration_row_count,
            "company_confirmation_records": facts.company_confirmation_row_count,
            "companies_not_currently_posting_ready": facts.companies_not_posting_ready,
            "accounts": facts.account_count,
            "accounts_with_posted_or_draft_ledger_lines": facts.accounts_with_ledger_history,
            "accounts_already_company_owned": facts.already_owned_account_count,
            "journal_entries": facts.journal_entry_count,
            "posted_entries": facts.posted_entry_count,
            "journal_entries_already_company_scoped": facts.already_scoped_entry_count,
            "journal_lines": facts.journal_line_count,
            "fiscal_periods": facts.fiscal_period_count,
            "company_owned_fiscal_periods": facts.company_fiscal_period_count,
            "legacy_tenant_fiscal_periods": facts.legacy_tenant_fiscal_period_count,
            "ar_documents": facts.ar_document_count,
            "ap_documents": facts.ap_document_count,
            "company_scoped_ar_documents": facts.scoped_ar_document_count,
            "company_scoped_ap_documents": facts.scoped_ap_document_count,
            "scoped_ar_documents_missing_company_control": facts.scoped_ar_documents_missing_company_control,
            "scoped_ap_documents_missing_company_control": facts.scoped_ap_documents_missing_company_control,
            "scoped_ar_lines_with_account_scope_mismatch": facts.scoped_ar_line_account_scope_mismatch_count,
            "scoped_ap_lines_with_account_scope_mismatch": facts.scoped_ap_line_account_scope_mismatch_count,
            "scoped_documents_missing_effective_currency": facts.scoped_documents_missing_effective_currency,
            "purchase_orders": facts.purchase_order_count,
            "company_owned_purchase_orders": facts.company_purchase_order_count,
            "legacy_tenant_purchase_orders": facts.legacy_purchase_order_count,
            "purchase_order_lines_with_account_scope_mismatch": facts.purchase_order_line_account_scope_mismatch_count,
            "invoice_matches": facts.invoice_match_count,
            "company_scoped_invoice_matches": facts.company_invoice_match_count,
            "legacy_tenant_invoice_matches": facts.legacy_invoice_match_count,
            "invoice_matches_with_parent_scope_mismatch": facts.invoice_match_scope_mismatch_count,
            "goods_receipts": facts.goods_receipt_count,
            "company_owned_goods_receipts": facts.company_goods_receipt_count,
            "legacy_tenant_goods_receipts": facts.legacy_goods_receipt_count,
            "goods_receipts_with_parent_scope_mismatch": facts.receipt_scope_mismatch_count,
            "goods_receipt_lines": facts.goods_receipt_line_count,
            "company_owned_goods_receipt_lines": facts.company_receipt_line_count,
            "legacy_tenant_goods_receipt_lines": facts.legacy_receipt_line_count,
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
            "gr_ir_release_rows_with_parent_scope_mismatch": facts.gr_ir_release_scope_mismatch_count,
            "gr_ir_restores_with_parent_mismatch": facts.gr_ir_restore_parent_mismatch_count,
            "gr_ir_catch_up_rows": facts.gr_ir_catch_up_count,
            "company_owned_gr_ir_catch_up_rows": facts.company_gr_ir_catch_up_count,
            "legacy_tenant_gr_ir_catch_up_rows": facts.legacy_gr_ir_catch_up_count,
            "gr_ir_catch_up_rows_with_parent_scope_mismatch": facts.gr_ir_catch_up_scope_mismatch_count,
            "company_gr_ir_control_declarations": facts.company_gr_ir_control_count,
            "company_gr_ir_controls_with_account_scope_mismatch": facts.company_gr_ir_control_scope_mismatch_count,
            "company_gr_ir_controls_with_non_company_target": facts.company_gr_ir_control_company_type_mismatch_count,
            "tenant_level_ar_ap_control_rows": facts.ar_control_row_count,
            "tenant_level_controls_currently_on_company_owned_accounts": facts.ar_control_accounts_company_owned,
            "company_level_control_rows": facts.company_control_row_count,
            "company_ar_ap_controls_with_scope_mismatch": facts.company_ar_ap_control_scope_mismatch_count,
            "companies_missing_effective_functional_currency": facts.companies_missing_effective_currency,
            "companies_missing_customer_or_supplier_control": facts.companies_missing_customer_or_supplier_control,
            "tenant_level_aging_configuration_rows": facts.aging_configuration_row_count,
            "posted_entries_failing_balance_check": facts.posted_unbalanced_entry_count,
        },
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
            "Cannot verify Alembic schema revision; apply migration 0044 before running company-scope preflight."
        ) from exc
    _validate_schema_revisions(revisions)


def _facts(conn: Any) -> list[TenantFacts]:
    """Read tenant settings and ownership/history counts using one stable SQL snapshot."""
    result = conn.execute(
        text(
            """
            SELECT t.id AS tenant_id, t.slug, t.name AS tenant_name,
                   currency.value #>> '{}' AS currency_setting,
                   fiscal.value #>> '{}' AS fiscal_year_variant_setting,
                   (SELECT count(*) FROM platform.organisation_unit u
                     WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY') AS existing_company_count,
                   (SELECT count(*) FROM platform.organisation_unit u
                     WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
                       AND u.company_confirmation = 'CONFIRMED') AS confirmed_company_count,
                   (SELECT count(*) FROM platform.company_configuration c WHERE c.tenant_id = t.id)
                       AS company_configuration_row_count,
                   (SELECT count(*) FROM platform.company_confirmation c WHERE c.tenant_id = t.id)
                       AS company_confirmation_row_count,
                   (SELECT count(*) FROM platform.organisation_unit u
                     WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
                       AND NOT EXISTS (
                           SELECT 1 FROM platform.company_configuration c
                            WHERE c.tenant_id = u.tenant_id AND c.company_id = u.id
                              AND c.recorded_to IS NULL AND c.effective_from <= CURRENT_DATE
                              AND (c.effective_to IS NULL OR CURRENT_DATE < c.effective_to)
                              AND EXISTS (
                                  SELECT 1 FROM platform.company_confirmation cf
                                   WHERE cf.tenant_id = c.tenant_id AND cf.company_id = c.company_id
                                     AND cf.configuration_id = c.id
                                     AND cf.account_set_fingerprint = md5(coalesce((
                                         SELECT string_agg(a.id::text, ',' ORDER BY a.id)
                                           FROM fin.account a
                                          WHERE a.tenant_id = u.tenant_id AND a.company_id = u.id
                                     ), ''))
                              )
                       )) AS companies_not_posting_ready,
                   (SELECT count(*) FROM fin.account a WHERE a.tenant_id = t.id) AS account_count,
                   (SELECT count(DISTINCT a.id) FROM fin.account a
                      JOIN fin.journal_line l ON l.tenant_id = a.tenant_id AND l.account_id = a.id
                     WHERE a.tenant_id = t.id) AS accounts_with_ledger_history,
                   (SELECT count(*) FROM fin.account a
                     WHERE a.tenant_id = t.id AND a.company_id IS NOT NULL) AS already_owned_account_count,
                   (SELECT count(*) FROM fin.journal_entry e WHERE e.tenant_id = t.id) AS journal_entry_count,
                   (SELECT count(*) FROM fin.journal_entry e
                     WHERE e.tenant_id = t.id AND e.status = 'POSTED') AS posted_entry_count,
                   (SELECT count(*) FROM fin.journal_entry e
                     WHERE e.tenant_id = t.id AND e.company_id IS NOT NULL) AS already_scoped_entry_count,
                   (SELECT count(*) FROM fin.journal_line l WHERE l.tenant_id = t.id) AS journal_line_count,
                   (SELECT count(*) FROM fin.fiscal_period p WHERE p.tenant_id = t.id) AS fiscal_period_count,
                   (SELECT count(*) FROM fin.fiscal_period p
                     WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL) AS company_fiscal_period_count,
                   (SELECT count(*) FROM fin.fiscal_period p
                     WHERE p.tenant_id = t.id AND p.company_id IS NULL) AS legacy_tenant_fiscal_period_count,
                   (SELECT count(*) FROM fin.ar_document d WHERE d.tenant_id = t.id) AS ar_document_count,
                   (SELECT count(*) FROM fin.ap_document d WHERE d.tenant_id = t.id) AS ap_document_count,
                   (SELECT count(*) FROM fin.ar_document d
                     WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL) AS scoped_ar_document_count,
                   (SELECT count(*) FROM fin.ap_document d
                     WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL) AS scoped_ap_document_count,
                   (SELECT count(*) FROM fin.ar_document d
                     WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL
                       AND NOT EXISTS (SELECT 1 FROM fin.company_ar_control c
                                        WHERE c.tenant_id = d.tenant_id AND c.company_id = d.company_id
                                          AND c.party_type = 'CUSTOMER'
                                          AND c.account_id = d.control_account_id))
                       AS scoped_ar_documents_missing_company_control,
                   (SELECT count(*) FROM fin.ap_document d
                     WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL
                       AND NOT EXISTS (SELECT 1 FROM fin.company_ar_control c
                                        WHERE c.tenant_id = d.tenant_id AND c.company_id = d.company_id
                                          AND c.party_type = 'SUPPLIER'
                                          AND c.account_id = d.control_account_id))
                       AS scoped_ap_documents_missing_company_control,
                   (SELECT count(*) FROM fin.ar_line l
                      JOIN fin.ar_document d ON d.tenant_id = l.tenant_id AND d.id = l.document_id
                      LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
                     WHERE l.tenant_id = t.id AND d.company_id IS NOT NULL
                       AND (a.id IS NULL OR a.company_id IS DISTINCT FROM d.company_id))
                       AS scoped_ar_line_account_scope_mismatch_count,
                   (SELECT count(*) FROM fin.ap_line l
                      JOIN fin.ap_document d ON d.tenant_id = l.tenant_id AND d.id = l.document_id
                      LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
                     WHERE l.tenant_id = t.id AND d.company_id IS NOT NULL
                       AND (a.id IS NULL OR a.company_id IS DISTINCT FROM d.company_id))
                       AS scoped_ap_line_account_scope_mismatch_count,
                   (SELECT count(*) FROM (
                       SELECT d.id FROM fin.ar_document d
                        WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL
                          AND NOT EXISTS (SELECT 1 FROM platform.company_configuration c
                                           WHERE c.tenant_id = d.tenant_id AND c.company_id = d.company_id
                                             AND c.recorded_to IS NULL AND c.functional_currency = d.currency
                                             AND c.effective_from <= d.document_date
                                             AND (c.effective_to IS NULL OR d.document_date < c.effective_to))
                       UNION ALL
                       SELECT d.id FROM fin.ap_document d
                        WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL
                          AND NOT EXISTS (SELECT 1 FROM platform.company_configuration c
                                           WHERE c.tenant_id = d.tenant_id AND c.company_id = d.company_id
                                             AND c.recorded_to IS NULL AND c.functional_currency = d.currency
                                             AND c.effective_from <= d.document_date
                                             AND (c.effective_to IS NULL OR d.document_date < c.effective_to))
                   ) scoped_without_currency) AS scoped_documents_missing_effective_currency,
                   (SELECT count(*) FROM prc.purchase_order po WHERE po.tenant_id = t.id) AS purchase_order_count,
                   (SELECT count(*) FROM prc.purchase_order po
                     WHERE po.tenant_id = t.id AND po.company_id IS NOT NULL) AS company_purchase_order_count,
                   (SELECT count(*) FROM prc.purchase_order po
                     WHERE po.tenant_id = t.id AND po.company_id IS NULL) AS legacy_purchase_order_count,
                   (SELECT count(*) FROM prc.purchase_order_line pol
                      JOIN prc.purchase_order po ON po.tenant_id = pol.tenant_id AND po.id = pol.order_id
                      LEFT JOIN fin.account a ON a.tenant_id = pol.tenant_id AND a.id = pol.account_id
                     WHERE pol.tenant_id = t.id AND (a.id IS NULL OR a.company_id IS DISTINCT FROM po.company_id))
                       AS purchase_order_line_account_scope_mismatch_count,
                   (SELECT count(*) FROM prc.invoice_match m WHERE m.tenant_id = t.id) AS invoice_match_count,
                   (SELECT count(*) FROM prc.invoice_match m
                      JOIN prc.purchase_order_line pol ON pol.tenant_id = m.tenant_id AND pol.id = m.order_line_id
                      JOIN prc.purchase_order po ON po.tenant_id = pol.tenant_id AND po.id = pol.order_id
                      JOIN fin.ap_document d ON d.tenant_id = m.tenant_id AND d.id = m.document_id
                     WHERE m.tenant_id = t.id AND po.company_id IS NOT NULL
                       AND po.company_id = d.company_id) AS company_invoice_match_count,
                   (SELECT count(*) FROM prc.invoice_match m
                      JOIN prc.purchase_order_line pol ON pol.tenant_id = m.tenant_id AND pol.id = m.order_line_id
                      JOIN prc.purchase_order po ON po.tenant_id = pol.tenant_id AND po.id = pol.order_id
                      JOIN fin.ap_document d ON d.tenant_id = m.tenant_id AND d.id = m.document_id
                     WHERE m.tenant_id = t.id AND po.company_id IS NULL AND d.company_id IS NULL)
                       AS legacy_invoice_match_count,
                   (SELECT count(*) FROM prc.invoice_match m
                      LEFT JOIN prc.purchase_order_line pol ON pol.tenant_id = m.tenant_id AND pol.id = m.order_line_id
                      LEFT JOIN prc.purchase_order po ON po.tenant_id = pol.tenant_id AND po.id = pol.order_id
                      LEFT JOIN fin.ap_document d ON d.tenant_id = m.tenant_id AND d.id = m.document_id
                     WHERE m.tenant_id = t.id
                       AND (po.id IS NULL OR d.id IS NULL OR po.company_id IS DISTINCT FROM d.company_id))
                       AS invoice_match_scope_mismatch_count,
                   (SELECT count(*) FROM prc.goods_receipt r WHERE r.tenant_id = t.id) AS goods_receipt_count,
                   (SELECT count(*) FROM prc.goods_receipt r
                      WHERE r.tenant_id = t.id AND r.company_id IS NOT NULL) AS company_goods_receipt_count,
                   (SELECT count(*) FROM prc.goods_receipt r
                      WHERE r.tenant_id = t.id AND r.company_id IS NULL) AS legacy_goods_receipt_count,
                   (SELECT count(*) FROM prc.goods_receipt r
                      JOIN prc.purchase_order po ON po.tenant_id = r.tenant_id AND po.id = r.order_id
                     WHERE r.tenant_id = t.id AND r.company_id IS DISTINCT FROM po.company_id)
                       AS receipt_scope_mismatch_count,
                   (SELECT count(*) FROM prc.goods_receipt_line rl WHERE rl.tenant_id = t.id)
                       AS goods_receipt_line_count,
                   (SELECT count(*) FROM prc.goods_receipt_line rl
                      WHERE rl.tenant_id = t.id AND rl.company_id IS NOT NULL) AS company_receipt_line_count,
                   (SELECT count(*) FROM prc.goods_receipt_line rl
                      WHERE rl.tenant_id = t.id AND rl.company_id IS NULL) AS legacy_receipt_line_count,
                   (SELECT count(*) FROM prc.goods_receipt_line rl
                      JOIN prc.goods_receipt r ON r.tenant_id = rl.tenant_id AND r.id = rl.receipt_id
                      JOIN prc.purchase_order po ON po.tenant_id = r.tenant_id AND po.id = r.order_id
                     WHERE rl.tenant_id = t.id
                       AND (rl.company_id IS DISTINCT FROM r.company_id
                            OR r.company_id IS DISTINCT FROM po.company_id))
                       AS receipt_line_scope_mismatch_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w WHERE w.tenant_id = t.id)
                       AS gr_ir_write_off_restore_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.company_id IS NOT NULL)
                       AS company_gr_ir_write_off_restore_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.company_id IS NULL)
                       AS legacy_gr_ir_write_off_restore_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.kind = 'WRITE_OFF') AS gr_ir_write_off_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.kind = 'WRITE_OFF' AND w.company_id IS NOT NULL)
                       AS company_gr_ir_write_off_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.kind = 'WRITE_OFF' AND w.company_id IS NULL)
                       AS legacy_gr_ir_write_off_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.kind = 'RESTORE') AS gr_ir_restore_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.kind = 'RESTORE' AND w.company_id IS NOT NULL)
                       AS company_gr_ir_restore_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      WHERE w.tenant_id = t.id AND w.kind = 'RESTORE' AND w.company_id IS NULL)
                       AS legacy_gr_ir_restore_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off w
                      JOIN prc.purchase_order_line ol ON ol.tenant_id = w.tenant_id AND ol.id = w.order_line_id
                      JOIN prc.purchase_order po ON po.tenant_id = ol.tenant_id AND po.id = ol.order_id
                     WHERE w.tenant_id = t.id AND w.company_id IS DISTINCT FROM po.company_id)
                       AS gr_ir_release_scope_mismatch_count,
                   (SELECT count(*) FROM prc.gr_ir_write_off r
                      LEFT JOIN prc.gr_ir_write_off target ON target.id = r.restores_id
                     WHERE r.tenant_id = t.id AND r.kind = 'RESTORE'
                       AND (target.id IS NULL OR target.tenant_id IS DISTINCT FROM r.tenant_id
                            OR target.kind IS DISTINCT FROM 'WRITE_OFF'
                            OR target.order_line_id IS DISTINCT FROM r.order_line_id
                            OR target.company_id IS DISTINCT FROM r.company_id))
                       AS gr_ir_restore_parent_mismatch_count,
                   (SELECT count(*) FROM prc.gr_ir_catch_up c WHERE c.tenant_id = t.id) AS gr_ir_catch_up_count,
                   (SELECT count(*) FROM prc.gr_ir_catch_up c
                      WHERE c.tenant_id = t.id AND c.company_id IS NOT NULL) AS company_gr_ir_catch_up_count,
                   (SELECT count(*) FROM prc.gr_ir_catch_up c
                      WHERE c.tenant_id = t.id AND c.company_id IS NULL) AS legacy_gr_ir_catch_up_count,
                   (SELECT count(*) FROM prc.gr_ir_catch_up c
                      JOIN prc.purchase_order_line ol ON ol.tenant_id = c.tenant_id AND ol.id = c.order_line_id
                      JOIN prc.purchase_order po ON po.tenant_id = ol.tenant_id AND po.id = ol.order_id
                     WHERE c.tenant_id = t.id AND c.company_id IS DISTINCT FROM po.company_id)
                       AS gr_ir_catch_up_scope_mismatch_count,
                   (SELECT count(*) FROM prc.company_control_account c WHERE c.tenant_id = t.id)
                       AS company_gr_ir_control_count,
                   (SELECT count(*) FROM prc.company_control_account c
                      JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
                      WHERE c.tenant_id = t.id AND a.company_id IS DISTINCT FROM c.company_id)
                       AS company_gr_ir_control_scope_mismatch_count,
                   (SELECT count(*) FROM prc.company_control_account c
                      LEFT JOIN platform.organisation_unit u ON u.tenant_id = c.tenant_id AND u.id = c.company_id
                      WHERE c.tenant_id = t.id AND u.unit_type IS DISTINCT FROM 'COMPANY')
                       AS company_gr_ir_control_company_type_mismatch_count,
                   (SELECT count(*) FROM fin.ar_control c WHERE c.tenant_id = t.id) AS ar_control_row_count,
                   (SELECT count(*) FROM fin.ar_control c
                      JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
                     WHERE c.tenant_id = t.id AND a.company_id IS NOT NULL) AS ar_control_accounts_company_owned,
                   (SELECT count(*) FROM fin.company_ar_control c WHERE c.tenant_id = t.id)
                       AS company_control_row_count,
                   (SELECT count(*) FROM fin.company_ar_control c
                      LEFT JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
                      LEFT JOIN platform.organisation_unit u ON u.tenant_id = c.tenant_id AND u.id = c.company_id
                     WHERE c.tenant_id = t.id
                       AND (a.id IS NULL OR a.company_id IS DISTINCT FROM c.company_id
                            OR u.unit_type IS DISTINCT FROM 'COMPANY'))
                       AS company_ar_ap_control_scope_mismatch_count,
                   (SELECT count(*) FROM platform.organisation_unit u
                     WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
                       AND NOT EXISTS (
                           SELECT 1 FROM platform.company_configuration c
                            WHERE c.tenant_id = u.tenant_id AND c.company_id = u.id
                              AND c.recorded_to IS NULL AND c.functional_currency IS NOT NULL
                              AND c.effective_from <= CURRENT_DATE
                              AND (c.effective_to IS NULL OR CURRENT_DATE < c.effective_to)
                       )) AS companies_missing_effective_currency,
                   (SELECT count(*) FROM platform.organisation_unit u
                     WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
                       AND (NOT EXISTS (SELECT 1 FROM fin.company_ar_control c
                                         WHERE c.tenant_id = u.tenant_id AND c.company_id = u.id
                                           AND c.party_type = 'CUSTOMER')
                         OR NOT EXISTS (SELECT 1 FROM fin.company_ar_control c
                                         WHERE c.tenant_id = u.tenant_id AND c.company_id = u.id
                                           AND c.party_type = 'SUPPLIER')))
                       AS companies_missing_customer_or_supplier_control,
                   (SELECT count(*) FROM fin.ar_aging ag WHERE ag.tenant_id = t.id) AS aging_configuration_row_count,
                   (SELECT count(DISTINCT unbalanced.id) FROM (
                       SELECT e.id
                         FROM fin.journal_entry e
                         JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
                        WHERE e.tenant_id = t.id AND e.status = 'POSTED'
                        GROUP BY e.id
                       HAVING sum(l.base_debit) <> sum(l.base_credit)
                       UNION ALL
                       SELECT e.id
                         FROM fin.journal_entry e
                         JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
                        WHERE e.tenant_id = t.id AND e.status = 'POSTED'
                        GROUP BY e.id, l.currency
                       HAVING sum(l.base_debit) <> sum(l.base_credit)
                   ) unbalanced) AS posted_unbalanced_entry_count
              FROM platform.tenant t
              LEFT JOIN platform.tenant_setting currency
                ON currency.tenant_id = t.id AND currency.key = 'currency'
              LEFT JOIN platform.tenant_setting fiscal
                ON fiscal.tenant_id = t.id AND fiscal.key = 'fiscal_year_variant'
             ORDER BY t.slug, t.id
            """
        )
    )
    return [TenantFacts(**dict(row._mapping)) for row in result]


def build_report(rows: list[TenantFacts]) -> dict[str, Any]:
    return {
        "report": "E48 legacy company ownership preflight",
        "generated_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "schema_requirement": "numeric Alembic revision 0044 or later (company_period_close)",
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
            "Aging bucket edges remain tenant-level; control accounts and functional currency now support company scope.",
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
