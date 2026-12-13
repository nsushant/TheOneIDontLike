# Campaign Planner

Campaign Planner turns a client brief into a reviewable recommendation for where to allocate the next campaign budget, what creative to change, and what to test.

This repository is the product workspace. The December hackathon checkout remains separate; its SQLite databases and sample requests are used as synthetic demo data through the read-only, point-in-time query agent.

## Product direction

The first release is an agency decision desk with four steps:

1. Import campaign evidence and define approved markets, budgets, outcome definitions, and guardrails.
2. Paste a client email and extract a structured request with exact source quotes.
3. Review and correct the request before any allocation is calculated.
4. Generate a cited plan with allocations, creative recommendations, proposed tests, uncertainty, and an exportable approval record.

See [`docs/product-brief.md`](docs/product-brief.md) for user needs, workflow, product boundaries, and delivery stages.

## Run the local preview

From the project directory, start the standalone preview with Python 3.10 or later:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-preview.txt
FIELDNOTE_MODE=preview .venv/bin/python -m uvicorn product.app:app --reload --port 8001
```

Open [Fieldnote](http://127.0.0.1:8001), select **Load sample brief**, review the saved fields, then select **Build campaign plan**. The preview has one fictional campaign, a fixed evidence cutoff, a scripted plan, and working brief and CSV downloads. If you edit the sample inputs, the preview returns a validation response. Reload the sample to build its plan. The preview uses zero model calls. It starts automatically when the engine checkout is absent.

The current frontend is in `product/static/index.html`. Use the same origin during development or proxy requests to Uvicorn from the frontend dev server. The browser only needs the product API. [Interactive API docs](http://127.0.0.1:8001/docs) · [OpenAPI schema](http://127.0.0.1:8001/openapi.json).

| Route | Frontend use |
|---|---|
| `GET /api/health` | Read `mode` to distinguish `preview` and `engine`. |
| `GET /api/demo-cases` | Populate the case selector with saved briefs and dates. |
| `GET /api/demo-context` | Send `case_id` and `as_of` to load evidence and available placements. |
| `POST /api/extract` | Send `email`, `evidence_case_id`, and `as_of` to receive editable request fields. |
| `POST /api/plan` | Send the same identifiers and email, the reviewed `fields`, and `approve_for_planning: true`. Read `plan`, `usage`, and `output_csv` from the response. |

## Run the planning engine

The demo needs the sibling challenge checkout at `../hackerrank-orchestrate-december26` or a path set in `CAMPAIGN_ENGINE_ROOT`. It uses sample client requests and a synthetic SQLite account, with a read-only evidence snapshot shown separately for settled, pending, and contextual records. It uses only the Gemini Developer API: intake extraction, planning extraction and verification, and relevant creative inspection all use `gemini-3.5-flash-lite`. Model calls require an explicit checkbox and button click at each stage. The demo does not fall back to OpenAI or a paid model when Gemini quota is exhausted. Google lists this model on the free tier, but whether a call is free depends on the API project's billing configuration and current limits. If this model is unavailable to your key, `GEMINI_MODEL=gemini-3.1-flash-lite` selects a second listed free-tier model after you restart the server; the app never makes an automatic fallback call.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export GEMINI_API_KEY="..."
FIELDNOTE_MODE=engine .venv/bin/python -m uvicorn product.app:app --reload --port 8001
```

Open http://127.0.0.1:8001. Set the key in the same terminal that starts Uvicorn; do not paste it into the website. This is a synthetic-data prototype, not a customer deployment: it has no authentication, tenant isolation, customer data connector, or durable job store. Do not enter real client information. The product brief lists those production requirements.

## Model use and offline checks

- **Load sample brief** opens the saved structured fields directly. **Enter fields manually** opens an editable draft for a custom brief. Both paths use zero model calls at intake. Planning still interprets and verifies the brief and campaign rules.
- **Extract request fields** uses up to one Gemini call for custom prose. Planning allows up to seven outbound calls and reserves up to 6,986 output tokens across interpretation, verification, and relevant creative inspection. Provider-reported input and output tokens, attempted outbound calls, and cache hits are available by stage in the plan response under `usage.provider_usage`.
- The server can replay an identical completed Gemini response for up to one hour. The cache holds up to 256 responses per worker in memory. It matches the API key, model, prompt, schema, generation settings, and asset bytes by hash. Planning still runs the evidence lookup, solver, and deterministic checks on each request. A fresh worker or changed inputs can require new calls.
- For fresh requests, planning sends compact instructions with the full source brief and client question. The verifier receives populated interpretation fields and repair notes. Compared with the previous product prompts, an offline comparison across the historical benchmark reduced UTF-8 prompt and schema bytes by 24.8% for 329 unique extraction requests and 16.3% for 84 saved drafts used as verifier inputs. These measurements cover the first attempt at each stage. Actual token use and interpretation quality require a live model comparison.

Run the local tests without a live API key. The suite exercises all sample drafts and replays a mocked Gemini response through the actual planning endpoint.

```bash
.venv/bin/python -m pip install httpx
.venv/bin/python -m unittest product.tests.test_preview -v
FIELDNOTE_MODE=engine .venv/bin/python -m unittest product.tests.test_gemini -v
```
