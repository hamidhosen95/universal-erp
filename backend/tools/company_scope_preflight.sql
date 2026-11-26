-- One SELECT keeps all tenant inventory counts on a single PostgreSQL statement snapshot.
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
       (SELECT count(*) FROM platform.company_configuration c
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = c.tenant_id AND u.id = c.company_id
         WHERE c.tenant_id = t.id AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS company_configuration_non_company_target_count,
       (SELECT count(*) FROM platform.company_confirmation cf
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = cf.tenant_id AND u.id = cf.company_id
          LEFT JOIN platform.company_configuration c
            ON c.tenant_id = cf.tenant_id AND c.id = cf.configuration_id
         WHERE cf.tenant_id = t.id
           AND (u.unit_type IS DISTINCT FROM 'COMPANY' OR c.id IS NULL
                OR c.company_id IS DISTINCT FROM cf.company_id))
           AS company_confirmation_scope_mismatch_count,
       (SELECT count(*) FROM platform.company_confirmation cf
          LEFT JOIN platform.app_user confirmer ON confirmer.id = cf.confirmed_by
         WHERE cf.tenant_id = t.id
           AND (confirmer.id IS NULL OR confirmer.tenant_id IS DISTINCT FROM cf.tenant_id
                OR confirmer.actor_type IS DISTINCT FROM 'HUMAN'))
           AS company_confirmation_invalid_actor_count,
       (SELECT count(*) FROM platform.company_confirmation cf
          JOIN platform.organisation_unit u
            ON u.tenant_id = cf.tenant_id AND u.id = cf.company_id
         WHERE cf.tenant_id = t.id AND u.unit_type = 'COMPANY'
           AND cf.account_set_fingerprint IS DISTINCT FROM md5(coalesce((
               SELECT string_agg(a.id::text, ',' ORDER BY a.id)
                 FROM fin.account a
                WHERE a.tenant_id = cf.tenant_id AND a.company_id = cf.company_id
           ), '')))
           AS stale_company_confirmation_count,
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
       (SELECT count(*) FROM platform.organisation_unit u
          JOIN LATERAL (
              SELECT c.legal_name, c.jurisdiction_code, c.functional_currency,
                     c.fiscal_calendar_variant, c.tax_registration_set,
                     c.sealing_dates, c.lock_dates
                FROM platform.company_configuration c
               WHERE c.tenant_id = u.tenant_id AND c.company_id = u.id
                 AND c.recorded_to IS NULL AND c.effective_from <= CURRENT_DATE
                 AND (c.effective_to IS NULL OR CURRENT_DATE < c.effective_to)
               ORDER BY c.effective_from DESC
               LIMIT 1
          ) current_config ON true
         WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
           AND (nullif(btrim(current_config.legal_name), '') IS NULL
             OR nullif(btrim(current_config.jurisdiction_code), '') IS NULL
             OR current_config.functional_currency IS NULL
             OR current_config.fiscal_calendar_variant IS NULL
             OR current_config.tax_registration_set IS NULL
             OR current_config.sealing_dates IS NULL
             OR current_config.lock_dates IS NULL))
           AS companies_with_incomplete_current_configuration_count,
       (SELECT count(*) FROM platform.organisation_unit u
         WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
           AND NOT EXISTS (
               SELECT 1 FROM platform.organisation_unit_version v
                WHERE v.tenant_id = u.tenant_id AND v.unit_id = u.id
                  AND v.recorded_to IS NULL AND v.effective_from <= CURRENT_DATE
                  AND (v.effective_to IS NULL OR CURRENT_DATE < v.effective_to)
           )) AS companies_missing_current_hierarchy_version_count,
       (SELECT count(*) FROM platform.organisation_unit u
          JOIN platform.organisation_unit_version v
            ON v.tenant_id = u.tenant_id AND v.unit_id = u.id
          LEFT JOIN platform.organisation_unit p
            ON p.tenant_id = v.tenant_id AND p.id = v.parent_unit_id
         WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
           AND v.recorded_to IS NULL AND v.effective_from <= CURRENT_DATE
           AND (v.effective_to IS NULL OR CURRENT_DATE < v.effective_to)
           AND (v.parent_unit_id IS NULL OR p.unit_type IS DISTINCT FROM 'LEGAL_ENTITY'
             OR NOT EXISTS (
                 SELECT 1 FROM platform.organisation_unit_version pv
                  WHERE pv.tenant_id = p.tenant_id AND pv.unit_id = p.id
                    AND pv.recorded_to IS NULL AND pv.effective_from <= CURRENT_DATE
                    AND (pv.effective_to IS NULL OR CURRENT_DATE < pv.effective_to)
             ))) AS companies_with_current_parent_scope_mismatch_count,
       (SELECT count(*) FROM fin.account a WHERE a.tenant_id = t.id) AS account_count,
       (SELECT count(DISTINCT a.id) FROM fin.account a
          JOIN fin.journal_line l ON l.tenant_id = a.tenant_id AND l.account_id = a.id
         WHERE a.tenant_id = t.id) AS accounts_with_ledger_history,
       (SELECT count(DISTINCT a.id) FROM fin.account a
          JOIN fin.journal_line l ON l.tenant_id = a.tenant_id AND l.account_id = a.id
         WHERE a.tenant_id = t.id AND a.company_id IS NOT NULL)
           AS company_owned_accounts_with_ledger_history_count,
       (SELECT count(*) FROM fin.account a
         WHERE a.tenant_id = t.id AND a.company_id IS NOT NULL) AS already_owned_account_count,
       (SELECT count(*) FROM fin.account a
         WHERE a.tenant_id = t.id AND a.company_id IS NULL) AS legacy_account_count,
       (SELECT count(*) FROM fin.account a
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = a.tenant_id AND u.id = a.company_id
         WHERE a.tenant_id = t.id AND a.company_id IS NOT NULL
           AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS company_account_owner_type_mismatch_count,
       (SELECT count(*) FROM fin.account a
          LEFT JOIN fin.account p ON p.tenant_id = a.tenant_id AND p.id = a.parent_id
         WHERE a.tenant_id = t.id AND a.parent_id IS NOT NULL
           AND (p.id IS NULL OR p.company_id IS DISTINCT FROM a.company_id))
           AS account_parent_company_scope_mismatch_count,
       (SELECT count(*) FROM platform.organisation_unit u
          CROSS JOIN LATERAL fin.verify_account_company_rollup(t.id, u.id, CURRENT_DATE) mismatch
         WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY')
         + (SELECT count(*) FROM fin.account_company_rollup r
             LEFT JOIN fin.account a ON a.tenant_id = r.tenant_id AND a.id = r.account_id
             LEFT JOIN platform.organisation_unit u ON u.tenant_id = r.tenant_id AND u.id = r.company_id
            WHERE r.tenant_id = t.id
              AND (a.id IS NULL OR a.company_id IS DISTINCT FROM r.company_id
                   OR u.unit_type IS DISTINCT FROM 'COMPANY'))
           AS company_account_rollup_mismatch_count,
       (SELECT count(*) FROM fin.journal_entry e WHERE e.tenant_id = t.id) AS journal_entry_count,
       (SELECT count(*) FROM fin.journal_entry e
         WHERE e.tenant_id = t.id AND e.status = 'POSTED') AS posted_entry_count,
       (SELECT count(*) FROM fin.journal_entry e
         WHERE e.tenant_id = t.id AND e.company_id IS NOT NULL) AS already_scoped_entry_count,
       (SELECT count(*) FROM fin.journal_entry e
         WHERE e.tenant_id = t.id AND e.company_id IS NULL) AS legacy_journal_entry_count,
       (SELECT count(*) FROM fin.journal_entry e
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = e.tenant_id AND u.id = e.company_id
         WHERE e.tenant_id = t.id AND e.company_id IS NOT NULL
           AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS journal_entry_non_company_owner_count,
       (SELECT count(*) FROM fin.journal_line l WHERE l.tenant_id = t.id) AS journal_line_count,
       (SELECT count(*) FROM fin.journal_line l
          LEFT JOIN fin.journal_entry e ON e.tenant_id = l.tenant_id AND e.id = l.entry_id
         WHERE l.tenant_id = t.id AND e.id IS NULL)
           AS journal_line_missing_tenant_entry_count,
       (SELECT count(*) FROM fin.journal_line l
          LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
         WHERE l.tenant_id = t.id AND a.id IS NULL)
           AS journal_line_missing_tenant_account_count,
       (SELECT count(*) FROM fin.journal_line l
          LEFT JOIN fin.journal_entry e ON e.tenant_id = l.tenant_id AND e.id = l.entry_id
          LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
         WHERE l.tenant_id = t.id
           AND (e.id IS NULL OR a.id IS NULL
             OR ((e.company_id IS NOT NULL OR a.company_id IS NOT NULL)
               AND a.company_id IS DISTINCT FROM e.company_id)))
           AS journal_line_account_scope_mismatch_count,
       (SELECT count(*) FROM fin.journal_entry e
          LEFT JOIN fin.fiscal_period p ON p.tenant_id = e.tenant_id AND p.id = e.period_id
         WHERE e.tenant_id = t.id AND p.id IS NULL)
           AS journal_entry_missing_tenant_period_count,
       (SELECT count(*) FROM fin.journal_entry e
          LEFT JOIN fin.fiscal_period p ON p.tenant_id = e.tenant_id AND p.id = e.period_id
         WHERE e.tenant_id = t.id
           AND (p.id IS NULL OR p.company_id IS DISTINCT FROM e.company_id))
           AS journal_period_scope_mismatch_count,
       (SELECT count(*) FROM fin.fiscal_period p WHERE p.tenant_id = t.id) AS fiscal_period_count,
       (SELECT count(*) FROM fin.fiscal_period p
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL) AS company_fiscal_period_count,
       (SELECT count(*) FROM fin.fiscal_period p
         WHERE p.tenant_id = t.id AND p.company_id IS NULL) AS legacy_tenant_fiscal_period_count,
       (SELECT count(*) FROM fin.fiscal_period p
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = p.tenant_id AND u.id = p.company_id
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL
           AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS company_fiscal_period_non_company_owner_count,
       (SELECT count(*) FROM fin.fiscal_period p
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL AND p.status = 'CLOSED')
           AS company_closed_period_count,
       (SELECT count(*) FROM fin.close_run r
          LEFT JOIN fin.fiscal_period p ON p.tenant_id = r.tenant_id AND p.id = r.period_id
         WHERE r.tenant_id = t.id AND p.id IS NULL)
           AS close_run_missing_tenant_period_count,
       (SELECT count(*) FROM fin.close_step s
          LEFT JOIN fin.close_run r ON r.tenant_id = s.tenant_id AND r.id = s.run_id
         WHERE s.tenant_id = t.id AND r.id IS NULL)
           AS close_step_missing_tenant_run_count,
       (SELECT count(*) FROM fin.fiscal_period p
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL AND p.status = 'CLOSED'
           AND NOT EXISTS (SELECT 1 FROM fin.close_run r
                            WHERE r.tenant_id = p.tenant_id AND r.period_id = p.id
                              AND r.status = 'CLOSED'))
           AS company_closed_periods_missing_close_run_count,
       (SELECT count(*) FROM fin.fiscal_period p
          JOIN fin.close_run r ON r.tenant_id = p.tenant_id AND r.period_id = p.id
                               AND r.status = 'CLOSED'
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL AND p.status = 'CLOSED'
           AND (SELECT count(*) FROM (VALUES
                   ('PERIOD_OPEN'), ('NO_DRAFT_ENTRIES'), ('ALL_BALANCES_MAPPED'),
                   ('LEDGER_BALANCED'), ('GRIR_RECONCILED'), ('AR_RECONCILED'),
                   ('AP_RECONCILED'), ('RESULT_TRANSFERRED')) expected(code)
                  JOIN fin.close_step s ON s.tenant_id = r.tenant_id AND s.run_id = r.id
                                           AND s.code = expected.code
                 WHERE s.status IN ('PASSED', 'SKIPPED')) <> 8)
           AS company_closed_periods_with_incomplete_close_steps_count,
       (SELECT count(*) FROM fin.fiscal_period p
          JOIN LATERAL (
              SELECT c.functional_currency
                FROM platform.company_configuration c
               WHERE c.tenant_id = p.tenant_id AND c.company_id = p.company_id
                 AND c.recorded_to IS NULL AND c.effective_from <= p.ends_on
                 AND (c.effective_to IS NULL OR p.ends_on < c.effective_to)
               ORDER BY c.effective_from DESC LIMIT 1
          ) cfg ON true
          JOIN LATERAL (
              SELECT pol.threshold_amount, pol.currency
                FROM platform.approval_policy pol
               WHERE pol.tenant_id = p.tenant_id AND pol.company_id = p.company_id
                 AND pol.action_kind = 'PERIOD_CLOSE' AND pol.currency = cfg.functional_currency
                 AND pol.is_active AND pol.effective_from <= p.ends_on
               ORDER BY pol.effective_from DESC LIMIT 1
          ) close_policy ON true
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL AND p.status = 'CLOSED'
           AND close_policy.threshold_amount <= 0
           AND NOT EXISTS (
               SELECT 1 FROM platform.approval_request r
                WHERE r.tenant_id = p.tenant_id AND r.company_id = p.company_id
                  AND r.action_kind = 'PERIOD_CLOSE' AND r.subject_table = 'fin.fiscal_period'
                  AND r.subject_id = p.id AND r.status = 'APPROVED'
                  AND r.amount = 0 AND r.currency = cfg.functional_currency
           )) AS company_closed_periods_missing_approved_close_request_count,
       (SELECT count(*) FROM fin.ar_document d WHERE d.tenant_id = t.id) AS ar_document_count,
       (SELECT count(*) FROM fin.ap_document d WHERE d.tenant_id = t.id) AS ap_document_count,
       (SELECT count(*) FROM fin.ar_document d
         WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL) AS scoped_ar_document_count,
       (SELECT count(*) FROM fin.ar_document d
         WHERE d.tenant_id = t.id AND d.company_id IS NULL) AS legacy_ar_document_count,
       (SELECT count(*) FROM fin.ap_document d
         WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL) AS scoped_ap_document_count,
       (SELECT count(*) FROM fin.ap_document d
         WHERE d.tenant_id = t.id AND d.company_id IS NULL) AS legacy_ap_document_count,
       (SELECT count(*) FROM (
           SELECT d.id FROM fin.ar_document d
            LEFT JOIN platform.organisation_unit u
              ON u.tenant_id = d.tenant_id AND u.id = d.company_id
           WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL
             AND u.unit_type IS DISTINCT FROM 'COMPANY'
           UNION ALL
           SELECT d.id FROM fin.ap_document d
            LEFT JOIN platform.organisation_unit u
              ON u.tenant_id = d.tenant_id AND u.id = d.company_id
           WHERE d.tenant_id = t.id AND d.company_id IS NOT NULL
             AND u.unit_type IS DISTINCT FROM 'COMPANY'
       ) invalid_ar_ap_owners) AS ar_ap_document_non_company_owner_count,
       (SELECT count(*) FROM (
           SELECT d.id FROM fin.ar_document d
            LEFT JOIN fin.journal_entry e ON e.tenant_id = d.tenant_id AND e.id = d.entry_id
           WHERE d.tenant_id = t.id AND d.entry_id IS NOT NULL AND e.id IS NULL
           UNION ALL
           SELECT d.id FROM fin.ap_document d
            LEFT JOIN fin.journal_entry e ON e.tenant_id = d.tenant_id AND e.id = d.entry_id
           WHERE d.tenant_id = t.id AND d.entry_id IS NOT NULL AND e.id IS NULL
       ) missing_tenant_journals) AS ar_ap_document_missing_tenant_journal_count,
       (SELECT count(*) FROM (
           SELECT d.id FROM fin.ar_document d
            LEFT JOIN fin.journal_entry e ON e.tenant_id = d.tenant_id AND e.id = d.entry_id
           WHERE d.tenant_id = t.id AND d.entry_id IS NOT NULL
             AND (d.company_id IS NOT NULL OR e.company_id IS NOT NULL)
             AND (e.id IS NULL OR d.company_id IS DISTINCT FROM e.company_id)
           UNION ALL
           SELECT d.id FROM fin.ap_document d
            LEFT JOIN fin.journal_entry e ON e.tenant_id = d.tenant_id AND e.id = d.entry_id
           WHERE d.tenant_id = t.id AND d.entry_id IS NOT NULL
             AND (d.company_id IS NOT NULL OR e.company_id IS NOT NULL)
             AND (e.id IS NULL OR d.company_id IS DISTINCT FROM e.company_id)
       ) ar_ap_document_journal_mismatch) AS ar_ap_document_journal_scope_mismatch_count,
       (SELECT count(*) FROM (
           SELECT d.id FROM fin.ar_document d
            LEFT JOIN fin.account c ON c.tenant_id = d.tenant_id AND c.id = d.control_account_id
            LEFT JOIN fin.account x ON x.tenant_id = d.tenant_id AND x.id = d.tax_account_id
           WHERE d.tenant_id = t.id AND (
               c.id IS NULL
               OR (d.company_id IS NOT NULL OR c.company_id IS NOT NULL)
                  AND c.company_id IS DISTINCT FROM d.company_id
               OR d.tax_account_id IS NOT NULL AND (x.id IS NULL
                  OR ((d.company_id IS NOT NULL OR x.company_id IS NOT NULL)
                      AND x.company_id IS DISTINCT FROM d.company_id)))
           UNION ALL
           SELECT d.id FROM fin.ap_document d
            LEFT JOIN fin.account c ON c.tenant_id = d.tenant_id AND c.id = d.control_account_id
            LEFT JOIN fin.account x ON x.tenant_id = d.tenant_id AND x.id = d.tax_account_id
           WHERE d.tenant_id = t.id AND (
               c.id IS NULL
               OR (d.company_id IS NOT NULL OR c.company_id IS NOT NULL)
                  AND c.company_id IS DISTINCT FROM d.company_id
               OR d.tax_account_id IS NOT NULL AND (x.id IS NULL
                  OR ((d.company_id IS NOT NULL OR x.company_id IS NOT NULL)
                      AND x.company_id IS DISTINCT FROM d.company_id)))
       ) ar_ap_document_account_mismatch) AS ar_ap_document_account_scope_mismatch_count,
       (SELECT count(*) FROM fin.ar_allocation a WHERE a.tenant_id = t.id)
         + (SELECT count(*) FROM fin.ap_allocation a WHERE a.tenant_id = t.id)
           AS ar_ap_allocation_count,
       (SELECT count(*) FROM fin.ar_allocation a
          LEFT JOIN fin.ar_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
         WHERE a.tenant_id = t.id AND d.id IS NULL)
         + (SELECT count(*) FROM fin.ap_allocation a
          LEFT JOIN fin.ap_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
         WHERE a.tenant_id = t.id AND d.id IS NULL)
           AS orphaned_ar_ap_allocation_count,
       (SELECT count(*) FROM fin.ar_allocation a
          LEFT JOIN fin.ar_document s ON s.tenant_id = a.tenant_id AND s.id = a.source_document_id
          LEFT JOIN fin.journal_entry e ON e.tenant_id = a.tenant_id AND e.id = a.entry_id
         WHERE a.tenant_id = t.id
           AND ((a.kind = 'CREDIT_NOTE' AND s.id IS NULL)
                OR (a.entry_id IS NOT NULL AND e.id IS NULL)))
         + (SELECT count(*) FROM fin.ap_allocation a
          LEFT JOIN fin.ap_document s ON s.tenant_id = a.tenant_id AND s.id = a.source_document_id
          LEFT JOIN fin.journal_entry e ON e.tenant_id = a.tenant_id AND e.id = a.entry_id
         WHERE a.tenant_id = t.id
           AND ((a.kind = 'CREDIT_NOTE' AND s.id IS NULL)
                OR (a.entry_id IS NOT NULL AND e.id IS NULL)))
           AS ar_ap_allocation_missing_source_or_journal_count,
       (SELECT count(*) FROM fin.ar_allocation a
          JOIN fin.ar_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
         WHERE a.tenant_id = t.id AND d.company_id IS NOT NULL)
         + (SELECT count(*) FROM fin.ap_allocation a
          JOIN fin.ap_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
         WHERE a.tenant_id = t.id AND d.company_id IS NOT NULL)
           AS company_ar_ap_allocation_count,
       (SELECT count(*) FROM fin.ar_allocation a
          JOIN fin.ar_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
         WHERE a.tenant_id = t.id AND d.company_id IS NULL)
         + (SELECT count(*) FROM fin.ap_allocation a
          JOIN fin.ap_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
         WHERE a.tenant_id = t.id AND d.company_id IS NULL)
           AS legacy_ar_ap_allocation_count,
       (SELECT count(*) FROM (
           SELECT a.id FROM fin.ar_allocation a
            LEFT JOIN fin.ar_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
            LEFT JOIN fin.ar_document s ON s.tenant_id = a.tenant_id AND s.id = a.source_document_id
            LEFT JOIN fin.journal_entry e ON e.tenant_id = a.tenant_id AND e.id = a.entry_id
           WHERE a.tenant_id = t.id
             AND (d.id IS NULL
               OR (a.kind = 'CREDIT_NOTE' AND (s.id IS NULL OR s.company_id IS DISTINCT FROM d.company_id))
               OR (a.entry_id IS NOT NULL AND (e.id IS NULL OR e.company_id IS DISTINCT FROM d.company_id)))
           UNION ALL
           SELECT a.id FROM fin.ap_allocation a
            LEFT JOIN fin.ap_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
            LEFT JOIN fin.ap_document s ON s.tenant_id = a.tenant_id AND s.id = a.source_document_id
            LEFT JOIN fin.journal_entry e ON e.tenant_id = a.tenant_id AND e.id = a.entry_id
           WHERE a.tenant_id = t.id
             AND (d.id IS NULL
               OR (a.kind = 'CREDIT_NOTE' AND (s.id IS NULL OR s.company_id IS DISTINCT FROM d.company_id))
               OR (a.entry_id IS NOT NULL AND (e.id IS NULL OR e.company_id IS DISTINCT FROM d.company_id)))
       ) allocation_scope_mismatch) AS ar_ap_allocation_scope_mismatch_count,
       (SELECT count(*) FROM fin.ap_allocation a
          JOIN fin.ap_document d ON d.tenant_id = a.tenant_id AND d.id = a.document_id
          LEFT JOIN fin.account w ON w.tenant_id = a.tenant_id AND w.id = a.withholding_account_id
         WHERE a.tenant_id = t.id AND a.withholding_amount > 0
           AND (w.id IS NULL OR ((d.company_id IS NOT NULL OR w.company_id IS NOT NULL)
                                 AND w.company_id IS DISTINCT FROM d.company_id)))
           AS ap_withholding_account_scope_mismatch_count,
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
          LEFT JOIN fin.ar_document d ON d.tenant_id = l.tenant_id AND d.id = l.document_id
         WHERE l.tenant_id = t.id AND d.id IS NULL)
         + (SELECT count(*) FROM fin.ap_line l
          LEFT JOIN fin.ap_document d ON d.tenant_id = l.tenant_id AND d.id = l.document_id
         WHERE l.tenant_id = t.id AND d.id IS NULL)
           AS ar_ap_line_missing_tenant_document_count,
       (SELECT count(*) FROM fin.ar_line l
          LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
         WHERE l.tenant_id = t.id AND a.id IS NULL)
         + (SELECT count(*) FROM fin.ap_line l
          LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
         WHERE l.tenant_id = t.id AND a.id IS NULL)
           AS ar_ap_line_missing_tenant_account_count,
       (SELECT count(*) FROM fin.ar_line l
          LEFT JOIN fin.ar_document d ON d.tenant_id = l.tenant_id AND d.id = l.document_id
          LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
         WHERE l.tenant_id = t.id
           AND (d.id IS NULL OR a.id IS NULL
             OR ((d.company_id IS NOT NULL OR a.company_id IS NOT NULL)
               AND a.company_id IS DISTINCT FROM d.company_id)))
           AS ar_line_account_scope_mismatch_count,
       (SELECT count(*) FROM fin.ap_line l
          LEFT JOIN fin.ap_document d ON d.tenant_id = l.tenant_id AND d.id = l.document_id
          LEFT JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
         WHERE l.tenant_id = t.id
           AND (d.id IS NULL OR a.id IS NULL
             OR ((d.company_id IS NOT NULL OR a.company_id IS NOT NULL)
               AND a.company_id IS DISTINCT FROM d.company_id)))
           AS ap_line_account_scope_mismatch_count,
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
         WHERE po.tenant_id = t.id AND po.company_id IS NOT NULL
           AND po.status IN ('APPROVED', 'CLOSED')) AS company_purchase_order_past_draft_count,
       (SELECT count(*) FROM prc.purchase_order po
         WHERE po.tenant_id = t.id AND po.company_id IS NOT NULL AND po.status = 'APPROVED')
           AS company_purchase_order_approved_count,
       (SELECT count(*) FROM prc.purchase_order po
         WHERE po.tenant_id = t.id AND po.company_id IS NOT NULL AND po.status = 'CLOSED')
           AS company_purchase_order_closed_count,
       (SELECT count(*) FROM prc.purchase_order po
         WHERE po.tenant_id = t.id AND po.company_id IS NULL) AS legacy_purchase_order_count,
       (SELECT count(*) FROM prc.purchase_order_line pol
          LEFT JOIN prc.purchase_order po ON po.tenant_id = pol.tenant_id AND po.id = pol.order_id
          LEFT JOIN fin.account a ON a.tenant_id = pol.tenant_id AND a.id = pol.account_id
         WHERE pol.tenant_id = t.id
           AND (po.id IS NULL OR a.id IS NULL OR a.company_id IS DISTINCT FROM po.company_id))
           AS purchase_order_line_account_scope_mismatch_count,
       (SELECT count(*) FROM (
           SELECT po.id FROM prc.purchase_order po
            LEFT JOIN platform.organisation_unit u ON u.tenant_id = po.tenant_id AND u.id = po.company_id
           WHERE po.tenant_id = t.id AND po.company_id IS NOT NULL
             AND u.unit_type IS DISTINCT FROM 'COMPANY'
           UNION ALL
           SELECT r.id FROM prc.goods_receipt r
            LEFT JOIN platform.organisation_unit u ON u.tenant_id = r.tenant_id AND u.id = r.company_id
           WHERE r.tenant_id = t.id AND r.company_id IS NOT NULL
             AND u.unit_type IS DISTINCT FROM 'COMPANY'
           UNION ALL
           SELECT l.id FROM prc.goods_receipt_line l
            LEFT JOIN platform.organisation_unit u ON u.tenant_id = l.tenant_id AND u.id = l.company_id
           WHERE l.tenant_id = t.id AND l.company_id IS NOT NULL
             AND u.unit_type IS DISTINCT FROM 'COMPANY'
           UNION ALL
           SELECT w.id FROM prc.gr_ir_write_off w
            LEFT JOIN platform.organisation_unit u ON u.tenant_id = w.tenant_id AND u.id = w.company_id
           WHERE w.tenant_id = t.id AND w.company_id IS NOT NULL
             AND u.unit_type IS DISTINCT FROM 'COMPANY'
           UNION ALL
           SELECT c.id FROM prc.gr_ir_catch_up c
            LEFT JOIN platform.organisation_unit u ON u.tenant_id = c.tenant_id AND u.id = c.company_id
           WHERE c.tenant_id = t.id AND c.company_id IS NOT NULL
             AND u.unit_type IS DISTINCT FROM 'COMPANY'
       ) invalid_procurement_owners) AS procurement_non_company_owner_count,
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
         WHERE m.tenant_id = t.id AND (pol.id IS NULL OR po.id IS NULL OR d.id IS NULL))
           AS invoice_match_missing_parent_count,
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
          LEFT JOIN prc.purchase_order po ON po.tenant_id = r.tenant_id AND po.id = r.order_id
         WHERE r.tenant_id = t.id AND po.id IS NULL)
           AS goods_receipt_missing_tenant_order_count,
       (SELECT count(*) FROM prc.goods_receipt r
          LEFT JOIN prc.purchase_order po ON po.tenant_id = r.tenant_id AND po.id = r.order_id
         WHERE r.tenant_id = t.id
           AND (po.id IS NULL OR r.company_id IS DISTINCT FROM po.company_id))
           AS receipt_scope_mismatch_count,
       (SELECT count(*) FROM prc.goods_receipt_line rl WHERE rl.tenant_id = t.id)
           AS goods_receipt_line_count,
       (SELECT count(*) FROM prc.goods_receipt_line rl
          WHERE rl.tenant_id = t.id AND rl.company_id IS NOT NULL) AS company_receipt_line_count,
       (SELECT count(*) FROM prc.goods_receipt_line rl
          WHERE rl.tenant_id = t.id AND rl.company_id IS NULL) AS legacy_receipt_line_count,
       (SELECT count(*) FROM prc.goods_receipt_line rl
          LEFT JOIN prc.goods_receipt r ON r.tenant_id = rl.tenant_id AND r.id = rl.receipt_id
          LEFT JOIN prc.purchase_order po ON po.tenant_id = r.tenant_id AND po.id = r.order_id
         WHERE rl.tenant_id = t.id AND (r.id IS NULL OR po.id IS NULL))
           AS goods_receipt_line_missing_tenant_parent_count,
       (SELECT count(*) FROM prc.goods_receipt_line rl
          LEFT JOIN prc.goods_receipt r ON r.tenant_id = rl.tenant_id AND r.id = rl.receipt_id
          LEFT JOIN prc.purchase_order po ON po.tenant_id = r.tenant_id AND po.id = r.order_id
         WHERE rl.tenant_id = t.id
           AND (r.id IS NULL OR po.id IS NULL OR rl.company_id IS DISTINCT FROM r.company_id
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
          LEFT JOIN prc.purchase_order_line ol ON ol.tenant_id = w.tenant_id AND ol.id = w.order_line_id
          LEFT JOIN prc.purchase_order po ON po.tenant_id = ol.tenant_id AND po.id = ol.order_id
         WHERE w.tenant_id = t.id AND (ol.id IS NULL OR po.id IS NULL))
           AS gr_ir_release_missing_tenant_parent_count,
       (SELECT count(*) FROM prc.gr_ir_write_off w
          LEFT JOIN prc.purchase_order_line ol ON ol.tenant_id = w.tenant_id AND ol.id = w.order_line_id
          LEFT JOIN prc.purchase_order po ON po.tenant_id = ol.tenant_id AND po.id = ol.order_id
         WHERE w.tenant_id = t.id
           AND (ol.id IS NULL OR po.id IS NULL OR w.company_id IS DISTINCT FROM po.company_id))
           AS gr_ir_release_scope_mismatch_count,
       (SELECT count(*) FROM prc.gr_ir_write_off r
          LEFT JOIN prc.gr_ir_write_off target
            ON target.tenant_id = r.tenant_id AND target.id = r.restores_id
         WHERE r.tenant_id = t.id AND r.kind = 'RESTORE' AND target.id IS NULL)
           AS gr_ir_restore_missing_tenant_target_count,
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
          LEFT JOIN prc.purchase_order_line ol ON ol.tenant_id = c.tenant_id AND ol.id = c.order_line_id
          LEFT JOIN prc.purchase_order po ON po.tenant_id = ol.tenant_id AND po.id = ol.order_id
         WHERE c.tenant_id = t.id AND (ol.id IS NULL OR po.id IS NULL))
           AS gr_ir_catch_up_missing_tenant_parent_count,
       (SELECT count(*) FROM prc.gr_ir_catch_up c
          LEFT JOIN prc.purchase_order_line ol ON ol.tenant_id = c.tenant_id AND ol.id = c.order_line_id
          LEFT JOIN prc.purchase_order po ON po.tenant_id = ol.tenant_id AND po.id = ol.order_id
         WHERE c.tenant_id = t.id
           AND (ol.id IS NULL OR po.id IS NULL OR c.company_id IS DISTINCT FROM po.company_id))
           AS gr_ir_catch_up_scope_mismatch_count,
       (SELECT count(*) FROM prc.company_control_account c WHERE c.tenant_id = t.id)
           AS company_gr_ir_control_count,
       (SELECT count(*) FROM prc.company_control_account c
          LEFT JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
          WHERE c.tenant_id = t.id
            AND (a.id IS NULL OR a.company_id IS DISTINCT FROM c.company_id))
           AS company_gr_ir_control_scope_mismatch_count,
       (SELECT count(*) FROM prc.company_control_account c
          LEFT JOIN platform.organisation_unit u ON u.tenant_id = c.tenant_id AND u.id = c.company_id
          WHERE c.tenant_id = t.id AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS company_gr_ir_control_company_type_mismatch_count,
       (SELECT count(*) FROM prc.control_account c WHERE c.tenant_id = t.id)
           AS tenant_gr_ir_control_count,
       (SELECT count(*) FROM prc.control_account c
          LEFT JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
         WHERE c.tenant_id = t.id AND a.company_id IS NOT NULL)
           AS tenant_gr_ir_control_accounts_company_owned,
       (SELECT count(*) FROM prc.control_account c
          LEFT JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
         WHERE c.tenant_id = t.id AND a.id IS NOT NULL AND a.company_id IS NULL)
           AS tenant_gr_ir_control_accounts_legacy,
       (SELECT count(*) FROM prc.control_account c
          LEFT JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
         WHERE c.tenant_id = t.id AND a.id IS NULL)
           AS tenant_gr_ir_control_missing_tenant_account_count,
       (SELECT count(*) FROM fin.ar_control c WHERE c.tenant_id = t.id) AS ar_control_row_count,
       (SELECT count(*) FROM fin.ar_control c
          JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
         WHERE c.tenant_id = t.id AND a.company_id IS NOT NULL) AS ar_control_accounts_company_owned,
       (SELECT count(*) FROM fin.ar_control c
          JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
         WHERE c.tenant_id = t.id AND a.company_id IS NULL) AS ar_control_accounts_legacy,
       (SELECT count(*) FROM fin.ar_control c
          LEFT JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
         WHERE c.tenant_id = t.id AND a.id IS NULL)
           AS ar_control_missing_tenant_account_count,
       (SELECT count(*) FROM fin.company_ar_control c WHERE c.tenant_id = t.id)
           AS company_control_row_count,
       (SELECT count(*) FROM fin.company_ar_control c
          LEFT JOIN fin.account a ON a.tenant_id = c.tenant_id AND a.id = c.account_id
          LEFT JOIN platform.organisation_unit u ON u.tenant_id = c.tenant_id AND u.id = c.company_id
         WHERE c.tenant_id = t.id
           AND (a.id IS NULL OR a.company_id IS DISTINCT FROM c.company_id
                OR u.unit_type IS DISTINCT FROM 'COMPANY'))
           AS company_ar_ap_control_scope_mismatch_count,
       (SELECT count(*) FROM platform.approval_policy p WHERE p.tenant_id = t.id)
           AS approval_policy_count,
       (SELECT count(*) FROM platform.approval_policy p
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL) AS company_approval_policy_count,
       (SELECT count(*) FROM platform.approval_policy p
         WHERE p.tenant_id = t.id AND p.company_id IS NULL) AS legacy_approval_policy_count,
       (SELECT count(*) FROM platform.approval_policy p
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = p.tenant_id AND u.id = p.company_id
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL
           AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS company_approval_policy_company_type_mismatch_count,
       (SELECT count(*) FROM platform.approval_policy p
          LEFT JOIN platform.permission perm ON perm.code = p.approver_permission
         WHERE p.tenant_id = t.id
           AND (perm.code IS NULL OR perm.human_only IS DISTINCT FROM true))
           AS approval_policy_invalid_permission_count,
       (SELECT count(*) FROM platform.approval_policy p
         WHERE p.tenant_id = t.id AND p.company_id IS NOT NULL
           AND p.action_kind = 'PURCHASE_ORDER')
           AS company_approval_policy_blocked_purchase_order_count,
       (SELECT count(*) FROM platform.approval_request r WHERE r.tenant_id = t.id)
           AS approval_request_count,
       (SELECT count(*) FROM platform.approval_request r
         WHERE r.tenant_id = t.id AND r.company_id IS NOT NULL) AS company_approval_request_count,
       (SELECT count(*) FROM platform.approval_request r
         WHERE r.tenant_id = t.id AND r.company_id IS NULL) AS legacy_approval_request_count,
       (SELECT count(*) FROM platform.approval_request r
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = r.tenant_id AND u.id = r.company_id
         WHERE r.tenant_id = t.id AND r.company_id IS NOT NULL
           AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS approval_request_non_company_owner_count,
       (SELECT count(*) FROM platform.approval_request r
          LEFT JOIN platform.app_user requester ON requester.id = r.requested_by
         WHERE r.tenant_id = t.id
           AND (requester.id IS NULL OR requester.tenant_id IS DISTINCT FROM r.tenant_id))
           AS approval_request_requester_tenant_mismatch_count,
       (SELECT count(*) FROM platform.approval_request r
          LEFT JOIN platform.app_user decider ON decider.id = r.decided_by
         WHERE r.tenant_id = t.id AND r.status IN ('APPROVED', 'REJECTED')
           AND (decider.id IS NULL OR decider.tenant_id IS DISTINCT FROM r.tenant_id
                OR decider.actor_type IS DISTINCT FROM 'HUMAN'))
           AS approval_request_decider_human_tenant_mismatch_count,
       (SELECT count(*) FROM platform.approval_request r
         WHERE r.tenant_id = t.id AND r.status IN ('APPROVED', 'REJECTED')
           AND r.decided_by = r.requested_by
           AND coalesce((
               SELECT p.requires_second_human FROM platform.approval_policy p
                WHERE p.tenant_id = r.tenant_id
                  AND p.company_id IS NOT DISTINCT FROM r.company_id
                  AND p.action_kind = r.action_kind AND p.currency = r.currency
                  AND p.is_active
                  AND p.effective_from <= (r.requested_at AT TIME ZONE 'UTC')::date
                ORDER BY p.effective_from DESC
                LIMIT 1
           ), true))
           AS approval_request_self_decision_with_second_human_required_count,
       (SELECT count(*) FROM platform.approval_request r
         WHERE r.tenant_id = t.id AND (
               ((r.status = 'REQUESTED') IS DISTINCT FROM
                (r.decided_by IS NULL AND r.decided_at IS NULL))
            OR (r.status = 'REJECTED' AND
                (r.decision_reason IS NULL OR length(btrim(r.decision_reason)) = 0))))
           AS approval_request_invalid_decision_evidence_count,
       (SELECT count(*) FROM platform.approval_request r
         WHERE r.tenant_id = t.id AND r.status = 'CANCELLED'
           AND r.decided_by IS DISTINCT FROM r.requested_by)
           AS approval_request_cancelled_by_non_requester_count,
       (SELECT count(*) FROM platform.approval_request r
          LEFT JOIN fin.ap_document ad
            ON r.subject_table = 'fin.ap_document' AND ad.tenant_id = r.tenant_id AND ad.id = r.subject_id
          LEFT JOIN fin.journal_entry je
            ON r.subject_table = 'fin.journal_entry' AND je.tenant_id = r.tenant_id AND je.id = r.subject_id
          LEFT JOIN fin.fiscal_period fp
            ON r.subject_table = 'fin.fiscal_period' AND fp.tenant_id = r.tenant_id AND fp.id = r.subject_id
          LEFT JOIN prc.purchase_order po
            ON r.subject_table = 'prc.purchase_order' AND po.tenant_id = r.tenant_id AND po.id = r.subject_id
         WHERE r.tenant_id = t.id AND (
               (r.subject_table = 'fin.ap_document' AND ad.id IS NULL)
            OR (r.subject_table = 'fin.journal_entry' AND je.id IS NULL)
            OR (r.subject_table = 'fin.fiscal_period' AND fp.id IS NULL)
            OR (r.subject_table = 'prc.purchase_order' AND po.id IS NULL)))
           AS approval_request_missing_tenant_subject_count,
       (SELECT count(*) FROM platform.approval_request r
         WHERE r.tenant_id = t.id
           AND (r.subject_table IS NULL OR r.subject_table NOT IN
                ('fin.ap_document', 'fin.journal_entry', 'fin.fiscal_period', 'prc.purchase_order')))
           AS approval_request_unrecognized_subject_count,
       (SELECT count(*) FROM platform.approval_request r
         WHERE r.tenant_id = t.id AND (
               (r.action_kind IN ('AP_PAYMENT', 'AP_BILL_POST') AND r.subject_table IS DISTINCT FROM 'fin.ap_document')
            OR (r.action_kind = 'JOURNAL_POST' AND r.subject_table IS DISTINCT FROM 'fin.journal_entry')
            OR (r.action_kind = 'PERIOD_CLOSE' AND r.subject_table IS DISTINCT FROM 'fin.fiscal_period')
            OR (r.action_kind = 'PURCHASE_ORDER' AND r.subject_table IS DISTINCT FROM 'prc.purchase_order')
            OR r.action_kind IS NULL
            OR r.action_kind NOT IN ('AP_PAYMENT', 'AP_BILL_POST', 'JOURNAL_POST', 'PERIOD_CLOSE', 'PURCHASE_ORDER')))
           AS approval_request_action_subject_mismatch_count,
       (SELECT count(*) FROM platform.approval_request r
          LEFT JOIN fin.ap_document ad
            ON r.subject_table = 'fin.ap_document' AND ad.tenant_id = r.tenant_id AND ad.id = r.subject_id
          LEFT JOIN fin.journal_entry je
            ON r.subject_table = 'fin.journal_entry' AND je.tenant_id = r.tenant_id AND je.id = r.subject_id
          LEFT JOIN fin.fiscal_period fp
            ON r.subject_table = 'fin.fiscal_period' AND fp.tenant_id = r.tenant_id AND fp.id = r.subject_id
          LEFT JOIN prc.purchase_order po
            ON r.subject_table = 'prc.purchase_order' AND po.tenant_id = r.tenant_id AND po.id = r.subject_id
         WHERE r.tenant_id = t.id AND (
               (r.subject_table = 'fin.ap_document'
                AND (ad.id IS NULL OR r.company_id IS DISTINCT FROM ad.company_id))
            OR (r.subject_table = 'fin.journal_entry'
                AND (je.id IS NULL OR r.company_id IS DISTINCT FROM je.company_id))
            OR (r.subject_table = 'fin.fiscal_period'
                AND (fp.id IS NULL OR r.company_id IS DISTINCT FROM fp.company_id))
            OR (r.subject_table = 'prc.purchase_order'
                AND (po.id IS NULL OR r.company_id IS DISTINCT FROM po.company_id))))
           AS approval_request_scope_mismatch_count,
       (SELECT count(*) FROM prc.company_matching m WHERE m.tenant_id = t.id)
           AS company_matching_policy_count,
       (SELECT count(*) FROM prc.company_matching_confirmation c WHERE c.tenant_id = t.id)
           AS company_matching_confirmation_count,
       (SELECT count(*) FROM platform.organisation_unit u
         WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
           AND NOT EXISTS (SELECT 1 FROM prc.company_matching m
                            WHERE m.tenant_id = u.tenant_id AND m.company_id = u.id))
           AS companies_missing_company_matching_policy,
       (SELECT count(*) FROM prc.company_matching m
         WHERE m.tenant_id = t.id AND NOT EXISTS (
               SELECT 1 FROM prc.company_matching_confirmation c
                WHERE c.tenant_id = m.tenant_id AND c.company_id = m.company_id
                  AND c.version = m.version))
           AS company_matching_policy_not_currently_confirmed_count,
       (SELECT count(*) FROM prc.company_matching_confirmation c
          LEFT JOIN prc.company_matching m
            ON m.tenant_id = c.tenant_id AND m.company_id = c.company_id AND m.version = c.version
         WHERE c.tenant_id = t.id AND m.company_id IS NULL)
           AS company_matching_stale_confirmation_count,
       (SELECT count(*) FROM prc.company_matching_confirmation c
          LEFT JOIN platform.app_user u ON u.id = c.confirmed_by
         WHERE c.tenant_id = t.id
           AND (u.id IS NULL OR u.tenant_id IS DISTINCT FROM c.tenant_id
                OR u.actor_type IS DISTINCT FROM 'HUMAN'))
           AS company_matching_invalid_confirmation_actor_count,
       (SELECT count(*) FROM prc.company_matching m
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = m.tenant_id AND u.id = m.company_id
         WHERE m.tenant_id = t.id AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS company_matching_non_company_owner_count,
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
       (SELECT count(*) FROM fin.company_ar_aging ag WHERE ag.tenant_id = t.id)
           AS company_aging_configuration_row_count,
       (SELECT count(*) FROM platform.organisation_unit u
         WHERE u.tenant_id = t.id AND u.unit_type = 'COMPANY'
           AND NOT EXISTS (SELECT 1 FROM fin.company_ar_aging ag
                            WHERE ag.tenant_id = u.tenant_id AND ag.company_id = u.id))
           AS companies_missing_company_aging_configuration,
       (SELECT count(*) FROM fin.company_ar_aging ag
          LEFT JOIN platform.organisation_unit u
            ON u.tenant_id = ag.tenant_id AND u.id = ag.company_id
         WHERE ag.tenant_id = t.id AND u.unit_type IS DISTINCT FROM 'COMPANY')
           AS company_aging_non_company_owner_count,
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
