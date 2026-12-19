# ContextIQ deployment and operations runbook
Version 1.0.0

## 1. Install and validate
Follow README for local or Docker Compose setup. Python 3.12. Separate API and worker share SQLite WAL on local persistent filesystem; do not use network filesystems or separate per-replica DBs. Use private TLS proxy, encrypted disk and encrypted backups, non-root workload, firewall and deny-by-default egress. Inject secrets from authorized secret store; never commit .env. Use a dedicated service account per platform. Pin container image digests and package hashes, scan dependencies/containers/secrets, generate SBOM. Add ingress quota, per-tenant rate limits, resource limits, retention and alerting. Docker Compose is not a multi-node deployment recipe.

## 2. Identity and data governance
AUTH_MODE=oidc with HTTPS issuer/JWKS URL, audience, RS256 access token containing sub, tenant_id, role, exp, iat, iss, aud. Map tenant/role from trusted IdP groups; avoid user-supplied role claims. SSO acquisition through external client, not built-in redirect. Roles: viewer reads metadata, runs, dashboard; operator adds local task runs/cancels own/feedback; reviewer reviews others' external steps and audit; admin imports, requests connectors, manages schedules, approves others and reads audit. Deployment credentials bind INTEGRATION_TENANT. All tenant roles can inspect metadata and output, not just their department; add data-owner ACLs, role revocation and retention management before live use. Hash-linked audit detects inconsistent edits but not complete rewrite; export/anchor externally to immutable store. Regex masking on text fields is partial; identifiers/metadata may reveal secrets. Restrict to vetted synthetic/public metadata until security/privacy review. Do not import employee, customer, health or other record data. Data residency and vendor terms must be approved.

## 3. Connector onboarding
Salesforce: obtain scoped access token via enterprise-approved OAuth flow; configure HTTPS instance origin and object allowlist. Verify version and permission using a sandbox. Endpoint described in README. Object references become edges; only allowlisted object descriptions are fetched. A reference outside scope is unresolved; not proof of missing object. No flows, Apex or records acquired. ServiceNow: obtain scoped OAuth bearer token and explicit table allowlist. Table API sys_dictionary only; query filters by table and nonempty element, field projection limits the response. Verify ACL visibility, inherited dictionary and target reference names in a test instance. No actual incident or workflow records fetched. Empty/missing/mismatched or >200-field results fail instead of publishing. The model does not establish complete schema coverage: ACLs can silently filter rows. Review completeness before trusting impact results. Changing allowlist means new full snapshot scope; retire references deliberately. Credentials are provisioned externally; renewal and revocation are operational responsibilities.

MCP: deploy approved HTTPS streamable HTTP server, expose only lookup_system_metadata with read-only implementation; configure origin+token and egress restrictions. Review exact query, classification, endpoint and tool; no raw internal data queries. MCP response is unverified and not imported. Real session negotiation may issue multiple protocol messages per logical call. Model: HTTPS compatible endpoint, configured integer microdollar price estimates and positive budget. All pinned snapshots must be synthetic. Review exact scope and generated draft; evidence text treated as untrusted, no external tool invocation. No semantic correctness guarantee. Test real endpoints and access controls before a pilot.

Vendor references: 
- Salesforce REST Describe Global: https://developer.salesforce.com/docs/platform/api-rest/guide/resources-describeglobal.html
- Salesforce sObject Describe: https://developer.salesforce.com/docs/platform/api-rest/guide/resources-sobject-describe.html
- ServiceNow REST query parameters: https://www.servicenow.com/docs/r/api-reference/rest-api-explorer/c_RESTAPI.html

## 4. Workflow and continuous synchronization
Admin imports a full JSON snapshot. View asset, field, declared rule and relationship inventories. New snapshots create changes, not in-place rewrites. Inspect diff. Launch change-impact target using source:key. Output paths show known consumers and source evidence, not a guarantee of runtime blast radius. Use knowledge search for metadata references. Documentation is a draft. Set connector schedules (minimum 300 seconds): worker enqueues each due synchronization, requests independent approval, and advances next time from processing time; missed intervals coalesce. No automatic pre-approved external execution. Pending requests expire by deadline (schedule default 24h). Disable schedules when ownership/authorization changes, review pending runs separately; disabling a schedule stops future creation, not already queued jobs. Cancel runs from detail; a started read-only network call may finish but not publish. Preserve old snapshots for evidence until formal retention process. Retention/garbage collection is not yet provided; add storage quotas.

