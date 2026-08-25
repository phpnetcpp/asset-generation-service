# Asset Generation Service

A vertical slice of a SaaS platform where users trigger AI workflows to produce creative assets:
FastAPI + SQLite backend, minimal React UI, two mocked workflows, versioned assets, and per-run
cost and latency accounting.

Timeboxed to roughly four hours. The interesting decisions are explained below; the sections
follow the questions in the brief. [WALKTHROUGH.md](WALKTHROUGH.md) is the short tour, including
the parts I am least happy with.

## Running it

Backend (Python 3.11+):

```bash
cd backend
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

Frontend (Node 18+), in a second terminal:

```bash
cd frontend
npm install
npm run dev                     # http://localhost:5173, proxies /api to :8000
```

Tests:

```bash
cd backend && python -m pytest        # 18 tests, ~4 seconds
```

The database (`backend/assets.db`) and two demo projects are created on first start. Interactive
API docs are at http://localhost:8000/docs. `product_image` fails about 35% of the time on
purpose - that is the retry path, not a bug. Tune it with `APP_IMAGE_WORKFLOW_FAILURE_RATE=0`.

## 1. Data model

```mermaid
erDiagram
  Organization ||--o{ Project : has
  Project ||--o{ Asset : contains
  Asset ||--o{ AssetVersion : "append-only content"
  Asset ||--o{ Run : "runs target"
  Run ||--o{ RunAttempt : "one per execution"
  Run |o--|| AssetVersion : "success appends"
```

Six tables in [backend/app/models.py](backend/app/models.py). The four that matter:

**`assets` is identity, `asset_versions` is content.** An asset holds a name, a kind, its project
and the workflow that owns it - no payload at all. Every generation appends a row to
`asset_versions` with a monotonic `version_number`, unique per asset, and nothing is ever updated
in place. That makes "re-running creates a version, not a new asset" a property of the schema
rather than something the application has to remember, and it means history is free: comparing v1
to v3 is a query, not an audit log.

**`runs` is one user intent; `run_attempts` is each physical execution.** This is the decision I
would most want to defend. The obvious alternative - retry creates a new run pointing at its
parent - means the inputs have to be copied forward on every retry, and every read of "what did
the user ask for" has to walk a parent chain to find the original. Splitting the logical request
from its executions makes the awkward requirements fall out for free:

- **Retries cannot lose inputs**, because `POST /api/runs/{id}/retry` takes no body. The inputs are
  already on the run; a retry only inserts another `run_attempts` row. There is no code path in
  which the client re-supplies them, so there is nothing to get wrong.
- **Cost and latency are honest.** Each attempt records its own `latency_ms` and `cost_micro_usd`,
  and the run carries the totals. A run that failed twice before succeeding really did cost three
  upstream calls, and the UI shows exactly that. A failed attempt can still report cost, because a
  503 from a metered image API is often still billed.
- **Status is a denormalised copy** of the latest attempt's status on the run, so listing runs never
  needs a join or a subquery.

**Workflow inputs live on the run, and only on the run.** A version references the run that
produced it, so "what inputs produced v2" is a single join, and there is no second copy to drift
out of sync. The API surfaces that join as `version.inputs` so the UI does not have to know. The
tempting alternative is to snapshot inputs onto the version as well; I would only do that once
runs become subject to a retention policy, at which point the version needs to survive the
deletion of its run.

Two smaller choices worth calling out. Inputs stored on a run are the **validated** model dump, not
the raw request body, so defaults are materialised at trigger time and a retry replays exactly what
ran rather than whatever the client happened to send. And money is stored as integer **micro-USD**,
because a float column for currency is a bug waiting to be discovered in the billing report, and
SQLite has no real decimal type.

**Workflows are not a table.** They are code, in a registry keyed by slug, and rows reference them
by string. Workflow definitions in this domain come from another system and change on their
deploy cycle, not by a row edit; a `workflows` table would need to be kept in sync with the code
that actually runs, and would tempt someone into editing a definition that historical runs still
reference. The trade-off is that no foreign key protects `runs.workflow_slug` - deleting a
workflow class orphans old runs. I would handle that with a "deprecated but resolvable" flag in
the registry rather than a table.

One deliberate rough edge: assets are created **eagerly**, at trigger time, before the workflow
has produced anything. So a first attempt that fails leaves an asset with zero versions. I chose
that so a generation is visible in the UI the moment it is triggered and its failure has somewhere
to live; the UI badges such an asset as generating or failed, and `version_count == 0` reads as
"never succeeded". Creating the asset lazily on first success would avoid the empty shell but would
make a failed first run homeless.

## 2. The async story

```mermaid
sequenceDiagram
  participant UI as React
  participant API as FastAPI
  participant DB as SQLite
  participant Q as JobQueue
  participant W as Worker
  UI->>API: POST /api/runs
  API->>DB: insert run + attempt (queued)
  API->>Q: enqueue(run_id)
  API-->>UI: 202 run (queued)
  loop every 1s until terminal
    UI->>API: GET /api/runs/{id}
  end
  Q->>W: run_id
  W->>DB: claim attempt (running)
  W->>W: workflow.execute(...)
  W->>DB: attempt result + asset_version + cost/latency
```

Triggering a run does no work on the request path: it writes the run and its first attempt, hands
the id to a queue, and returns `202` with the run in `queued`. Workers are a fixed pool of asyncio
tasks started in the FastAPI lifespan ([worker.py](backend/app/runner/worker.py)) draining a
bounded `asyncio.Queue`. The UI polls `GET /api/runs/{id}` once a second and stops when the run is
terminal. Polling is genuinely the right call at this scale: one in-flight run per user, and the
run row is the same thing a websocket would push.

I used a queue plus a worker pool rather than FastAPI's `BackgroundTasks` for three reasons that
all show up early in production: concurrency is **bounded**, so a burst of triggers cannot open
more upstream connections than we intend to pay for; the queue is **bounded**, so a backlog applies
backpressure instead of eating memory; and `enqueue` is a **single-method seam**
([queue.py](backend/app/runner/queue.py)) which is exactly where a real broker slots in.

That seam is load-bearing rather than decorative. The test suite binds `InlineJobQueue`, which
executes the run during `enqueue`, so tests exercise the real routes, executor and models but come
back with the run already finished - no sleeping, no polling, no flakiness. Production binds
`InMemoryJobQueue`. Nothing else differs between the two wirings
([main.py](backend/app/main.py), [conftest.py](backend/tests/conftest.py)).

Two details in the executor ([executor.py](backend/app/runner/executor.py)) are there because of
how this breaks in practice. It touches the database twice - once to claim the attempt, once to
record the outcome - and never holds a session open across the workflow call, because a
minutes-long await pinning a connection is what turns a slow upstream into a database outage (on
SQLite, immediately). And claiming is conditional: if the latest attempt is not `queued`, the
executor logs and returns. At-least-once delivery is the normal case for every real queue, and a
duplicate delivery must not bill us twice.

**How this evolves.** Same `JobQueue` interface, Celery or SQS or Temporal behind it, and the
workers become their own process (or their own deployment, scaled on queue depth rather than HTTP
traffic). Three things then need real answers that I stubbed here: crash recovery, which today is
a startup sweep marking anything non-terminal as failed with a retryable message - a durable queue
would instead re-deliver on lease expiry, with a heartbeat on the attempt row; idempotency, where
the conditional claim would become a `SELECT ... FOR UPDATE` or a compare-and-swap on attempt
status, since two workers can otherwise claim the same attempt in the window between read and
write; and automatic retry with backoff for transient failures, which today is entirely
user-initiated. Long-running workflows would also want cancellation and progress, both of which
are new columns on the attempt rather than a new design. The database itself would move to
Postgres before any of that, since SQLite's single writer is the real ceiling here, not the queue.

## 3. The workflow abstraction

A teammate adds a workflow by writing one file and touching nothing else - no registry edit, no
API change, no frontend change. The contract is
[backend/app/workflows/base.py](backend/app/workflows/base.py):

```python
@registry.register
class TranslateCopyWorkflow(WorkflowDefinition[TranslateInputs]):
    slug = "translate_copy"          # stable; stored on runs and assets
    name = "Translate copy"          # what the user picks in the UI
    description = "..."
    kind = AssetKind.TEXT
    input_model = TranslateInputs    # pydantic model: validation *and* the UI form
    timeout_seconds = 20.0

    def asset_name(self, inputs: TranslateInputs) -> str:
        return f"{inputs.language}: {inputs.source_text[:40]}"

    async def execute(self, inputs: TranslateInputs, ctx: RunContext) -> WorkflowResult:
        ...
        return WorkflowResult(content={...}, cost_micro_usd=2_400)
```

Drop that in `app/workflows/`, and `load_workflows()` imports it by package discovery at startup.
The obligations of each side are explicit:

- **The workflow owns its input schema.** `input_model` is used to validate the trigger request
  (422 with per-field details on failure) and is published as JSON Schema by
  `GET /api/workflows`. The React form is generated from that schema
  ([TriggerForm.tsx](frontend/src/components/TriggerForm.tsx)), so a new workflow appears in the UI
  with its own fields, enums, defaults and placeholders without a line of frontend work. This is
  the part of the design I am happiest with: it is what makes "extensible" true rather than
  aspirational.
- **The workflow reports cost; the runner measures latency.** Only the workflow knows what it
  called upstream. Nothing should be trusted to time itself.
- **`content` is opaque to the platform.** It is stored verbatim as the version payload. The UI
  switches on `content.format` and falls back to showing raw JSON for a shape it does not know, so
  a new workflow degrades to "visible but unstyled" rather than a blank panel.
- **Failure is explicit.** Raise `WorkflowFailure` (optionally with the cost of the doomed call)
  for an expected, retryable problem and the message is shown to the user. Anything else escaping
  `execute` is logged as a bug and fails the attempt with a generic message. Either way the worker
  survives and the run is retryable.
- **`RunContext` is deliberately narrow**: ids and settings, no database session, no request. A
  workflow that cannot reach the database cannot corrupt it, and the signature does not change
  when execution moves out of this process.

Both included workflows are mocked - they sleep and return canned output, and `product_image`
raises a 503 at a configurable rate so the retry path is exercised end to end. The failure rate is
config, not chance, so no test depends on randomness. In production these classes would be thin
adapters over the real workflow service; the registry is the boundary where that indirection lands.

## 4. Trade-offs for the time budget

What I deliberately did not build, and what I would revisit first:

- **No real queue, no migrations, no Postgres.** SQLite with `create_all` at startup. This is the
  first thing to change: SQLite's single writer, not the design, is what fails under concurrency.
- **Retries are user-initiated only.** No automatic retry with backoff, no dead-letter path, no
  attempt cap. Cheap to add on top of `run_attempts`; the model does not need to change.
- **No cancellation and no progress reporting.** Both are new attempt columns plus a cooperative
  check in the executor, but neither is demonstrable in four hours.
- **Crash recovery is a startup sweep**, described above, rather than leases and heartbeats.
- **No pagination, filtering or search.** Asset and run lists are unbounded queries, and version
  counts are computed in Python from eagerly-loaded relationships. Fine for demo volumes, wrong at
  a thousand assets per project.
- **No authentication.** A hardcoded user in [seed.py](backend/app/seed.py), read through one
  dependency, and every query is already scoped by `org_id`.
- **Tests cover the domain, not the UI.** 18 backend tests: versioning, failure and retry
  preserving inputs, cost and latency aggregation, duplicate delivery, crash recovery, input
  validation, project scoping, and one run through the real worker pool. No React tests - with the
  app this thin, a Playwright pass over the real flow would buy more than component tests, and
  neither fits the budget.
- **The UI is functional, not polished.** No optimistic updates, no toasts; errors render as plain
  text. A second in-flight run replaces the first in the run panel rather than showing a queue.

**Where the bugs would emerge first.** Concurrent runs on the same asset: version numbers are
derived with `max(version_number) + 1`, so two runs finishing simultaneously race. The unique
constraint on `(asset_id, version_number)` turns that into a failed, retryable attempt rather than
silent corruption, which is the behaviour I want, but the fix is to let the database allocate the
number. Second, the conditional claim in the executor is read-then-write rather than atomic, so
two workers could in principle claim the same attempt. Third, the polling UI has no jitter or
backoff, which is invisible with one user and unpleasant with a thousand tabs open.

## 5. Multi-tenancy

Every tenant-scoped table already carries `org_id`, and every query in
[routes.py](backend/app/api/routes.py) filters on the caller's org and returns `404` rather than
`403` for a row in another tenant, so a probe cannot confirm that an id exists. That is
convention enforced by code review, which is not good enough as the team grows: the failure mode is
one forgotten `WHERE` clause in one endpoint, and it leaks another customer's assets. Scaling this,
I would push isolation below the application - Postgres row-level security with the org id set as a
session variable at connection checkout, so an un-scoped query returns nothing instead of
everything, plus a base query helper that no handler can bypass. I would carry the org id through
the queue into the worker, where the same policy applies (a background job is the easiest place to
forget the tenant filter), tag every log line, metric and trace with it, and add a test that a
second seeded org cannot reach the first org's assets through any endpoint. For customers who
demand it, the same schema supports a database-per-tenant deployment; sharding by org keeps the
noisy-neighbour blast radius small either way.

## 6. Observability for AI workflows

The health question for this platform is not "is the API up", it is "are users getting good assets
at a sane cost", so I would instrument the run as the primary unit. Per workflow slug and per org:
success rate, failure rate broken down by cause (upstream 5xx, timeout, invalid output, unexpected
exception), attempts per successful run, latency as a distribution rather than a mean since p99 is
what users feel, cost per run and cost per successful asset, and queue depth plus time-to-start,
which is the metric that tells you whether workers are keeping up before users start complaining.
The tables here already hold the raw material - `run_attempts` is an event log with cost, latency,
status and error per execution - so the first step is emitting it as structured events with
`run_id`, `attempt_number`, `workflow_slug` and `org_id` on every line, and tracing a run end to
end so the queue wait and the upstream call are separate spans. Alerts I would actually page on:
success rate for a workflow dropping below its baseline, queue depth or time-to-start growing,
cost per run stepping up (usually a prompt or model change), and any rise in unexpected exceptions
as opposed to expected upstream failures. Beyond system health there is output quality, which
metrics cannot see: I would sample generated assets for review, and treat user behaviour - retries
without changing inputs, regenerating repeatedly, deleting a fresh asset - as the signal that
output is technically successful but not good.

## API

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/api/me` | Hardcoded user and org |
| `GET` | `/api/workflows` | Slug, name, kind and JSON Schema of inputs |
| `GET` | `/api/projects` | Org-scoped, with asset counts |
| `GET` | `/api/projects/{id}/assets` | Includes version count and latest run status |
| `GET` | `/api/assets/{id}` | Asset with all versions, newest first, plus the inputs behind each |
| `GET` | `/api/assets/{id}/runs` | Run history for an asset |
| `POST` | `/api/runs` | Trigger. Omit `asset_id` for a new asset, pass it to add a version. `202` |
| `GET` | `/api/runs/{id}` | Poll target: status, attempts, cost, latency |
| `POST` | `/api/runs/{id}/retry` | No body. Failed runs only, else `409`. `202` |

## Layout

```
backend/
  app/
    main.py            app factory, lifespan, error handlers
    models.py          SQLAlchemy models
    schemas.py         request/response models
    config.py db.py errors.py seed.py
    api/               routes.py, deps.py (session, settings, queue, current user)
    workflows/         base.py (the contract), registry.py, two mocked workflows
    runner/            queue.py (the seam), executor.py, worker.py
  tests/               conftest.py + workflow, asset and run suites
frontend/
  src/                 App.tsx (state + polling), api.ts, types.ts, components/
```
