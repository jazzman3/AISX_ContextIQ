# Architecture, state and routing

## Control plane
Browser HTML/CSS/JS talks to same-origin FastAPI. Bearer token stays in memory. Trusted OIDC RS256 access token validates issuer, audience, expiry and role/tenant claims. Authenticated endpoints operate on tenant-filtered SQL. Snapshot ingestion is admin-only; discovery/impact/documentation is admin/operator; external jobs require admin and separate reviewer.

## Data and execution plane
Snapshot is normalized, hashed and appended per tenant+source, with atomic diff. Current graph uses latest version per source; each run stores exact snapshot IDs. Knowledge facts include schemas, owners, declared rules and typed edges. Relationships use direction consumer -> dependency; reverse graph traversal finds affected consumers, handling cycles and recording paths with snapshot evidence. Unresolved targets remain flagged. Lexical scoring provides ranked contextual records; it does not infer undocumented relationships. Agent plan is a predefined ordered list, not arbitrary autonomous tool selection. Every step claims a transactional lease and checkpoint, then runs outside the DB transaction. Commit verifies claim token, deadline and state. External calls reserve resources before dispatch; cancelled/expired operations may complete as read-only requests but cannot publish results. Snapshot sync and step completion commit together. No external write tools.

## Workflow state machine
```mermaid
stateDiagram-v2
 [*] --> queued
 queued --> awaiting_approval: external step
 awaiting_approval --> queued: independent approval
 awaiting_approval --> rejected: reject
 queued --> running: claim
 running --> queued: next step or retry
 running --> completed: local evaluation passes / snapshot committed
 running --> needs_review: quality failure / model or MCP draft
 running --> failed: repeated or configuration failure
 queued --> budget_stopped: deadline
 running --> budget_stopped: limit / deadline
 awaiting_approval --> budget_stopped: deadline
 queued --> cancelled
 running --> cancelled
 awaiting_approval --> cancelled
```

| Condition | Routing |
|---|---|
| Approved metadata import | Validate and store immutable snapshot; compute changes |
| Discovery | Inventory -> retrieve -> declared logic -> evaluate |
| Impact | Reverse graph traversal -> retrieve -> evidence-grounded brief -> evaluate |
| Documentation | Retrieve -> declared logic -> brief -> optional approved model -> evaluate |
| External sync | Independent approval -> scoped read-only calls -> atomic snapshot version |
| MCP lookup | Classified public/synthetic, approval -> fixed read-only tool -> needs_review |
| No matching evidence | Abstain and flag needs_review |
| Scope change / unavailable credentials | Fail closed before call |
| Budget exceeded / deadline | Stop; retain trace and completed checkpoints |
| Error | Retry same step up to three total attempts; no partial publication |

## Budget semantics
max_calls counts logical read-only connector requests or one MCP session/tool operation, not HTTP protocol message count. max_tokens and max_cost_micro are cumulative conservative reservations for model calls (prompt bytes + overhead, output cap; user-configured integer price). Reservations remain consumed on errors and retries. Successful valid provider usage reported separately in model output, no billing reconciliation. Provider misreporting/tokenization/pricing can exceed actual estimated spend, so configure vendor quotas and billing alarms. Deadline includes approval wait and is checked at enqueue/claim/reservation/commit and expiration sweep. No publication after deadline; in-flight network I/O cannot always be preempted. Lease expiry can repeat read-only calls. Multi-node production requires durable broker, managed DB and distributed admission/quotas.