## 5. Evaluation, performance and cost
Structural eval checks pinned inventory/evidence, valid asset+snapshot references and output presence. Model prose always needs review. Human reviewers provide numeric feedback and notes. Build held-out ground-truth systems and impact paths, benchmark retrieval precision/recall, unsupported claim rate, change detection accuracy, task completion, safety, latency and cost. Use change management release gate and rollback. Dashboard shows logical calls, reserved tokens/cost, mean step latency and status counts. Trace records per attempt; model response records actual provider-reported usage and estimate on success, not independently verified billing. Enforce per-run reservations before external calls; no refund on failure or retry. Provider quotas and billing alarms needed for real spend ceilings. No claim of actual commercial ROI from synthetic data.

Monitor health endpoints, worker heartbeat and external watchdog, backlog age, failed/budget-stopped/needs-review, source freshness, unresolved edges, approval ages, disk, latency and audit integrity. Health ready checks DB only. Proposed pilot goals (not measured): API availability 99.5%, P95 metadata reads <500 ms, queued local steps start within 30s, review external sync within one business day. Set real targets via load testing. Worker lease 120s; retry max three attempts, backoff 2^attempt seconds. Per-request timeout and bounded response size; long streaming may exceed deadline but result cannot commit after deadline. Do not enable external write operations.

## 6. Backup, restore and release rollback
Create approved encrypted backup directory and run python deploy/backup.py data/contextiq.db backups/snapshot.db. Uses SQLite online backup API and integrity check. Copy to encrypted independent storage and perform regular restore drills. For restore: stop both services, preserve original database and WAL/SHM, restore verified backup to fresh file, ensure restricted ACL/permissions, update CONTEXTIQ_DB, start API/worker with network egress blocked, check audit chain and inspect all pending/queued schedule jobs before re-enabling external execution. Do not overwrite a live DB. In Docker use approved maintenance access to persistent volume. Version 1 additive schema startup; no forward migration framework. Future schema changes require explicit migration and rollback plan. Roll back compatible image or restore verified snapshot if incompatible. Define RPO/RTO with owners.

## 7. Troubleshooting and incident response
- 401: expiry, issuer, audience, claimed roles, JWKS fetch; never weaken auth.
- 403/404: role or cross-tenant resource; preserve intentional nondisclosure.
- No metadata: validate JSON source keys, trusted scope and connector allowlist; import correct normalized data.
- Missing edges: inspect source evidence and placeholder target; record missing metadata rather than guess.
- Stuck queued: worker alive? heartbeat, lease, DB disk; don't mutate state manually.
- Connector failure: verify token, instance, TLS, endpoint, ACL and quotas; inspect traces (error details intentionally generic). A scope change invalidates old approval; submit new run.
- Budget stopped: inspect calls/tokens/cost/deadline, request independent approval for new authorized run with justified budget; never simply raise limits without review.
- Audit invalid: stop sensitive operations, isolate and preserve forensic copies; investigate.
- Suspect exposure: stop worker, deny egress, revoke tokens, preserve audit/backup, involve security and privacy officers, determine scope, remediate and reauthorize.

## 8. Production acceptance checklist
[ ] Verify IdP login/token lifecycle and trusted role+tenant mapping; data-owner ACLs and revocation.
[ ] Validate connector authorization, API limits and completeness in Salesforce/ServiceNow sandbox, MCP server and model provider.
[ ] Test browser end-to-end, real container build and cloud staging, dependency and secret scans, load and error injection.
[ ] Add managed Postgres with row-level security and durable broker for HA, migrations, DR, durable observability, admission quotas.
[ ] Threat model model injection, parser and metadata poisoning, credential leakage, cross-tenant boundaries and egress.
[ ] Implement immutable audit export, retention/deletion, encryption and DLP before confidential data.
[ ] Release gates, labeled benchmark suite, SLOs, escalation and business owner signoff.
[ ] Verify dataset ownership and metadata citations; no automated modification to enterprise systems.
