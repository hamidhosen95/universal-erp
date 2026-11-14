# UNIVERSAL ERP — Multi-Tenancy, Security & Threat Model

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for security review |
| Governed by | ADR-0003 (tenancy), ADR-0008 (AI), ADR-0010 (release gates) |
| Standard | OWASP ASVS L2 target · STRIDE threat enumeration |

> This document describes **controls designed and to be implemented**. It does not claim certification or audit completion. Any statement of compliance requires evidence and, where applicable, a qualified assessor.

---

## 1. Tenancy model

| Mode | Used by | Mechanism | Isolation strength | Cost per tenant |
|---|---|---|---|---|
| `rls` | Starter, Professional | Shared tables + `tenant_id` + PostgreSQL RLS, forced at session level | Strong (DB-enforced) | Lowest |
| `schema` | Business | Separate schema, connection `search_path` per tenant, same migrations | Stronger | Medium |
| `database` | Enterprise, regulated, on-premise | Separate database/cluster, separate backup object | Strongest | Highest |

Rules that apply to **all** modes:

1. `tenant_id` exists on every tenant-scoped table regardless of mode (defence in depth, and a prerequisite for group reporting or tenant merge).
2. Tenant context comes from the authenticated session only. It is never read from a header, path, body or query parameter.
3. Session context is set with `SET LOCAL app.tenant_id` inside the request transaction and reset implicitly on commit/rollback.
4. **Fail-closed proof:** a query with no tenant context returns zero rows. This is an automated test, not an assumption.
5. Group/holding reporting is a separate, explicitly granted, always-audited capability.

## 2. Identity and access

### 2.1 Authentication
OIDC/OAuth2 authorization code + PKCE; password auth only as a bootstrap path with mandatory MFA for privileged roles; TOTP now, WebAuthn/passkeys on the roadmap; SCIM provisioning for enterprise; session tokens short-lived with rotating refresh; device/session list with remote revoke; step-up authentication for high-risk actions (bank detail change, payment release, period reopen, export of full ledger).

### 2.2 Authorisation model

```
Permission string : <module>.<resource>.<action>          e.g. fin.ar.invoice.approve
Role              : named bundle of permissions
User              : roles + data scopes (company, branch, department, warehouse)
ABAC policy       : predicate over attributes (amount, document state, party category,
                    own-vs-other record, period state, tenant plan)
Field policy      : read/mask/deny per field (salary, bank account, cost, margin)
```

Evaluation order: **authentication → tenant scope → permission → data scope → ABAC → field policy**. Any deny wins; there is no "admin bypass" short of an explicitly audited `platform.superadmin` role that exists only in the internal ops console (never in a customer tenant).

### 2.3 Segregation of duties

A conflict matrix defines pairs that may not be held by one user within one company (examples): create supplier ↔ approve supplier bank change; create payment ↔ approve payment; post journal ↔ approve journal; receive goods ↔ approve supplier bill; close period ↔ reopen period; create customer credit limit ↔ release credit block. Conflicts are validated when roles are assigned (blocking) and reported in an SoD dashboard with an exception process that requires a named approver and creates an audit record.

### 2.4 Audit trail

- Append-only `audit.audit_log`, partitioned monthly, insert-only for the application role.
- Fields: actor, impersonator, tenant, company, action, resource type/id, before/after snapshot (field-level for consequential fields), reason, IP, user agent, session, correlation id, source (`UI|API|JOB|INTEGRATION|AI`).
- Hash chain: `row_hash = H(prev_hash || canonical(row))`; a daily verification job reports any break. Breaking the chain is a P1 incident.
- Retention ≥ 7 years; export per tenant on request; auditors get read-only, period-scoped access.
- AI interactions are audited separately (`ai_interaction`) with model, prompt version, sources and approval outcome (ADR-0008).

## 3. Data protection

