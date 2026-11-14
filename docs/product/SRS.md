# UNIVERSAL ERP — Software Requirements Specification (SRS)

| Field | Value |
|---|---|
| Document | SRS v1.0 (Phase 0) |
| Date | 14 November 2026 |
| Status | Draft for review |
| Standard followed | IEEE 830 / ISO-IEC-IEEE 29148 structure, adapted |
| Scope | System-level requirements for v1.0, with constraints that apply to all later phases |
| Companion | `FRS.md` (functional), `../architecture/ARCHITECTURE.md` (design), `../qa/TEST_STRATEGY.md` (verification) |

> **Truthfulness clause.** Every numeric target in this document is a **design target to be proven**, not a measured result. Nothing here is a performance claim. When a target is proven by a load test, the evidence is committed under `evidence/<phase>/` and this table gains a "measured" column. Until then the status is *target*.

---

## 1. Purpose and system context

UNIVERSAL ERP is a multi-tenant business application platform comprising a web application, a versioned HTTP API, background workers, a relational system of record, an object store, a search index, an analytics projection store and optional AI services. It is delivered as cloud SaaS, single-node or clustered on-premise, and hybrid.

```
 Clients: web app · mobile (later) · portals (later) · integrations · AI tools
                                   │ HTTPS / OAuth2 / mTLS (service)
                    ┌──────────────▼───────────────┐
                    │  API gateway + auth (WAF)    │
                    └──────┬───────────────┬───────┘
        ┌──────────────────▼──┐      ┌─────▼───────────────┐
        │ Application (mono)  │      │ Worker fleet        │
        │ modules T0..T4      │      │ jobs, outbox relay  │
        └───┬──────┬──────┬───┘      └─────┬───────────────┘
            │      │      │                │
   ┌────────▼─┐ ┌──▼───┐ ┌▼────────┐ ┌─────▼──────┐  ┌──────────────┐
   │PostgreSQL│ │Valkey│ │Object   │ │OpenSearch  │  │Analytics     │
   │OLTP + RLS│ │cache │ │storage  │ │(optional)  │  │warehouse     │
   └──────────┘ └──────┘ └─────────┘ └────────────┘  └──────────────┘
```

## 2. Interfaces

### 2.1 User interface
| ID | Requirement |
|---|---|
| SRS-UI-001 | Web UI shall be a Next.js/React/TypeScript application using only the versioned public API (no privileged data path). |
| SRS-UI-002 | UI shall be fully usable in Bengali and English, with per-user locale, number/date formats and optional Bengali numerals. |
| SRS-UI-003 | Transactional screens shall meet WCAG 2.1 AA; keyboard navigation for data-entry paths. |
| SRS-UI-004 | Grids shall support server-side pagination, sorting and filtering, and remain responsive at 1,000,000-row datasets via cursor pagination. |
| SRS-UI-005 | Money shall never be rendered or summed from a JavaScript floating-point value (ADR-0005). |

### 2.2 API
| ID | Requirement |
|---|---|
| SRS-API-001 | API shall be versioned REST with OpenAPI 3.1 published per release (`/api/v1/...`); breaking-change detection in CI. |
| SRS-API-002 | Authentication shall use OAuth2/OIDC (authorization code + PKCE for humans, client credentials for integrations) with short-lived tokens and refresh rotation. |
| SRS-API-003 | Every mutating endpoint shall honour `Idempotency-Key` for 24 hours. |
| SRS-API-004 | Errors shall be RFC 9457 problem+json with a stable machine `code`, an i18n message key and `correlation_id`. |
| SRS-API-005 | Rate limiting shall be per tenant and per credential, with `429` and `Retry-After`. |
| SRS-API-006 | Webhooks shall be signed (HMAC), retried with backoff, and de-duplicated by event id. |

### 2.3 Integrations
| ID | Requirement |
|---|---|
| SRS-INT-001 | Connector framework shall provide credential vaulting, health checks, retry/DLQ, and per-connector rate limits. |
| SRS-INT-002 | Bank statement import shall support CSV mappings and at least one structured standard (MT940/CAMT.053). |
| SRS-INT-003 | Payment file generation shall be template-driven per bank and validated against a schema before release. |
| SRS-INT-004 | Government/statutory interfaces shall be adapter-isolated and shall never be called without an explicit human action. |

### 2.4 Data import/migration
| ID | Requirement |
|---|---|
| SRS-MIG-001 | Import shall be staged: upload → map → validate → dry-run → commit, with row-level error reporting and a reversible commit id. |
| SRS-MIG-002 | Opening balances shall be reconcilable to the source trial balance before go-live; the reconciliation evidence shall be retained. |
| SRS-MIG-003 | Every migration shall be preceded by a verified backup and shall have a documented rollback path (master rule: no destructive migration without backup verification). |

