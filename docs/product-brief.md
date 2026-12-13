# Campaign Planner — Product Brief

## Product promise

Help marketing teams turn a client request and their campaign evidence into a defensible next-budget plan. Every recommendation should answer:

- What should receive budget, in which approved market, and how much?
- What evidence supports that choice, and what was known at the decision cutoff?
- What creative element should be kept, edited, or created?
- What result would change the recommendation?
- What remains uncertain or needs human review?

The product recommends and documents decisions. It does not place media spend in its first release.

## First user and job

The first pilot is an agency strategist who receives budget requests by email and prepares allocation recommendations across several client accounts. The participant selected this customer type. Their current job combines interpreting prose, finding the right campaign data, reconciling limits, comparing creatives, and writing a client-ready plan.

The first release should reduce that work while keeping the strategist in control. It should make a plan faster to review, easier to defend, and harder to produce with an unnoticed constraint or stale result.

## Main workflow

### 1. Connect the campaign evidence

An administrator imports or connects campaign briefs, spend and delivery data, outcome reports, secondary metrics, approved scopes, ad limits, A/B assignments, and creative files. The app maps client terms such as “qualified lead” to a versioned outcome definition and reports missing or conflicting sources before planning.

The prototype uses the challenge SQLite files only as synthetic demonstration data, accessed through the existing read-only point-in-time query agent. For a customer integration, each imported or synchronized record must retain source, reporting time, effective time, and client/account scope. A request’s `as_of` value creates an immutable evidence snapshot for that plan.

### 2. Turn the email into a request draft

The strategist pastes an email and selects the client account. Extraction produces editable fields for the decision date, deadline, budget, objective, qualifying outcome, secondary metric and limit, plus creative and allocation instructions. Every inferred field carries the exact email quote that supports it. Missing or contradictory information is highlighted rather than silently filled.

No allocation starts until the strategist confirms the structured request. Manual edits are recorded as user-provided values, distinct from model-extracted values.

### 3. Build and review the plan

The plan page shows:

- Allocations by creative and eligible scope, with the amount and remaining budget.
- Primary and secondary metrics, whether each is measured or estimated, and uncertainty bounds.
- A/B findings that were settled by the request cutoff.
- Proposed tests, including the arms, the single change being tested, fixed conditions, cost, sample feasibility, result timing, and decision rule.
- Specific creative recommendations with cited copy, image details, or video time ranges.
- A source panel linking every material claim to the underlying report, brief, limit, or asset.
- Counterfactuals such as “what changes if the secondary guardrail tightens?” and “what evidence would justify funding the next option?”

The strategist can edit assumptions and rerun a bounded scenario, compare plans, then export a client-ready brief and machine-readable allocation file.

### 4. Record the decision and learn from results

The user approves, edits, or rejects the proposed plan. When later results settle, the product compares them with the forecast and records calibration error by objective, market, creative family, and evidence coverage. Learning updates future uncertainty estimates; it does not rewrite a prior plan or its evidence snapshot.

## Product guardrails

- Show which model is configured before the first AI action. Default to the lowest-cost suitable model.
- No automatic move to a more expensive model. Show the reason, expected usage, and ask before any escalation.
- Set a per-plan model-call and spend limit; display usage in the job history.
- Use deterministic checks for numeric limits, exact quotes, cutoff visibility, budget reconciliation, and output format.
- Keep model extraction separate from the allocation engine. The model may suggest a constraint; only validated, source-backed constraints reach the solver.
- Require human confirmation when required inputs are missing, sources conflict, or a proposed allocation depends on weak evidence.
- Do not describe a projection as confirmed performance. Preserve pending and settled evidence separately.
- Keep recommendations advisory until a separate, explicit media-execution approval is added.

## Product quality gates

The hackathon run demonstrated a complete technical path, but only 103 of 500 requests passed its deterministic audit; 397 stopped at a safe fallback. This is not a launch-ready success rate. Before a customer pilot, improve extraction and clarification so that:

- Routine, fully specified requests reach a usable plan reliably.
- Every fallback identifies the precise missing fact or failed check and offers a correction path.
- Constraint recall and false-positive rates are measured on a curated set of real, permissioned emails.
- Budget, eligibility, as-of, and secondary-limit checks remain deterministic and pass every case.
- Forecasters are calibrated against subsequently settled outcomes, not judged only by solver feasibility.

Product success should be measured by strategist review time, percentage of requests resolved without manual rework, evidence citation coverage, constraint violations, forecast calibration, and cost per completed plan.

## Suggested technical shape

- **Web client:** request inbox, email intake/review, plan comparison, evidence panel, and exports.
- **Application API:** accounts, users, request drafts, approval states, and plan jobs.
- **Planning worker:** point-in-time evidence snapshot, retrieval, constrained allocation, deterministic audit, and report generation.
- **Data layer:** relational records for campaign evidence and plans; object storage for creative assets and source files.
- **Model gateway:** structured extraction, source-grounding checks, cost limits, provider/model configuration, and usage ledger.
- **Audit trail:** immutable request version, evidence snapshot ID, model/version and usage, solver configuration, audit results, and user edits/approval.

The hackathon implementation is a single local-data prototype. The product should add account isolation, permissions, deletion/retention controls, reliable background jobs, and a customer-owned data connector before handling multiple real companies.

## Delivery stages

1. **Discovery and data contract:** choose the first customer type and one supported data source; define metric and scope mappings.
2. **Concierge prototype:** email intake, editable extracted request, one plan, source citations, deterministic audit, and CSV/PDF export against one account’s data.
3. **Pilot:** measure real strategist rework and calibration; fix specification failures and unsupported recommendations before adding more connectors.
4. **Production:** tenant isolation, user roles, background processing, monitoring, data lifecycle controls, and supported campaign-platform integrations.

## Decisions needed before customer-facing build

1. First pilot: agency managing several clients, or an in-house team for one brand?
2. First campaign data source: existing warehouse/CSV export, or a specific ad platform/analytics integration?
3. Deployment: private internal tool first, or customer-facing hosted SaaS from the outset?

Recommended starting assumption: one agency pilot, importing a documented CSV/warehouse schema, deployed privately. It matches the email-first workflow and lets us validate decision quality before committing to many integrations or multi-tenant operations.