| Control | Design |
|---|---|
| Encryption in transit | TLS 1.2+ (1.3 preferred), HSTS, secure cookies, mTLS for service-to-service and hybrid sync |
| Encryption at rest | Volume encryption for DB/object/backup; application-level AEAD for designated fields (bank account numbers, tax IDs at rest, salary) with keys in a KMS/secret manager |
| Key management | Per-environment keys; rotation schedule documented; on-premise keys stay on the customer's hardware |
| Secrets | OpenBao or managed secret manager; no secrets in code, images, logs, prompts or chat; CI secret scanning blocks commits |
| PII | Classified per field; minimised; masked in UI/export for users without `pii.read`; included in data-subject export/erasure workflow subject to statutory retention |
| Backups | Encrypted; restore tested; backup access restricted and audited |
| Data residency | Per-tenant region (cloud) or on-premise; AI processing policy per tenant |
| Tenant exit | Complete export in open formats (CSV/JSON + documents) and a documented purge with certificate |

## 4. Threat model (STRIDE)

Scope: web app, API, worker, database, integrations, on-premise appliance, AI features. Likelihood × impact rated High/Medium/Low.

| # | Threat | STRIDE | Vector | Mitigation | Residual risk |
|---|---|---|---|---|---|
| T-01 | Cross-tenant data read via a missed filter | Info disclosure | New endpoint or report omits tenant predicate | RLS (fail-closed), tenant-first PKs, ≥40-case cross-tenant suite per release, projection tables inherit policy | Low |
| T-02 | Cross-tenant write / ID substitution | Tampering | Client supplies foreign `company_id`/`party_id` | RLS + server-side ownership validation + FK scoped by tenant | Low |
| T-03 | Privilege escalation via role assignment | Elevation | User with `user.role.assign` grants themselves finance rights | SoD validation, approval requirement for role grants, audit, `superadmin` absent from tenant | Low |
| T-04 | Fraudulent payment by a compromised account | Tampering/Repudiation | Stolen session used to change bank details then pay | Step-up auth, dual control, bank-detail change approval + out-of-band verification, payment batch approval, anomaly alerts | Medium (human process) |
| T-05 | Backdated posting to alter reported results | Tampering | User with prior-period permission posts adjustments | Permission separation, reason required, audit, period-close checklist review, adjustment report to the owner | Medium (governance) |
| T-06 | Ledger tampering at the database level | Tampering | Insider with DB access issues `UPDATE` | No app-role UPDATE grant, triggers, hash-chained audit, WAL/backup comparison, reconciliation to bank | Low |
| T-07 | SQL injection | Tampering/Info disclosure | Unsanitised input in a dynamic report/filter | ORM parameterisation, allow-listed filter grammar, no string-built SQL, SAST + DAST in CI | Low |
| T-08 | Broken object-level authorisation | Elevation | Direct object reference to another user's draft | Object-level checks on every read/write; contract tests per endpoint | Low |
| T-09 | Credential stuffing / brute force | Spoofing | Login endpoint | Rate limiting, lockout, MFA, breached-password check, anomaly detection | Low |
| T-10 | Malicious file upload (attachment) | Tampering | Malware/PDF exploit in a bill attachment | Type/size validation, virus scan, content-disposition, separate origin for downloads | Low |
| T-11 | SSRF via integration or webhook URL | Info disclosure | Configured endpoint points at internal metadata service | Egress allow-list, no user-supplied URLs to internal ranges, DNS rebinding protection | Low |
| T-12 | Supply-chain compromise | Tampering | Malicious dependency release | Pinned versions, SBOM, licence+malware scan, private proxy, reproducible builds | Medium |
| T-13 | Insider with production DB access | Info disclosure | DBA reads customer data | Break-glass process with approval + session recording, least-privilege roles, field-level encryption for PII | Medium |
| T-14 | Lost/stolen on-premise appliance | Info disclosure | Disk removed from server | Full-disk encryption, DB encryption, licence hardware binding, documented key handling | Medium |
| T-15 | Licence bypass in on-premise | Repudiation | Customer patches licence check | Signed licence file, signature verification, entitlement enforcement in the backend (not UI), tamper logging | Low (commercial, not safety) |
| T-16 | AI prompt injection exfiltrating data | Info disclosure | A document/email contains instructions to reveal other data | Retrieved content treated as untrusted, no tool the model can call bypasses permissions, output filters, adversarial eval suite, no autonomous tools | Medium |
| T-17 | AI hallucinated financial figure reaching a document | Integrity | Assistant "helpfully" fills amounts | AI cannot post; drafts are labelled and require human submit; numbers must cite sources or be refused | Medium |
| T-18 | Webhook replay / duplicate posting | Tampering | Attacker replays a payment callback | HMAC signature + timestamp window + idempotency key + event dedupe table | Low |
| T-19 | Denial of service by expensive report | Availability | User triggers a full-ledger scan in a loop | Query cost limits, statement timeout, reporting routed to replica, per-tenant rate limits | Low |
| T-20 | Data loss via destructive migration | Availability | Engineer/agent runs an unsafe migration | Backup verification gate, expand/contract policy, migration review, per-tenant wave halt-on-error | Low |
| T-21 | Exfiltration through export | Info disclosure | Bulk export by a departing employee | Export permission, row limits for self-service, watermarking, audit + alert on anomalous volume | Medium |
| T-22 | Session fixation / token theft in browser | Spoofing | XSS steals token | httpOnly secure cookies, CSP, no token in localStorage, short TTL, rotation, revoke-all | Low |