## 3. Quality attributes (measurable targets)

### 3.1 Performance and capacity

| ID | Attribute | Target | Measurement |
|---|---|---|---|
| SRS-PERF-001 | Journal posting latency (single voucher, p95) | ≤ 120 ms | k6 load test, 200 VU |
| SRS-PERF-002 | Posting throughput | ≥ 200 vouchers/s sustained for 10 min, error rate < 0.1% | k6 |
| SRS-PERF-003 | Grid page latency (p95) | ≤ 800 ms at 1M rows | seeded dataset load test |
| SRS-PERF-004 | Financial statement render (p95) | ≤ 1.5 s | load test |
| SRS-PERF-005 | Trial balance query (p95) | ≤ 2 s at 100M journal lines | seeded dataset |
| SRS-PERF-006 | Login + dashboard (p95) | ≤ 2.5 s | Playwright + lighthouse |
| SRS-PERF-007 | Bulk import | ≥ 5,000 rows/min with validation | import benchmark |
| SRS-PERF-008 | Concurrent users per tenant | 150 concurrent active, 500 tenants per cluster | soak test |
| SRS-PERF-009 | Report/export isolation | zero analytical queries on the OLTP primary | query audit |

### 3.2 Availability, backup, recovery

| ID | Attribute | Target |
|---|---|---|
| SRS-AVL-001 | Cloud availability | 99.5% monthly, measured by synthetic probes; published status page |
| SRS-AVL-002 | Planned maintenance | ≤ 4 h/month, announced ≥ 72 h ahead (cloud); on-premise per contract |
| SRS-AVL-003 | RPO (cloud) | ≤ 15 minutes (PITR) |
| SRS-AVL-004 | RTO (cloud) | ≤ 4 hours for a full tenant restore; ≤ 30 min for a single-tenant accidental deletion |
| SRS-AVL-005 | Backup verification | Automated monthly restore drill into an isolated environment, timing recorded |
| SRS-AVL-006 | On-premise | Documented nightly encrypted backup, restore procedure, and a restore drill at install and annually |
| SRS-AVL-007 | Graceful degradation | Loss of search index, AI provider or notification channel degrades features, never blocks posting |

### 3.3 Security

| ID | Attribute | Target |
|---|---|---|
| SRS-SEC-001 | Baseline | OWASP ASVS Level 2 for all internet-facing components |
| SRS-SEC-002 | Tenant isolation | Zero cross-tenant findings; automated suite ≥ 40 attack cases per release |
| SRS-SEC-003 | Encryption | TLS 1.2+ in transit (1.3 preferred); AES-256 at rest for database, object store and backups; field-level encryption for bank details and secrets |
| SRS-SEC-004 | Secrets | No secret in source, logs, prompts or chat; secret manager (OpenBao/managed service) only; rotation documented |
| SRS-SEC-005 | Vulnerability management | Dependency and container scanning on every build; critical CVE remediated ≤ 7 days, high ≤ 30 days |
| SRS-SEC-006 | Penetration test | Before general availability and annually; remediation of high/critical before release |
| SRS-SEC-007 | Authentication | MFA mandatory for privileged roles; password policy NIST SP 800-63B aligned; lockout and rate limiting |
| SRS-SEC-008 | Session | Idle timeout 30 min (configurable), absolute 12 h, revocation on role change |
| SRS-SEC-009 | Audit | Append-only, hash-chained, retained ≥ 7 years (configurable), exportable |
| SRS-SEC-010 | AI | AI cannot exceed the requesting user's permissions; no autonomous financial posting; prompt-injection and data-exfiltration evaluation suite per release |

### 3.4 Usability and accessibility
| ID | Requirement |
|---|---|
| SRS-UX-001 | A trained accountant shall complete the core monthly cycle without documentation after 4 hours of training (measured in pilot UAT). |
| SRS-UX-002 | Every error message shall state what happened, why, and what to do next, in the user's language. |
| SRS-UX-003 | Destructive or irreversible actions shall require explicit confirmation naming the object and the consequence. |
| SRS-UX-004 | WCAG 2.1 AA: contrast, focus visibility, form labelling, screen-reader names for grid actions. |

