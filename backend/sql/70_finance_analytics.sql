-- Equity, cash flow, comparatives and drill-down (epic E04c).
--
-- Three questions the ledger can already answer, once someone says *how* to read it:
--
--   what changed in equity? ...... equity accounts, opening to closing, tied to the result
--   where did cash come from? ..... cash accounts are flagged, sections are classified, and
--                                  the indirect statement reconciles to the cash movement
--   what is behind this line? ..... every reported amount drills down to the entries
--
-- Nothing here invents a statutory format. The classification is tenant data: if a balance
-- sheet section has no cash-flow category, the cash-flow statement refuses to render.

-- Cash is a fact about an account, not a guess from its name or code.
ALTER TABLE fin.account ADD COLUMN IF NOT EXISTS is_cash boolean NOT NULL DEFAULT false;
ALTER TABLE fin.account DROP CONSTRAINT IF EXISTS account_cash_chk;
ALTER TABLE fin.account ADD CONSTRAINT account_cash_chk
    CHECK (NOT is_cash OR account_type = 'ASSET');

-- How a balance-sheet section moves cash. NULL means "not classified yet", and an
-- unclassified section with a balance blocks the cash-flow statement (fail closed).
ALTER TABLE fin.statement_section ADD COLUMN IF NOT EXISTS cashflow_category text;
ALTER TABLE fin.statement_section DROP CONSTRAINT IF EXISTS section_cashflow_chk;
ALTER TABLE fin.statement_section ADD CONSTRAINT section_cashflow_chk
    CHECK (cashflow_category IS NULL OR cashflow_category IN ('OPERATING', 'INVESTING', 'FINANCING'));
ALTER TABLE fin.statement_section DROP CONSTRAINT IF EXISTS section_cashflow_statement_chk;
ALTER TABLE fin.statement_section ADD CONSTRAINT section_cashflow_statement_chk
    CHECK (cashflow_category IS NULL OR statement = 'BS');

-- A closing entry names the period it closes: that is what makes it scoped and traceable.
-- (Epic E04b posted closing entries against a bare date; that is now refused.)
ALTER TABLE fin.journal_entry ADD COLUMN IF NOT EXISTS closes_period_id uuid
    REFERENCES fin.fiscal_period (id) ON DELETE RESTRICT;
ALTER TABLE fin.journal_entry DROP CONSTRAINT IF EXISTS entry_closing_target_chk;
ALTER TABLE fin.journal_entry ADD CONSTRAINT entry_closing_target_chk
    CHECK ((source_type = 'CLOSING') = (closes_period_id IS NOT NULL));

-- One live closing entry per period. A reversed closing entry stops blocking a re-run,
-- because the reversal itself is the correction.
CREATE UNIQUE INDEX IF NOT EXISTS closing_entry_one_per_period
    ON fin.journal_entry (tenant_id, closes_period_id)
    WHERE closes_period_id IS NOT NULL AND status <> 'REVERSED';

-- Date-ranged aggregation over posted entries is the shape of every statement in this epic.
CREATE INDEX IF NOT EXISTS entry_status_date_idx
    ON fin.journal_entry (tenant_id, status, entry_date);

-- The account ledger (drill-down) reads lines by account and date.
CREATE INDEX IF NOT EXISTS line_account_entry_idx
    ON fin.journal_line (tenant_id, account_id, entry_id);
