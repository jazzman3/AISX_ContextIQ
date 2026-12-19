# AISX ContextIQ
**Enterprise System Intelligence, Agent Harness & IT Modernization Platform**

ContextIQ discovers and documents approved enterprise systems, tracks versioned context, analyzes change impact, and executes bounded multi-step agent workflows. This is an operational, **production-oriented single-node reference implementation**, not a certified enterprise deployment. It does not scan networks, retrieve enterprise business records, modify external systems or execute arbitrary model-generated tools. Default agents are deterministic, with optional synthetic-only model drafting.

ContextIQ would complement WorkflowIQ, TransformIQ and your Enterprise AI Operating System while demonstrating specialized capabilities applicable to enterprise IT modernization and AI-powered systems discovery. Integration contracts are proposed; no cross-product services are bundled or connected.

## Quick start (Windows/macOS/Linux)
From the extracted repository root, use Python 3.12:
```sh
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m contextiq.demo credentials
python -m contextiq.launch seed
```
The credentials command generates a private .env and prints randomly generated admin, operator, reviewer and viewer tokens. Keep them private. Seed creates an eight-asset synthetic enterprise graph and three sample runs. Start two terminals using the activated environment:
```sh
python -m contextiq.launch api
```
```sh
python -m contextiq.launch worker
```
Open http://127.0.0.1:8000 and paste an admin token. Refresh the overview after processing. Explore the catalog and graph, inspect a system, run impact on enterprise:crm, and review evidence, trace and documentation. Use a different reviewer token for any external connector approval. Stop services with Ctrl+C.

## Docker Compose (local alternative)
Create .env using credentials command first, then:
```sh
docker compose up -d --build
docker compose exec api python -m contextiq.demo seed
docker compose logs --tail=100 api worker
```
Port 8000 binds to localhost; named persistent volume. Use docker compose down to stop (never -v unless intentionally deleting data). Docker build provided but not executed here.

## Proposed architecture
```mermaid
flowchart TD
 U[IT intelligence dashboard / graph / harness] --> A[FastAPI / tenant RBAC]
 I[Trusted OIDC identity provider] --> A
 A --> D[(Versioned snapshots / durable SQLite WAL)]
 D --> W[Worker: leases / state / retries]
 W --> P{Approval and budget gate}
 P --> S[Salesforce describe / ServiceNow dictionary / MCP / optional LLM]
 P --> K[Inventory / retrieval / logic / impact / documentation]
 S --> D
 K --> G[Dependency and knowledge graph from pinned snapshots]
 G --> E[Structural evals / traces / evidence / feedback]
 E --> D
 D --> U
```

## Requested modules
| Module | Reference implementation |
|---|---|
| Enterprise System Discovery | Authorized JSON metadata ingestion and scoped enterprise connectors; asset catalog |
| Enterprise Metadata Intelligence | Typed schemas, field names/types/references, ownership, criticality and declared logic |
| System Dependency Graph | Consumer-to-dependency edges; graphical browser workspace and full relationship table |
| Enterprise Knowledge Graph | Typed contextual facts, system relationships and evidence references |
| Business Logic Discovery | Extract explicit rule declarations and workflow indicators; no inferred runtime execution |
| Context Synchronization | Version hashes, no-op identical import, asset/edge changes, interval schedules |
| Salesforce Gateway | Authorized HTTPS sObject Describe for 1-10 configured objects; no data records |
| ServiceNow Gateway | Authorized HTTPS sys_dictionary Table API fields for 1-10 configured tables; no incident data |
| Agent Harness | Predefined multi-step task plans and fixed read-only tool dispatch |
| Persistent Agent State | Transactional cursor, pinned snapshot versions, outputs, approvals and claim leases |
| Failure Recovery | Three attempts, bounded delay, lease recovery, idempotency and stopping conditions |
| Multi-Agent Orchestration | Specialized sequential inventory, retrieval, logic, impact, documentation and eval steps |
| Enterprise RAG | Lexical retrieval from approved snapshots; evidence IDs, versions and excerpts |
| MCP Gateway | Fixed streamable HTTP tool lookup_system_metadata; tenant binding, classification and approval |
| Change Impact | Cycle-safe reverse graph traversal, affected counts, criticality and evidence paths |
| Documentation Intelligence | System briefs and metadata citations; optional synthetic-only LLM drafts |
| Agent Evaluation | Structural checks, evidence verification, abstention and independent human feedback |
| Tracing and Observability | Per-step attempts, latency, reserved usage/cost, errors and worker heartbeat |
| Security and Governance | OIDC/RBAC, tenant scope, independent approval, scope binding, redaction and audit chain |
| Agent Cost Control | Persistent logical call, token and cost reservations, hard deadline on database publication |
| Executive Dashboard | Asset/risk inventory, changes, execution/approval metrics and reserved cost |