### 3.5 Maintainability and operability
| ID | Requirement |
|---|---|
| SRS-MNT-001 | Module boundaries enforced in CI (import contracts, schema ownership, cycle detection). |
| SRS-MNT-002 | Test coverage: domain layer ≥ 85% line and ≥ 75% branch; every invariant has a test; coverage is reported, never assumed. |
| SRS-MNT-003 | Every migration is reversible or has a documented, tested forward-fix; expand/contract required for column removal. |
| SRS-MNT-004 | Structured logging (JSON) with `tenant_id`, `correlation_id`, `actor`, `module`; OpenTelemetry traces across API→DB→worker. |
| SRS-MNT-005 | SLO dashboards and alerts for the four golden signals per service; runbooks for every alert. |
| SRS-MNT-006 | A new engineer or agent shall be able to run the full stack locally from the README in ≤ 60 minutes (measured, not assumed). |

### 3.6 Portability and deployment
| ID | Requirement |
|---|---|
| SRS-DEP-001 | One artefact set supports cloud, single-node on-premise and hybrid profiles. |
| SRS-DEP-002 | On-premise shall operate without internet access for all core functions, including licence validation (signed file, hardware fingerprint, grace period). |
| SRS-DEP-003 | Upgrades shall use signed bundles with pre-upgrade backup, compatibility check and rollback. |
| SRS-DEP-004 | Images shall be multi-arch (amd64, arm64) and reproduced from a pinned, SBOM'd build. |
| SRS-DEP-005 | Telemetry shall be opt-in and privacy-filtered. |

## 4. Data requirements

| ID | Requirement |
|---|---|
| SRS-DATA-001 | Money and quantity shall be `NUMERIC`; `float` is prohibited in schema and domain types (ADR-0005). |
| SRS-DATA-002 | Every tenant-scoped table shall carry `tenant_id` and an RLS policy (ADR-0003). |
| SRS-DATA-003 | Financial records shall never be hard-deleted; retention and legal hold shall be configurable per tenant and jurisdiction. |
| SRS-DATA-004 | Timestamps shall be stored in UTC (`TIMESTAMPTZ`); tenant timezone used only for display and document dating. |
| SRS-DATA-005 | Personal data shall be classified, minimised and exportable/deletable per data-subject requests, subject to statutory retention. |
| SRS-DATA-006 | Analytics shall consume data through a governed semantic layer with a single definition per metric (no two reports may disagree). |
| SRS-DATA-007 | A tenant shall be able to export a complete, documented dataset (open formats) on request and on termination. |

## 5. Constraints

| ID | Constraint | Consequence |
|---|---|---|
| SRS-CON-001 | Python 3.12+, FastAPI, SQLAlchemy 2.0, PostgreSQL 16+, Next.js/React/TypeScript (ADR-0001). | Team skills and tooling target this stack. |
| SRS-CON-002 | No GPL/AGPL/SSPL/BUSL component in the distributed product (ADR-0007). | Substitutions mandatory; licence scan in CI. |
| SRS-CON-003 | No statutory rate, threshold or form number in code (ADR-0013). | All statutory values are pack data with source citation. |
| SRS-CON-004 | AI must never post, reverse, close or file (ADR-0008). | Authorisation layer enforces `actor_type = HUMAN`. |
| SRS-CON-005 | Bangladeshi statutory review by qualified professionals is mandatory before any filing output is enabled. | Pack release gates. |
| SRS-CON-006 | The product must be operable by a non-technical owner through documentation and delegated approval, not by editing code. | Operator runbooks and approval workflows. |

## 6. Assumptions and dependencies

Cloud region availability; a payment gateway for SaaS billing (P12); a short-message/email provider; a bank willing to accept the generated payment file formats; availability of qualified reviewers; customer network access for cloud deployments.

## 7. Verification approach

Requirement classes are verified as follows (detail in `../qa/TEST_STRATEGY.md`):

| Class | Method | Evidence |
|---|---|---|
| Functional (`FR-*`) | Automated unit/integration/E2E tests + UAT scripts | Test report per suite, committed |
| Performance (`SRS-PERF-*`) | k6 load and soak tests on a production-shaped dataset | Load-test output + latency percentiles |
| Security (`SRS-SEC-*`) | Automated security suite, dependency scan, penetration test | Reports + remediation log |
| Data (`SRS-DATA-*`) | Schema lint, migration tests, restore drills | CI artefacts |
| Deployment (`SRS-DEP-*`) | Install without internet, upgrade, rollback, multi-arch build | Signed drill record |
| Usability (`SRS-UX-*`) | Pilot UAT with task timing | UAT sign-off matrix |
| AI (`SRS-SEC-010`) | Adversarial evaluation suite incl. prompt injection | Evaluation report |

## 8. Out of scope for v1.0

Mobile applications, offline-first synchronisation, POS terminals, customer/vendor portals, AI assistants, manufacturing execution, payroll, consolidation and the SaaS billing console. These are scheduled in later phases (see `../plan/ROADMAP.md`) and are **not** to be described as available in any v1.0 material.
