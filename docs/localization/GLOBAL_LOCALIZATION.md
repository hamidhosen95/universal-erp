# Global Localisation Framework (beyond Bangladesh)

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft |
| Governed by | ADR-0013 |
| Scope | How a second, third and twentieth country is added **without touching core transaction code** |

## 1. Principle

A country pack is **data plus thin process variants**. Core modules never contain country logic; they ask a *country service* for a rule, a document layout, a tax determination or a calendar, and apply it. The test of a successful framework is the acceptance criterion in the master specification (§26 P9): **a new country can be onboarded from configuration alone, in a timeboxed exercise, with no code change.**

## 2. What a country pack contains

| Layer | Content | Owner |
|---|---|---|
| Locale | Languages, number/date formats, numerals, calendar, timezone, address format | Product |
| Currency & rounding | Functional currency defaults, rounding conventions, display | Product |
| Chart of accounts | Template, statement mapping, disclosure checklist | Accounting reviewer |
| Tax | Rule sets (codes, rates as data, bases, recoverability), determination inputs, return mappings | Tax reviewer |
| Statutory documents | Invoice/receipt/credit-note layouts, form templates, numbering conventions | Tax reviewer + product |
| Statutory reporting | Return formats, registers, certificates, audit file structure | Tax reviewer |
| Banking | Payment file formats, statement formats, reconciliation conventions | Treasury reviewer |
| Payroll & labour | Working time, overtime, leave, contributions, tax slabs, registers | Labour/payroll reviewer |
| Regulatory | Company filings, licences, compliance calendar templates | Compliance reviewer |
| Industry overlays | Country-specific variants of an industry pack | Product |

## 3. The rule contract

Every country rule uses the same envelope, so the engine and the review workflow are country-agnostic:

```yaml
- id: <unique within pack>
  category: tax | payroll | banking | document | register | threshold
  effective_from: YYYY-MM-DD
  effective_to: null | YYYY-MM-DD
  source_ref: <document id + hash in docs/localization/sources/>
  status: UNVERIFIED | UNDER_REVIEW | VERIFIED | SUPERSEDED | EXPIRED
  verified_by: <name, qualification>
  verified_on: YYYY-MM-DD
  payload: { ...country-specific fields... }
```

The loader rejects: missing source, missing effective dates, overlapping ranges for the same rule key, and any `VERIFIED` row without a reviewer. Statutory output resolves the rule set effective **on the document date** and blocks if any required row is unusable.

## 4. Adding a country: the procedure (target ≤ 8 weeks)

1. **Scope** the statutory surface with a local professional; produce the rule inventory.
2. **Collect sources** (acts, regulations, circulars) into `docs/localization/sources/<cc>/<year>/` with hashes.
3. **Author** the pack: locale, COA template, tax rules, documents, banking, registers.
4. **Map** ledger accounts to statutory return lines; build the reconciliation test.
5. **Review** each gate with a named professional; close gates with signed records.
6. **Test**: golden files per statutory output; "no unverified rule reachable" test; blocked-output test.
7. **Pilot** with one real company for one full period (month and a filing cycle) before general availability.
8. **Publish** the pack version with its manifest and review records.

## 5. Sequencing and economics

| Pack | Priority | Driver | Effort (pack only, excl. core) |
|---|---|---|---|
| Bangladesh (`bd`) | 1 (v1.0) | First market; deepest statutory surface | ~40 pw + review |
| Gulf (UAE/KSA) | 2 | Large Bangladeshi diaspora business network; VAT + payroll | 10–14 pw each |
| South Asia (Nepal/Sri Lanka/Pakistan) | 3 | Regional adjacency | 10–14 pw each |
| UK / EU | 4 | IFRS + VAT + GDPR maturity | 14–20 pw |
| USA | 5 | Sales tax complexity (state-level) is a different problem class | 20+ pw |

**Rule of thumb from the master specification, confirmed by our estimates:** the first country costs 10–16 person-months including engine work; each additional country costs 3–6 person-months. The engine work is one-time; the review work is permanent.

## 6. Risks specific to multi-country

| Risk | Mitigation |
|---|---|
| A pack is enabled before it is verified | Blocking behaviour at the output boundary; UI shows verification state |
| Country logic leaks into core modules | CI check: no country code identifiers in `backend/app/modules/**`; all access through the country service |
| Professional reviewers are unavailable per market | Budget per pack; do not sell a pack without a named reviewer |
| Statutory change cadence differs (e.g. annual Finance Act vs quarterly circulars) | Re-verification window per pack, configured |
| Translation quality degrades with each language | Translation coverage test in CI; native review before release |
