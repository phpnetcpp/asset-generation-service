# Walkthrough

A five-minute read of what I built, what I'd defend, and what I wouldn't. The reasoning behind the
design lives in [README.md](README.md); this is the honest tour.

## The shape of it

`POST /api/runs` validates the inputs against the chosen workflow's schema, writes a run and its
first attempt, hands the run id to a queue, and returns `202` with the run in `queued`. A pool of
asyncio workers picks it up, executes the workflow, and on success appends a row to
`asset_versions`. The UI polls `GET /api/runs/{id}` once a second and stops when the run is
terminal. Failure records the error on the attempt and leaves the asset without a new version;
`POST /api/runs/{id}/retry` appends another attempt.

Try it in this order: generate marketing copy, hit **New version** and change the tone (same asset,
v2), then generate a product image until one fails and retry it until it succeeds. The attempts
table shows per-attempt cost and latency, including the cost of the failed calls.

## Most proud

**Runs and attempts are separate tables.** A run is one user intent and holds the inputs; each
physical execution is a `run_attempts` row. This is what makes the retry requirement disappear
rather than get solved: the retry endpoint takes no request body, because the inputs are already on
the run, so no code path exists in which a client could fail to re-send them. Cost and latency also
become honest for free — a run that failed twice before succeeding carries the sum of three
upstream calls, which is exactly what we were billed.

**The queue seam earns its keep in the test suite.** `JobQueue` is one method wide. Production binds
an in-process worker pool; the tests bind `InlineJobQueue`, which executes during `enqueue`, so
every test drives the real routes, executor and models but returns with the run already terminal —
no sleeps, no polling, no flakes. The same seam is where Celery or Temporal would land. An
abstraction that is used twice today is worth more than one justified only by a future.

**The UI form is generated from the workflow's JSON Schema.** A workflow declares a pydantic input
model; the API publishes `model_json_schema()`; React renders fields, enums, defaults, placeholders
and required markers from it. Adding a workflow type is one backend file and zero frontend changes.
That is the difference between an extensible registry and a registry that merely claims to be.

**Assets are identity, versions are content.** Versions are append-only with a unique
`(asset_id, version_number)`, so "re-running creates a version, not an asset" is a schema property.
Inputs live only on the run, and a version reaches them through its `run_id`, so there is no second
copy to drift.

## Least proud

**Assets are created eagerly, at trigger time.** A first attempt that fails leaves an asset with
zero versions — a named, contentless shell. I chose it so a generation is visible immediately and a
failure has somewhere to live, and the UI badges it as generating or failed, but I would revisit
whether an asset should exist before it has ever held content.

**Asset names never change.** The name comes from the first run's inputs and is then frozen, so a v2
about a different topic keeps the old name. Naming probably belongs to the user, or should follow
the latest version, and right now it belongs to whoever ran the workflow first.

**Both concurrency guards are read-then-write.** Version numbers are allocated with
`max(version_number) + 1`, and the executor's duplicate-delivery check reads the attempt's status
before writing it. Neither is atomic. The unique constraint turns the first into a failed,
retryable attempt rather than corruption, and the second is harmless with an in-process queue that
delivers once, but both need database-side answers on Postgres: allocate the version number in the
insert, and claim the attempt with `UPDATE ... WHERE status = 'queued' RETURNING`.

**Workers share the event loop with request handlers.** The mocked workflows only `await
asyncio.sleep`. A real one doing a CPU-bound encode or calling a synchronous SDK would stall every
in-flight request in the process. Out-of-process workers fix it properly; `asyncio.to_thread` is the
stopgap.

**Crash recovery is a sweep, not a lease.** On startup, anything left non-terminal is marked failed
with a retryable message, because the in-memory queue does not survive a restart. It is honest and
it is not what I would ship — a durable queue would re-deliver on lease expiry, with a heartbeat on
the attempt row.

## What I deliberately skipped

SQLite instead of Postgres, no migrations, no real broker, no automatic retry with backoff, no
cancellation or progress, no pagination, no auth beyond a hardcoded user, no React tests. Each is
named in the README's trade-offs section with what I'd do instead. The one I would fix first is
Postgres: SQLite's single writer, not the design, is the ceiling here.

## Tests

18 backend tests, about four seconds: asset versioning, a failed run leaving no version, retry
preserving inputs byte-for-byte, cost and latency aggregation across attempts, duplicate queue
delivery being a no-op, crash recovery, per-field input validation, and project scoping. Most run
on the inline queue; one drives the real worker pool so the wiring that actually ships is covered
too. No frontend tests — with the UI this thin, an end-to-end pass over the real flow would be
worth more than component tests, and neither fitted the budget.
