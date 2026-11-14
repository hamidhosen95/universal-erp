# UNIVERSAL ERP — Licence Inventory, Obligations and IP Risk Register

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft — **requires qualified legal review before commercial release** |
| Governed by | ADR-0001, ADR-0007 |
| Verification method | SPDX identifiers read from the GitHub API on 14 November 2026 (`gh api repos/<owner>/<repo> --jq .license.spdx_id`), not from memory or marketing pages |

> **This is an engineering inventory and risk analysis, not legal advice.** It identifies obligations and flags items that a qualified IP lawyer must confirm. Where the direction of travel matters (e.g. aggregation vs derivation), the conservative position has been taken by default.

---

## 1. Policy in one paragraph

The product is sold closed-source, delivered as SaaS, on-premise and hybrid, and resold through partners. Therefore: **permissive licences only** (MIT, Apache-2.0, BSD, ISC, MPL-2.0, PostgreSQL), with copyleft permitted *only* where the component runs as a separate unmodified process over a network/CLI boundary. Source-available, SSPL, BUSL and Elastic licences are prohibited in anything we distribute. No code is copied from a copyleft project, including by an AI agent.

## 2. Verified inventory — runtime components we ship or bundle

| Component | Role | SPDX (verified) | Obligations | Decision |
|---|---|---|---|---|
| PostgreSQL | system of record | PostgreSQL License *(GitHub: NOASSERTION — text verified as the PostgreSQL licence)* | retain copyright notice | ✅ Ship |
| FastAPI | API framework | MIT | notice | ✅ |
| SQLAlchemy | ORM | MIT | notice | ✅ |
| Pydantic | validation | MIT | notice | ✅ |
| Alembic | migrations | MIT | notice | ✅ |
| Uvicorn | ASGI server | BSD-3-Clause | notice | ✅ |
| Next.js | web framework | MIT | notice | ✅ |
| React | UI | MIT | notice | ✅ |
| Tailwind CSS | styling | MIT | notice | ✅ |
| shadcn/ui | UI primitives | MIT | notice | ✅ |
| React Flow (xyflow) | workflow designer | MIT | notice | ✅ |
| ECharts | charts | Apache-2.0 | notice, NOTICE file | ✅ |
| Valkey | cache/sessions/locks | BSD-3-Clause | notice | ✅ **replaces Redis** |
| SeaweedFS | object storage | Apache-2.0 | notice, NOTICE | ✅ **replaces MinIO** |
| OpenSearch | search | Apache-2.0 | notice | ✅ (optional in v1.0) |
| OpenBao | secrets | MPL-2.0 | MPL file-level copyleft: modifications to *its* files must be published | ✅ **replaces Vault** — we do not modify it |
| OpenTofu | IaC | MPL-2.0 | as above | ✅ **replaces Terraform** |
| Prometheus | metrics | Apache-2.0 | notice | ✅ |
| Loki | log aggregation | AGPL-3.0 | network copyleft | ⚠️ separate unmodified process only; **not** in the on-premise appliance bundle unless legal approves |
| Grafana | dashboards | AGPL-3.0 | network copyleft | ⚠️ separate unmodified process; **excluded from the resale appliance** unless legal approves the aggregation position |
| Keycloak *(if used instead of in-house IAM)* | identity | Apache-2.0 | notice | ✅ optional |
| WeasyPrint | PDF rendering | BSD-3-Clause | notice | ✅ |
| PyJWT / Authlib | tokens/OIDC | MIT / BSD-3-Clause | notice | ✅ |

## 3. Evaluated and rejected

| Component | SPDX (verified) | Reason |
|---|---|---|
| **ERPNext** | **GPL-3.0** | Copyleft. Linking or distributing with a proprietary product would require releasing the whole under GPLv3. **Excluded entirely** — no code reading, no transcription. |
| **frappe/hrms** | **GPL-3.0** | Same. |
| **odoo/odoo** | LGPL-3.0 / OPL-1 mix (GitHub: NOASSERTION) | Library-level copyleft plus an enterprise licence on parts; unsuitable as a foundation for a competing commercial ERP. |
| **Frappe Framework** | MIT ✅ (licence is fine) | *Licence* is not the reason it was rejected as a foundation — architecture and database fitness are (ADR-0001). Retained as a benchmark only. |
| **Redis** | RSALv2 / SSPLv1 (Redis 8: AGPLv3) | Not open source / not OSI-approved / network copyleft. Replaced by Valkey. |
| **MinIO** | **AGPL-3.0** | Network copyleft in a distributed appliance. Replaced by SeaweedFS/Ceph. |
| **HashiCorp Vault** | BUSL-1.1 | Source-available, not open source. Replaced by OpenBao. |
| **HashiCorp Terraform** | BUSL-1.1 | Same. Replaced by OpenTofu. |
| **Elasticsearch** | SSPL / Elastic License | Not open source. Use OpenSearch. |
| **MariaDB server** | **GPL-2.0** | Only relevant if bundled with a Frappe-based design (rejected). If ever bundled, it must be an unmodified separate program. |
| **Sentry (self-hosted)** | FSL-1.1 (GitHub: NOASSERTION) | Not open source; use OpenTelemetry + an approved backend. |

## 4. The ERPNext question, answered definitively

**Question:** can we use ERPNext as a functional reference?

**Answer: yes for behaviour, no for code.**
- Reading ERPNext *documentation* and observing *behaviour* to understand what an ERP must do is legitimate competitive study.
- Reading ERPNext *source* in a working session that also produces our code creates a documented risk of derivation, and in an AI-assisted workflow the risk is not theoretical (models reproduce patterns from context). Therefore: **no ERPNext source in the working context**, no copying of schemas, function names or comment text.
- The CI guard fails the build if a path matching `frappe|erpnext|hrms|odoo` appears in vendored source, and review checks for suspicious similarity.

