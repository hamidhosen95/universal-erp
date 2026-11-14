# ADR-0007 — Licence-clean dependency policy and mandatory component substitutions

| Field | Value |
|---|---|
| Status | PROPOSED — replaces four dependencies named in the master specification |
| Date | 14 November 2026 |
| Related | ADR-0001, `docs/legal/LICENSES_AND_IP.md` |

## Context

Master specification §23.1 names a preferred stack that includes four components whose licences are not suitable for a commercially distributed, on-premise-shipped product. This was not a known issue when the specification was written. Licence identifiers below were read from the GitHub API on 14 November 2026, not assumed.

| Spec-named component | Actual licence today | Why it is a problem for this product |
|---|---|---|
| Redis | RSALv2 / SSPLv1 since March 2024 (Redis 8 moved to AGPLv3) | RSALv2 is not open source; SSPL is not OSI-approved; AGPLv3 imposes source-disclosure on network use. Shipping any of these inside a proprietary on-premise appliance creates unacceptable exposure and a licensing review on every release. |
| MinIO | AGPL-3.0 | AGPL's network clause plus distribution of a modified/embedded copy is exactly the case we must avoid in an on-premise appliance. |
| HashiCorp Vault | BUSL-1.1 | Not open source; restricts competing offerings and complicates redistribution. |
| HashiCorp Terraform | BUSL-1.1 | Same; also a single-vendor control point for infrastructure-as-code. |
| Elasticsearch (implied by "OpenSearch/Meilisearch" wording) | SSPL / Elastic License | Not open source. |

## Decision

1. **Policy:** every runtime component that is distributed to a customer (bundled in an appliance, container image or installer) must be licensed under a permissive licence (MIT, Apache-2.0, BSD, ISC, MPL-2.0, PostgreSQL). Copyleft (GPL/AGPL/LGPL) components are allowed **only** where they run as a separate, unmodified process invoked over a network or CLI boundary, and are documented as such with the rationale. Source-available, SSPL or BUSL components are **prohibited** from the distributed product.
2. **Mandatory substitutions** (recorded here, effective immediately, no code depends on the originals yet):

| Replace | With | Licence | Notes |
|---|---|---|---|
| Redis | **Valkey** | BSD-3-Clause | Protocol-compatible; drop-in for cache, sessions, locks, streams. |
| MinIO | **SeaweedFS** (default) or **Ceph RGW** (large on-prem) | Apache-2.0 / LGPL-2.1 | S3-compatible API; the application uses only the S3 API so the backend is swappable. |
| HashiCorp Vault | **OpenBao** | MPL-2.0 | API-compatible fork; secret storage for on-premise. Cloud may use a managed secret manager. |
| HashiCorp Terraform | **OpenTofu** | MPL-2.0 | Infrastructure-as-code for cloud profiles. |
| Elasticsearch | **OpenSearch** | Apache-2.0 | Already the specification's first choice. |
| Grafana | Grafana, **separately distributed and unmodified** | AGPL-3.0 | Aggregation boundary documented; never linked, never modified, never bundled into the product image. Alternative for strict on-premise resale: build the minimal dashboards in-product and ship Prometheus + an Apache-2.0 UI. |

3. **Grafana exception is a standing legal-review item.** If legal counsel is uncomfortable with the aggregation argument for on-premise resale, the fallback (no Grafana in the distributed appliance) is pre-approved in this ADR.
4. **Automated enforcement:**
   - `licence-check` CI job runs `pip-licenses`/`npm license-checker`-equivalent scans over every dependency tree, compares against an allow-list, and **fails the build** on any deny-listed licence;
   - a `THIRD_PARTY_NOTICES` file is generated from the dependency manifest on every release and shipped with the product;
   - an SBOM (CycloneDX) is generated per release and retained;
   - a repository guard fails if a path matching `frappe|erpnext|hrms|odoo` appears in vendored source.
5. **Contribution policy:** no code may be copied from a copyleft project into this repository, including "reference implementations" and AI-generated code that reproduces a copyleft file. Clean-room rule: benchmarks are read for *behaviour*, never transcribed for *implementation*.
6. **Review cadence:** the inventory is re-verified at every phase gate and before every commercial release, because the licences of popular components change (Redis did, in 2024, with eight days' notice).

## Consequences

- No copyleft or source-available component ships inside the product; the on-premise appliance is distributable under our own commercial terms.
- Three substitutions (Valkey, SeaweedFS, OpenBao) are technically equivalent and require no application change beyond configuration.
- Cost: licence verification becomes a release gate with an owner (Release Manager) and a tool, ~1 day per release.
- Risk accepted: OpenBao and OpenTofu are younger than their upstreams; both are API-compatible and both are used only in deployment tooling, not in the product's runtime data path.