**Top three residual risks** (T-04, T-05, T-13) are human/governance risks, not technical ones. They are mitigated by controls that make the action *visible and attributable*, and they are disclosed to pilot customers rather than described as eliminated.

## 5. Security in the SDLC

| Stage | Control |
|---|---|
| Design | Threat model per new module (template above); security review for anything touching auth, money, or files |
| Code | SAST, dependency scan, secret scan, lint rules (no raw SQL, no `eval`, no `pickle` on untrusted data) |
| Build | SBOM per build, signed images, pinned base images, no `latest` tags |
| Test | Cross-tenant suite, permission matrix suite, idempotency and replay tests, AI adversarial suite |
| Release | Licence scan (ADR-0007), vulnerability gate (critical = 0), pen-test remediation closed |
| Operate | Centralised logging, alerting on auth anomalies and privilege changes, quarterly access review, annual pen test |
| Respond | Incident response plan with severity definitions, 72-hour customer notification commitment where personal data is affected, post-incident review committed to the repo |

## 6. Privacy and data governance

Data inventory per module (purpose, lawful basis, retention, recipients); DPIA for payroll, healthcare and education packs; data-subject request workflow (access, correction, erasure where compatible with statutory retention); sub-processor register for cloud deployments; cross-border transfer statement per tenant region; retention automation with legal hold override; documented deletion certification.

**Note for the owner:** GDPR-style obligations apply to customers in some markets and personal-data rules apply in Bangladesh; the product provides the *mechanisms* (classification, export, erasure, retention, region). Legal interpretation per market requires qualified advice and is outside what this document can assert.

## 7. AI-specific security (summary of ADR-0008)

No autonomous posting, reversal, close or filing; tool permissions enumerated per assistant; AI runs with the user's permissions and never a service identity; retrieval filtered by permission before inference; every interaction logged; provider choice and data residency per tenant; evaluation suite (injection, cross-tenant, PII leakage, hallucinated-statutory-value) gates every assistant release.

## 8. Security acceptance gates (release-blocking)

1. Zero cross-tenant findings in the automated suite.
2. Zero critical and zero high unresolved vulnerabilities in dependencies and images.
3. Penetration test: no open high/critical.
4. All privileged actions produce audit records (verified by test).
5. SoD matrix violations blocked at role assignment (verified by test).
6. Backup restore drill evidence present.
7. Secret scan clean; no secret in git history (checked).
8. AI evaluation suite pass, including prompt-injection cases (when AI is released).