**Why this matters commercially:** if GPLv3 code entered the product, we would have to (a) stop distributing, (b) release our source under GPLv3 and lose the business model, or (c) negotiate a commercial licence we do not have. There is no cheap remediation. This single rule protects the entire asset.

## 5. AGPL boundary analysis (Grafana, Loki)

AGPL-3.0 requires that users interacting with a modified version over a network be offered its source. Two questions decide our position:

1. **Do we modify it?** No. We ship/run the unmodified upstream image.
2. **Is our product a derivative work?** Our position: no — the ERP communicates with Grafana over HTTP as an independent program, and Grafana is replaceable with any dashboard tool. This is the standard aggregation argument.

**Conservative decision:** Grafana and Loki are **not** included in the on-premise appliance that customers receive, unless legal counsel approves in writing. Customers may run their own Grafana against our metrics endpoint. In our own SaaS, we run them as internal infrastructure (no distribution occurs). The fallback — no Grafana in a distributed bundle — is pre-approved in ADR-0007.

## 6. Obligations we must discharge

| Obligation | How |
|---|---|
| Preserve copyright notices and licence texts | `THIRD_PARTY_NOTICES.txt` generated at release from the dependency manifest, shipped with every artefact |
| Apache-2.0 NOTICE file propagation | Included in notices; modified Apache files marked |
| MPL-2.0 file-level copyleft (OpenBao, OpenTofu) | We do not modify those files; if we ever do, changes to those files are published |
| No trademark use implying endorsement | No third-party marks in product name, UI or marketing; competitor names only in factual comparison material |
| SBOM per release | CycloneDX generated in CI, retained with the release |
| Attribution for fonts/icons | All fonts and icon sets restricted to OFL/Apache/MIT; verified at selection |

## 7. Our own IP

| Asset | Protection | Action |
|---|---|---|
| Source code | Copyright + trade secret | Private repo; contributor agreements assigning IP to the owner's entity |
| Database schema and posting-rule design | Copyright (structure) + trade secret | No publication of internal design without an NDA |
| "UNIVERSAL ERP" name/logo | Trademark (unregistered → registered) | **Commission a clearance search before any public material** (open question OQ-10) |
| Documentation and templates | Copyright | Owner's entity holds it |
| Customer data | Customer owns; we are a processor | DPA with processor obligations, region choice, export/deletion |
| AI-generated code | Uncertain copyright status in several jurisdictions | Treated as owner's work under contributor terms; provenance recorded; no copyleft source in context (this is also the mitigation for the copyright uncertainty) |

**Contributor policy:** every human contributor signs an IP assignment or a corporate CLA before their first merge. Agents contribute under the owner's account and the owner's terms; the commit trail records the session.

## 8. IP risk register

| ID | Risk | L | I | Score | Mitigation | Residual |
|---|---|---|---:|---:|---:|---|---|
| IP-01 | Copyleft code enters the product (human or agent) | 3 | 5 | **15** | Clean-room rule, no copyleft source in context, CI path guard, similarity review, licence scan | Low–Medium |
| IP-02 | A dependency changes licence after we ship (as Redis did, 2024) | 3 | 4 | **12** | Quarterly re-verification; permissive-only policy; substitution plan; SBOM to identify exposure quickly | Medium |
| IP-03 | AGPL exposure via bundled Grafana/Loki in an on-premise appliance | 2 | 4 | 8 | Excluded from the distributed bundle unless legal approves; documented boundary | Low |
| IP-04 | Trademark conflict on the product name | 3 | 3 | 9 | Clearance search before public launch; fallback naming shortlist | Medium |
| IP-05 | Patent claim by an ERP vendor against a process we implement | 1 | 5 | 5 | Implement from specification and standards, not from vendor material; freedom-to-operate review before GA; insurance considered | Low–Medium |
| IP-06 | AI-generated code reproduces a copyleft fragment from training data | 2 | 5 | **10** | Provenance review of generated code; similarity scanning; no copyleft in context; permissive-only dependencies | Low–Medium |
| IP-07 | Customer contract requires us to indemnify IP claims we cannot support | 3 | 4 | **12** | Standard limitation of liability and IP indemnity capped; legal review of enterprise terms | Medium |
| IP-08 | Employee/contractor claims ownership of contributed code | 2 | 4 | 8 | Written assignments before first commit; contractor agreements | Low |
| IP-09 | Export-control or sanctions restriction on a market/component | 1 | 3 | 3 | Standard sanctions screening at contracting | Low |
| IP-10 | Open-source attribution missed in a distributed artefact | 3 | 2 | 6 | Automated notices generation in the release pipeline; release checklist item | Low |

## 9. What must happen before the first commercial release

1. Legal counsel reviews this inventory and the AGPL boundary position, and issues a written opinion.
2. `THIRD_PARTY_NOTICES.txt` and an SBOM are generated from the actual release artefact (not the manifest) and verified present in the shipped bundle.
3. Trademark clearance completed for the product name.
4. Contributor IP assignments executed for every contributor.
5. `licence-check` CI job live and blocking.
6. Dependency inventory re-verified within 30 days of release.
7. Customer terms reviewed: IP indemnity, limitation of liability, data processing, SLA.

## 10. Standing instruction to every agent

> Do not read, copy, paraphrase or reconstruct source code from any GPL, AGPL, LGPL, SSPL, BUSL or source-available project — including ERPNext, Frappe HRMS, Odoo, MinIO, Redis and Vault. If a task seems to require their implementation, stop: implement from the specification, from a public standard, or from first principles, and record the approach in the PR. Benchmark products may be studied for *what they do*, never for *how they wrote it*.
