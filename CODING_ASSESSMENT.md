# Coding Assessment

## Process

### Stage 1 — Async take-home

A scoped problem that mirrors the actual work: design a small backend service with a thin UI, and make some architectural decisions under ambiguity.

**Crucial:** Write a short README explaining your decisions and trade-offs.

### Stage 2 — 60-minute architecture/code review conversation

Walk through the submission together. Topics:

- Why you made certain choices
- What you'd do differently with more time
- How you'd scale it
- Where the bugs would emerge first

---

## Candidate Brief

### Context

We're building a SaaS platform where users generate creative assets by triggering AI workflows behind a clean interface. Users prompt to get outputs like a campaign brief, or various different asset types (different image formats, for example). Behind that, the platform orchestrates one or more AI calls, returns the result, and stores it as an asset they can edit, organize, and share.

**Your task:** design and partially implement a small slice of this system.

Please cap your effort at **~4 hours**. A thoughtful, smaller submission with a clear README beats a sprawling one.

### The problem

Build a backend (**FastAPI**) and a minimal **React UI** for an AI-powered Asset Generation service.

### Core domain

- An **organization** has **projects**. Projects contain **assets**.
- An **asset** is created by running a **workflow**. A workflow is an abstraction the user doesn't see directly — they pick an action like "Generate marketing copy" or "Generate product image", fill in a small form (e.g. topic, tone, length), and the system runs the corresponding workflow.
- Workflows are **async**: they may take seconds to minutes, may fail, may be retried. The user should be able to trigger one, see its status, and view the result when done.
- Assets have **versions**: re-running a workflow on an existing asset (with tweaked inputs) creates a new version, not a new asset.
- Workflows have **cost and latency** — the system should record both per run.

### Required functionality

- **REST API:** list projects, list assets in a project, list available workflow types, trigger a workflow run, poll/fetch run status, fetch the resulting asset and its versions.
- **A workflow registry that's extensible** — adding a new workflow type shouldn't require restructuring. At least **two workflow types** in the submission (they can be mocked — a stub function that sleeps and returns canned output is fine; do **not** spend the budget on actual LLM integration unless trivial). The workflows typically come from a different system/service.
- **One workflow should occasionally fail.** Failed runs should be retryable without losing the user's inputs.
- **A minimal React UI:** pick a project, see its assets, trigger a workflow, watch it complete, view the result.

### Explicitly out of scope

- Auth beyond a hardcoded user
- Real LLM / image API calls
- Real-time updates (polling is fine)
- Production styling
- Deployment

---

## README — most important deliverable

Cover all of the following:

1. **Data model and why** — particularly: how do you model workflows, runs, and the asset-version relationship? Where does workflow input live (on the run? the asset? both)?
2. **The async story** — how runs are executed, how status is tracked, how you'd evolve this past "a background task in the same process"
3. **The workflow abstraction** — how would a teammate add a new workflow type next week? What's the contract?
4. **Trade-offs you made for the time budget** — what you didn't build, what you'd revisit
5. **Multi-tenancy** — one paragraph: how would you enforce org-level isolation as this scales? *(Don't implement it — just describe the approach you'd take.)*
6. **Observability for AI workflows** — one paragraph: in production, what would you instrument to know whether the platform is healthy?

---

## Ground Rules

- **Use AI tools freely** (Claude Code, Cursor, Copilot — whatever you normally use). We'll discuss the code with you live, so use whatever makes you productive.
- **Keep it small.** Not more than 4 hours. We'd rather see one feature done well than four half-done.
- **Tests:** include enough to demonstrate your testing approach. We don't need full coverage.
- **Submission:** a Git repo (GitHub/GitLab) with the README, plus a short Loom or written walkthrough (5 min max) of the parts you're most and least proud of.