## Workspaces
Overview, system inventory, dependency/knowledge graph, change history, knowledge search, agent harness, approvals, integrations and governance. The graph displays up to 36 assets; the relationship table and impact algorithm use the complete current graph. Source limits: 12 sources/tenant, 250 assets and 1,000 edges/source, 200 fields/asset, 2 MB HTTP request. Output impact paths capped at 100 affected assets; total count is computed across all known reachable nodes. Unresolved edges are explicit, not silently filled.

## Metadata contract
Import `examples/enterprise_snapshot.json` via the Inventory page or POST /api/snapshots. Every source has an immutable full snapshot. Asset IDs are source:key. Edges start at an asset belonging to the source and point to a dependency (possibly unresolved). Declare business rules with evidence as plain text; import trusted configuration metadata only. Snapshot source names Salesforce and ServiceNow are reserved for connector publication. Same normalized content returns same snapshot ID; changed content adds a new version and records additions, modifications, removals and edge changes. Source removal from an imported full snapshot is interpreted as removal from that source inventory, not proof that the real asset was deleted. Runs pin current snapshot IDs at enqueue. New synchronization does not mutate older run evidence.

## Configuring enterprise integrations
Copy .env.example and set real identity issuer, audience and JWKS HTTPS URL, then set INTEGRATION_TENANT. All deployment-level connector credentials are restricted to that tenant. OIDC bearer access tokens are acquired via external enterprise SSO client/identity proxy, not interactive OAuth redirect in ContextIQ. Role claims are trusted from the identity provider.

- SF_URL: instance HTTPS origin. SF_TOKEN: authorized read-only access token. SF_VERSION: configurable API version; sample v61.0, confirm supported version. SF_OBJECTS: comma-separated object API names, max 10. Calls GET /services/data/{version}/sobjects/{object}/describe/; extracts names, labels, field types, nillability and references. Requires metadata visibility; no SOQL/data calls. Descriptions capped at 200 fields; fails closed for empty/oversized/incorrect response. Does not extract Flow/Apex logic or runtime lineage.
- SN_URL: instance HTTPS origin. SN_TOKEN: authorized read-only access token. SN_TABLES: max 10 approved table names. Calls GET /api/now/table/sys_dictionary with explicit query, projected fields and 201 result cap. Refuses empty/oversized or mismatched table results; ACL filtering, reference display values and inherited fields can make dictionary coverage incomplete. No workflow/Flow Designer or script extraction; import separately approved normalized configuration. Validate scope against actual instance. No incident rows accessed.
- MCP_URL/MCP_TOKEN: approved HTTPS streamable HTTP endpoint, fixed lookup_system_metadata(query) read-only tool. Explicit public/synthetic query classification and independent approval required. Output not promoted into graph automatically. Stdio protocol fixture included; live remote gateway not tested.
- LLM_URL/API_KEY/MODEL: optional full HTTPS chat-completions endpoint; only all-synthetic pinned snapshots can be sent, after approval. Pricing inputs must be positive integer microdollars per token. Model prose always marked needs_review. No internal metadata sent to LLM. Context classification is supplied by administrator and must be verified; regex masking is not complete DLP.

All external paths require admin launch and independent reviewer approval. Snapshot publication is atomic: partial connector results do not replace prior metadata. Approved scopes bind origin, allowlist, tool/model and pricing to the run. Credentials are never included in run evidence. See docs/OPERATIONS.md.

## API examples and tests
Use Authorization: Bearer <token>, Idempotency-Key for POST /api/runs. GET /api/schema returns OpenAPI schema to authorized users. GET /health/live, /health/ready for process and database. Worker health is visible on dashboard.
```sh
python -m unittest discover -s tests -v
node --check contextiq/static/app.js
```
API examples in examples/requests.sh. CI builds container and runs tests on push/PR. Test result evidence in docs/TEST_RESULTS.txt.

## Boundaries and production readiness
SQLite single-node WAL; no managed HA database/broker, full data-owner ACL, SSO redirect/refresh, queue rate limit, immutable retention, full DLP, runtime code analysis, semantic benchmark or exact billing guarantee. All users with a tenant role can inspect redacted metadata in that tenant: implement department/resource permissions and retention/deletion before real data. Live Salesforce, ServiceNow, hosted MCP, model, enterprise IdP, browser, cloud deployment and load/failure acceptance are required. No real client data, actual external deployment, certified controls or commercial impact claimed.
