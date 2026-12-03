# Agentic Founder Council

[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-pytest-0A7EA4)](tests)

A production-oriented reference implementation of a five-agent startup executive council. CFO, COO, CMO, CPO, and CEO Strategy produce a daily brief with typed contracts, explicit handoffs, drift and data-gap checks, and a per-session cost ceiling.

The council runs on [Agno](https://github.com/agno-agi/agno). Live model calls are optional. `--dry-run` executes the full path on a fictional sample company and does not need API keys.

## Architecture

```mermaid
flowchart TB
  tools["Tools: Calendar, Notion, Slack, Metrics"]
  agents["CFO, COO, CMO, CPO, CEO Strategy"]
  inbox["Handoff Inbox"]
  drift["Drift and Gap Engine"]
  cost["Cost Tracker"]
  orch["Daily Brief Orchestrator"]
  out["Slack and API"]

  tools --> agents
  agents --> inbox
  agents --> drift
  agents --> cost
  inbox --> orch
  drift --> orch
  cost --> orch
  orch --> out
```

Tools are read before any agent speaks. Functional seats draft from those results. Handoffs land in a JSON inbox. CEO Strategy runs last, with peer briefs and open handoffs, and resolves conflicts such as growth spend versus runway. The orchestrator then suppresses metrics whose sources are missing or stale, compares the run with recent briefs, and writes one Markdown and JSON `DailyCouncilBrief`.

## Engineering patterns

- **Typed contracts.** Every seat returns an `AgentBrief` (`ActionItem`, `RiskFlag`, `MetricSnapshot`, `ConfidenceLevel`). `parse_agent_brief` rejects payloads that claim high confidence while listing data gaps.
- **Inter-agent handoffs.** A `HandoffMessage` names the source role, target role, priority, and status. The inbox dedupes an open subject so the same runway alert is not filed twice, and status moves are one-way (`pending` → `acknowledged` → `resolved`).
- **Drift and gap detection.** Drift flags a blocker that reappears, a priority set that moves, and an action that is still open. Gaps fire when a required tool is absent, failed, or older than its freshness window. Blocked sources cannot contribute metric snapshots.
- **Cost guardrails.** Each run records input and output tokens. A configurable price table converts them to USD and warns when the session reaches its ceiling. Unknown models stay unpriced instead of being given a made-up rate.
- **Dry-run testability.** Missing provider keys fall back to deterministic drafts. Tests and `python -m orchestrators.daily_brief --dry-run` never call a model or a third-party API.

## Layout

```text
lib/                 contracts, handoffs, drift, gaps, cost, brief state
agents/              Agno factory plus CFO, COO, CMO, CPO, CEO Strategy
tools/               calendar, Notion, Slack, and metrics adapters
orchestrators/       daily brief coordination and CLI
app/                 settings, FastAPI, cron entrypoint
tests/               offline pytest suite
```

## Quickstart

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
```

`pip` works the same way: `python -m venv .venv && pip install -e ".[dev]"`.

Copy the placeholder env file only when you are ready to connect a provider. Empty and example values are treated as unset.

```bash
cp .env.example .env
python -m orchestrators.daily_brief --dry-run
pytest
ruff check .
```

`--json` prints the same brief as JSON. `--publish` attempts Slack delivery. In dry-run mode the publisher returns a preview and does not call Slack.

Live models need the matching extra, then a real key in the environment:

```bash
pip install -e ".[openai]"    # or ".[anthropic]"
```

`MODEL_PROVIDER` (`openai` or `anthropic`), `MODEL_ID`, `DAILY_BUDGET_USD`, `SLACK_CHANNEL`, and `STATE_DIR` override the defaults. They are optional and are not secrets.

### HTTP

```bash
founder-council-api
curl -s localhost:8000/health
curl -s -X POST 'localhost:8000/brief/run?dry_run=true'
curl -s localhost:8000/handoffs
```

`POST /brief/run` accepts `dry_run` and `publish`. Without credentials, a live request falls back to the deterministic brief instead of failing.

### Cron and Docker

```bash
DRY_RUN=true founder-council-cron
docker build -t founder-council .
docker run --rm -p 8000:8000 founder-council
```

The image listens on port 8000 and stores council state in `/data/state`. A scheduled container can override the command with `founder-council-cron`.

### Metrics table

The built-in warehouse adapter reads SQLite only:

```sql
CREATE TABLE metrics (
    name TEXT PRIMARY KEY,
    value REAL,
    unit TEXT,
    source TEXT
);
```

Pass `DATABASE_URL=sqlite:///path/to/metrics.db`, or supply your own reader callable for a warehouse or SaaS source. Calendar live mode accepts a Google Calendar-shaped `events.list` payload. Notion live mode uses the official search API. Neither adapter invents numbers when it is unconfigured.

## License

MIT. See [LICENSE](LICENSE).
