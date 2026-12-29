# RefundOS --- Project Architecture & Handoff Document

> **Purpose:** This document is the canonical project brief for
> developers and AI coding assistants. Read it before making changes.
> Keep the status, decisions, and implementation progress current as the
> project evolves.

## 1. Project identity

**Project name:** RefundOS\
**Product:** Multi-tenant autonomous refund management SaaS for
e-commerce businesses.\
**Primary goal:** Enable e-commerce businesses to automate genuine
return, cancellation, and refund requests using a controlled multi-agent
workflow, while routing refunds above each tenant's configured approval
threshold to an authorized human reviewer.

RefundOS is not a customer-support chatbot. It is an end-to-end commerce
and financial workflow platform with a customer storefront, tenant
administration, support approval interface, backend APIs, payment
integration, agent orchestration, MCP tools, and auditable execution.

### Product promise

A customer can purchase an item, request a return/refund/cancellation,
and follow the request through investigation and resolution. AI agents
gather facts and recommend actions. Deterministic backend policy and
authorization code---not an LLM---decides whether a financial operation
is permitted. Eligible low-value refunds can execute automatically.
Higher-value refunds require human approval; after approval, the backend
executes the refund and notifies the customer.

## 2. Current project status (baseline)

**Status as of 2026-12-14: Approved concept; implementation not yet
started.**

  Area                      Current status
  ------------------------- -----------------------------
  Product concept           Approved
  Multi-tenancy             Required from the beginning
  Architecture direction    Agreed at high level
  Repository scaffold       Not started / not verified
  Backend implementation    Not started / not verified
  Frontend implementation   Not started / not verified
  Database migrations       Not started / not verified
  Agent workflows           Not started / not verified
  MCP server                Not started / not verified
  Payment integration       Not started / not verified
  Automated tests           Not started / not verified
  Deployment                Not started / not verified

Do not claim that any feature is implemented, tested, deployed, or
production-ready until repository evidence and test results confirm it.
Update this table as work is completed. Record commit hashes, test
commands/results, and deployment URLs where applicable.

## 3. Core business rules

1.  Each tenant (e-commerce business) owns its customers, products,
    orders, payments, policies, refund requests, tickets, staff,
    integrations, and audit history.
2.  Every new tenant starts with a default automatic refund approval
    threshold of **INR 5,000**.
3.  The threshold is tenant-configurable. A tenant may choose a
    different threshold, subject to platform limits and policy
    validation.
4.  Eligible and verified refunds at or below the tenant's threshold may
    be automatically executed.
5.  Eligible refunds above the threshold require explicit approval from
    an authorized reviewer belonging to that tenant.
6.  The reviewer approves or rejects the request; the backend performs
    the actual payment operation after approval.
7.  An amount below the threshold is **not automatically genuine**.
    Payment capture, order ownership, return window, policy eligibility,
    prior refunds, evidence requirements, fraud signals, and request
    state must be checked.
8.  High-risk, ambiguous, incomplete, or policy-exception cases must not
    be automatically refunded. They should be rejected with a clear
    reason, request more information, or be routed to human review
    according to tenant policy.
9.  Never trust an LLM's claim that a refund is authorized. The backend
    must independently verify a durable authorization record.
10. Never retry a payment refund blindly after an ambiguous timeout.
    Reconcile with the payment provider using provider identifiers and
    idempotency keys.

Use integer minor currency units (for INR, paise) or a well-defined
Decimal representation for money. Never use binary floating point for
financial calculations. Make currency explicit on every monetary record.

## 4. Product surfaces

### 4.1 Customer storefront

-   Tenant-branded product catalog.
-   Product details and cart.
-   Checkout/payment flow (initially sandbox/test mode).
-   Customer account and order history.
-   Return, cancellation, and refund request submission.
-   Evidence upload where policy requires it.
-   Request status and customer notifications.

### 4.2 Tenant administration console

-   Tenant profile and branding.
-   Team/member management and role assignment.
-   Refund and return policy configuration.
-   Automatic refund threshold configuration.
-   Payment provider configuration and credential management.
-   Reviewer availability and workload.
-   Orders, returns, refunds, tickets, and audit history.
-   Operational analytics and agent workflow visibility.

### 4.3 Support/reviewer portal

-   Tenant-scoped approval queue.
-   Ticket detail and complete investigation summary.
-   Order/payment facts and evidence.
-   Policy and fraud assessment explanations.
-   Approve/reject action with reviewer note.
-   Assignment and workload information.
-   Status and action history.

### 4.4 Platform administration

-   Tenant lifecycle management.
-   Platform-level configuration and limits.
-   Operational health and aggregate metrics.
-   Controlled, audited support access. Platform operators must not
    casually browse tenant financial data.

## 5. Recommended technology stack

Use this as the initial target stack. Avoid adding dependencies without
a concrete requirement.

  -----------------------------------------------------------------------
  Layer                               Technology
  ----------------------------------- -----------------------------------
  Language                            Python

  API/backend                         FastAPI

  Frontend                            Next.js, TypeScript, Tailwind CSS

  Agent orchestration                 LangGraph

  MCP server                          FastMCP

  Database                            PostgreSQL

  ORM and migrations                  SQLAlchemy 2.x, Alembic

  Cache / coordination                Redis

  Payments                            Payment-provider adapter; Razorpay
                                      test mode is the initial
                                      India-focused option

  Background processing               Start with a clearly defined
                                      worker/queue approach; choose and
                                      document the implementation before
                                      adding complexity

  Containers                          Docker, Docker Compose

  Tests                               Pytest; Playwright for browser
                                      end-to-end tests

  CI                                  GitHub Actions

  Observability                       Structured logs, correlation IDs,
                                      metrics, traces, and agent/tool
                                      execution records
  -----------------------------------------------------------------------

The payment provider must be behind an adapter interface. Do not couple
business logic directly to Razorpay-specific SDK calls. Test mode only
for the initial project; never use live payment credentials in local
development.

## 6. High-level architecture

``` text
Customer browser                 Tenant admin / reviewer browser
       |                                      |
       +------------------+-------------------+
                          |
                    Next.js apps
                          |
                 FastAPI application
                          |
        +-----------------+--------------------+
        |                 |                    |
 Authentication     Tenant context       Domain services
 RBAC                resolution           Orders / Payments
 Rate limits         Policy loading       Returns / Refunds
        |                 |                    |
        +-----------------+--------------------+
                          |
              LangGraph workflow service
        Intent -> Order -> Risk -> Policy -> Decision
                          |
             Authenticated MCP tool boundary
                          |
       +------------------+--------------------+
       |                  |                    |
   PostgreSQL           Redis            Payment adapters
   RLS + tenant data     queue/cache      sandbox provider
       |
 Tickets / approvals / audit / workflow state
```

### Architectural boundaries

-   **FastAPI** owns authentication, tenant resolution, business APIs,
    authorization, policy enforcement, payment orchestration, and
    durable state transitions.
-   **LangGraph** coordinates agent investigation and workflow
    progression. It does not own financial authorization.
-   **MCP server** exposes narrowly scoped tools to agents. MCP is a
    tool boundary, not a replacement for the API, domain layer, or
    authorization system.
-   **Policy engine** is deterministic application code. It evaluates
    configured rules and returns structured decisions.
-   **Payment adapter** encapsulates provider-specific operations,
    webhook verification, refund creation, and reconciliation.
-   **PostgreSQL** is the source of truth for tenant data, approvals,
    refunds, and audit records.
-   **Redis** is for ephemeral coordination/cache/queue use, not the
    only durable record of an approval or refund.

## 7. Multi-tenant model and security

### 7.1 Initial isolation strategy

Use one PostgreSQL database with shared tables, a non-null `tenant_id`
on every tenant-owned row, and PostgreSQL Row-Level Security (RLS). This
is the initial balance of implementation complexity, cost, and
demonstrable SaaS engineering.

RLS is defense in depth, not a substitute for application authorization.

### 7.2 Tenant resolution

-   Resolve tenant identity from a verified authenticated session/token,
    trusted API key, or validated tenant domain mapping.
-   Never trust a client-supplied `tenant_id` as proof of access.
-   Verify that the authenticated user is a member of the tenant and has
    the required role.
-   Verify order/customer ownership for customer-facing operations.
-   Set tenant context transaction-locally for database operations;
    ensure pooled connections cannot leak a prior tenant's context.
-   Background jobs and agent workflows must carry a server-issued
    tenant context and revalidate it when executing sensitive
    operations.

### 7.3 Required safeguards

-   RLS policies on tenant-owned tables.
-   Tenant-scoped foreign keys and composite unique constraints where
    appropriate.
-   Tenant-scoped Redis keys and cache invalidation.
-   Tenant-scoped object-storage paths and signed upload/download
    access.
-   Encrypted integration credentials, with secrets never returned to
    the browser or agent prompts.
-   RBAC and reviewer membership checks.
-   Rate limiting and abuse controls.
-   Audit logs for sensitive reads and all mutations/financial actions.
-   Cross-tenant access tests for every major resource.
-   No cross-tenant data in prompts, retrieval context, logs, analytics,
    or workflow checkpoints.

### 7.4 Suggested roles

  -----------------------------------------------------------------------
  Role                                Scope and permissions
  ----------------------------------- -----------------------------------
  Platform super admin                Platform tenant
                                      lifecycle/configuration; privileged
                                      support access must be controlled
                                      and audited

  Tenant owner                        Manage own tenant, policies,
                                      integrations, and members

  Tenant admin                        Manage own tenant operations and
                                      staff within granted permissions

  Refund reviewer                     Review/approve/reject eligible
                                      high-value tickets for their tenant

  Customer                            Access own profile, orders, and
                                      refund requests only
  -----------------------------------------------------------------------

## 8. Multi-agent workflow

Use LangGraph for explicit state, conditional routing, persistence,
retries, and human-in-the-loop pauses. Agents should be specialized and
have least-privilege tool access.

### 8.1 Proposed agents

1.  **Intent Agent** --- classify request as return, refund,
    cancellation, order inquiry, or unsupported request; extract
    structured fields.
2.  **Order Agent** --- retrieve order, items, fulfillment, payment, and
    customer facts using tenant-scoped tools.
3.  **Fraud/Risk Agent** --- assess signals such as duplicate claims,
    unusual request patterns, inconsistent evidence, and suspicious
    history. It provides evidence-based risk signals, not an
    unreviewable verdict.
4.  **Policy Agent** --- gather relevant tenant return/refund policy and
    explain eligibility. Final rule evaluation remains deterministic.
5.  **Refund Agent** --- prepare refund calculation and execute only
    after backend authorization is verified.
6.  **Escalation Agent** --- prepare a case summary and request ticket
    creation/assignment for cases requiring human review.

Agents must return validated structured outputs (typed schemas), not
free-form text used as authorization.

### 8.2 Workflow outline

``` text
REQUEST_RECEIVED
  -> authenticate customer and resolve tenant
  -> validate request ownership and idempotency
  -> classify intent
  -> retrieve order and payment facts
  -> inspect fulfillment / return state / evidence
  -> assess risk signals
  -> evaluate deterministic tenant policy
  -> decision
       |-- INELIGIBLE -> reject with reason / request more information
       |-- HIGH_RISK_OR_AMBIGUOUS -> human investigation queue
       |-- ELIGIBLE and amount <= threshold
       |      -> create backend authorization
       |      -> execute refund through payment adapter
       |      -> reconcile provider result
       |      -> update order/request and notify customer
       |-- ELIGIBLE and amount > threshold
              -> create approval ticket
              -> assign authorized available reviewer
              -> pause durable workflow
              -> reviewer approves/rejects
                   |-- reject -> record reason and notify customer
                   |-- approve -> backend revalidates and authorizes
                                 -> execute refund
                                 -> reconcile provider result
                                 -> update state and notify customer
```

### 8.3 Durable workflow requirements

-   Persist workflow state and checkpoints.
-   Use tenant-scoped workflow/thread identifiers.
-   Resume after human approval without replaying completed financial
    side effects.
-   Store tool call outcomes and correlation IDs.
-   Define retry policies per operation.
-   Use an outbox or equivalent reliable event pattern for important
    asynchronous side effects.
-   Treat payment provider webhooks as independently verified events.
-   Do not use an LLM to decide whether a threshold has been crossed.

## 9. Deterministic refund decision engine

The policy engine must be ordinary, testable application code.

Illustrative decision logic (not a complete policy implementation):

``` python
def decide_refund(request, order, payment, policy, risk):
    if not order.belongs_to(request.customer_id):
        return Decision.reject("ORDER_NOT_OWNED")

    if not payment.is_captured:
        return Decision.reject("PAYMENT_NOT_CAPTURED")

    if request.already_refunded_or_processed:
        return Decision.reject("DUPLICATE_OR_ALREADY_PROCESSED")

    if not policy.return_window_allows(order):
        return Decision.review_or_reject("RETURN_WINDOW_EXPIRED")

    if not policy.evidence_requirements_met(request):
        return Decision.request_information("EVIDENCE_REQUIRED")

    if risk.requires_human_review:
        return Decision.human_review("RISK_REVIEW_REQUIRED")

    amount = policy.calculate_refundable_amount(request, order, payment)

    if amount <= policy.auto_refund_limit:
        return Decision.auto_refund(amount)

    return Decision.human_approval(amount)
```

The actual engine must also consider partial refunds,
shipping/tax/discount allocation, multiple items, cancellations
before/after fulfillment, return receipt/inspection rules, currency,
refund caps, and provider constraints.

A tenant's policy configuration must be versioned. Store the policy
version used for each decision so an audit can reconstruct why it was
made.

## 10. MCP server design

Create a separate FastMCP service. The MCP server must call shared
domain services or authenticated internal APIs; it must not contain a
second implementation of business rules or directly mutate tables in
ways that bypass domain authorization.

### Proposed tools

  ----------------------------------------------------------------------------
  Tool                         Purpose                 Initial access
  ---------------------------- ----------------------- -----------------------
  `get_order_details`          Read order and line     Read
                               items                   

  `get_payment_status`         Read payment state      Read

  `get_customer_history`       Read relevant customer  Read
                               history                 

  `get_return_policy`          Retrieve tenant policy  Read

  `check_return_eligibility`   Run deterministic       Read/evaluate
                               eligibility checks      

  `calculate_refund_amount`    Calculate refundable    Read/evaluate
                               amount                  

  `check_fraud_signals`        Retrieve risk           Read/evaluate
                               assessment              

  `create_return_request`      Create a return request Controlled write

  `create_refund_ticket`       Create approval/review  Controlled write
                               ticket                  

  `get_available_reviewers`    Find eligible available Read
                               reviewers               

  `assign_ticket`              Assign a ticket         Controlled write

  `get_refund_status`          Read refund execution   Read
                               state                   

  `execute_refund`             Execute a refund after  Highly restricted write
                               authorization           
                               validation              

  `notify_customer`            Send a                  Controlled write
                               tenant-authorized       
                               notification            

  `update_order_status`        Apply valid state       Controlled write
                               transition              
  ----------------------------------------------------------------------------

### MCP security contract

-   Authenticate the MCP caller/service.
-   Derive tenant context from trusted server-side identity, not
    arbitrary model arguments.
-   Validate tenant membership, resource ownership, role, and state on
    every tool call.
-   Apply least privilege per agent/tool.
-   Never expose payment secrets or unrestricted database access to
    agents.
-   `execute_refund` must require a durable, one-time backend
    authorization record and verify amount, currency, tenant, order,
    payment, approval state, and idempotency key.
-   A high-value refund authorization must reference an approval by an
    authorized reviewer.
-   Log tool name, tenant, workflow, actor, resource, outcome, and
    correlation ID without logging secrets or unnecessary personal data.

## 11. Human approval and ticket assignment

-   Each tenant manages its own reviewers, availability, roles, and
    workload.
-   Ticket assignment selects an active, authorized reviewer belonging
    to that tenant, using workload and a fair tie-breaker.
-   If no reviewer is available, retain the ticket in an
    unassigned/queued state and notify tenant admins according to
    policy.
-   Approval/rejection requires an authenticated reviewer action,
    authorization check, and audit event.
-   Approval is not itself a payment operation. It creates a durable
    approval record.
-   Before payment execution, revalidate the order, payment, refund
    amount, ticket state, reviewer authority, and policy constraints.
-   Support rejection, reassignment, timeout/escalation, and reviewer
    notes.
-   Prevent the same ticket from being approved and executed more than
    once.

## 12. Payment execution and financial safety

-   Use a provider adapter interface, with Razorpay test mode as the
    initial implementation target.
-   Use provider idempotency support where available and an internal
    idempotency ledger in all cases.
-   Track states such as `PENDING`, `AUTHORIZED`, `SUBMITTED`,
    `PROCESSING`, `SUCCEEDED`, `FAILED`, and
    `UNKNOWN_REQUIRES_RECONCILIATION`.
-   Verify webhook signatures and event authenticity.
-   Store provider refund IDs and raw event references safely; redact
    secrets and sensitive fields.
-   On timeout/unknown outcomes, reconcile before retrying.
-   Use database transactions for local state changes, but do not
    pretend a database transaction can atomically include an external
    payment provider.
-   Use an outbox/reconciliation process to handle the gap between
    database state and provider state.
-   Never use real money or live credentials during development and
    demonstrations.

## 13. Initial database model

The following is a logical starting point; refine it during schema
design and ERD creation.

### Platform and identity

-   `tenants`
-   `users`
-   `tenant_memberships`
-   `roles` / permission definitions (or a well-defined RBAC model)
-   `tenant_integrations`
-   `tenant_settings`

### Commerce

-   `customers`
-   `products`
-   `product_variants` (if needed)
-   `inventory` (if implemented)
-   `orders`
-   `order_items`
-   `payments`
-   `payment_events`

### Returns and refunds

-   `return_requests`
-   `return_items`
-   `refunds`
-   `refund_allocations` (if partial/multi-item allocation is needed)
-   `refund_evidence`
-   `refund_authorizations`
-   `refund_idempotency_records`

### Human operations

-   `employees` or tenant memberships with reviewer profile
-   `reviewer_availability`
-   `approval_tickets`
-   `ticket_assignments`
-   `approval_decisions`

### AI and audit

-   `agent_workflows`
-   `agent_executions`
-   `agent_tool_calls`
-   `audit_logs`
-   `outbox_events`

Every tenant-owned table must have a non-null `tenant_id` and
appropriate RLS. Platform-global tables should be explicitly identified
and must not accidentally become tenant-owned.

## 14. API surface (initial proposal)

Use `/api/v1` and document all endpoints with OpenAPI. Final endpoint
naming can evolve, but preserve consistent tenant authorization.

### Authentication and tenant onboarding

-   `POST /api/v1/auth/register`
-   `POST /api/v1/auth/login`
-   `POST /api/v1/tenants`
-   `GET /api/v1/tenants/current`
-   `POST /api/v1/tenants/current/members`
-   `GET /api/v1/tenants/current/members`

### Commerce

-   `GET /api/v1/products`
-   `GET /api/v1/products/{product_id}`
-   `POST /api/v1/orders`
-   `GET /api/v1/orders`
-   `GET /api/v1/orders/{order_id}`
-   `POST /api/v1/orders/{order_id}/cancel`

### Returns and refunds

-   `POST /api/v1/orders/{order_id}/returns`
-   `POST /api/v1/orders/{order_id}/refund-requests`
-   `GET /api/v1/refund-requests/{request_id}`
-   `GET /api/v1/refunds/{refund_id}`

### Tenant policies and integrations

-   `GET /api/v1/tenants/current/refund-policy`
-   `PUT /api/v1/tenants/current/refund-policy`
-   `POST /api/v1/tenants/current/integrations`
-   `GET /api/v1/tenants/current/integrations`

### Human approval

-   `GET /api/v1/approval-tickets`
-   `GET /api/v1/approval-tickets/{ticket_id}`
-   `POST /api/v1/approval-tickets/{ticket_id}/approve`
-   `POST /api/v1/approval-tickets/{ticket_id}/reject`
-   `POST /api/v1/approval-tickets/{ticket_id}/assign`

### Payment webhooks

-   `POST /api/v1/webhooks/payments/{provider}`

Do not expose internal agent or MCP tools as unauthenticated public
endpoints.

## 15. Testing strategy and acceptance scenarios

Tests are a core deliverable, not a final polish step.

### Tenant isolation

-   Tenant A cannot read/update/delete Tenant B's order, customer,
    payment, refund, evidence, ticket, or workflow.
-   A reviewer from Tenant A cannot view or decide Tenant B's ticket.
-   Redis/cache/object-storage keys cannot collide across tenants.
-   A connection reused from a pool does not retain another tenant's RLS
    context.
-   Tenant context cannot be spoofed through request body or query
    parameters.

### Refund behavior

-   Genuine eligible request below/equal to threshold can execute
    automatically.
-   Eligible request above threshold pauses for human approval.
-   Approval by an authorized reviewer resumes and executes exactly
    once.
-   Rejection never executes a refund.
-   Duplicate requests and retries do not create duplicate refunds.
-   Ineligible, already-refunded, uncaptured-payment, out-of-window, or
    high-risk requests do not auto-refund.
-   Missing evidence follows the configured request-information/review
    path.
-   Partial refunds and amount/currency calculations are correct.

### Reliability and security

-   Provider timeout leads to reconciliation, not blind duplicate retry.
-   Invalid webhook signature is rejected.
-   Unauthorized MCP tool calls are rejected.
-   Agent prompt injection cannot override tenant identity, policy, or
    authorization.
-   Workflow resumes after process restart without replaying completed
    side effects.
-   Audit events exist for all approval and financial transitions.

## 16. Development phases

Build incrementally. Do not attempt all agents, payment integrations,
and frontends in the first scaffold.

### Phase 0 --- Repository foundation

-   Monorepo scaffold.
-   Backend and frontend boot successfully.
-   PostgreSQL and Redis local services.
-   Configuration and environment validation.
-   Health checks.
-   Formatting, linting, type checking, test setup.
-   Docker Compose and CI baseline.
-   Architecture and progress documentation.

### Phase 1 --- Multi-tenant foundation

-   Tenant registration and onboarding.
-   Authentication and RBAC.
-   Tenant context middleware/dependencies.
-   Tenant-aware SQLAlchemy session handling.
-   PostgreSQL RLS and migrations.
-   Cross-tenant isolation tests.

### Phase 2 --- Commerce foundation

-   Tenant product catalog.
-   Customer accounts.
-   Cart and order lifecycle.
-   Payment sandbox integration.
-   Payment events/webhooks.

### Phase 3 --- Refund domain

-   Return/cancellation/refund request lifecycle.
-   Versioned tenant policies.
-   Deterministic refund calculation and eligibility engine.
-   Idempotency and audit logging.
-   Refund provider adapter and reconciliation.

### Phase 4 --- MCP integration

-   Separate FastMCP service.
-   Authenticated, tenant-scoped read tools first.
-   Controlled write tools.
-   Tool contract and security tests.

### Phase 5 --- Agent orchestration

-   LangGraph state and checkpoints.
-   Intent, order, risk, policy, refund, escalation agents.
-   Structured outputs and conditional routing.
-   Durable workflow and recovery tests.

### Phase 6 --- Human approval

-   Ticket queue and assignment.
-   Reviewer availability and workload.
-   Approval/rejection UI and APIs.
-   Resume workflow after decision.
-   One-time authorization and execution.

### Phase 7 --- Product completion and operations

-   Customer storefront and tenant admin UX.
-   Notifications and analytics.
-   Observability and operational dashboards.
-   End-to-end tests, load tests, security review.
-   Demo deployment and documentation.

## 17. Repository structure target

Start with a simple monorepo. Do not create empty abstractions or dozens
of placeholder modules without a use case.

``` text
refundos/
├── apps/
│   ├── api/                 # FastAPI application
│   ├── storefront/          # Customer e-commerce experience
│   ├── admin/               # Tenant administration
│   └── support/             # Reviewer approval portal
├── services/
│   ├── agent-engine/        # LangGraph workflows and agents
│   ├── mcp-server/          # FastMCP server and tools
│   └── payment-service/     # Provider adapters and reconciliation
├── packages/
│   ├── database/            # SQLAlchemy models and session utilities
│   ├── tenant-context/      # Tenant identity/context contracts
│   ├── policy-engine/       # Deterministic policy decisions
│   ├── shared-schemas/      # Shared typed contracts where appropriate
│   └── observability/       # Logging and tracing utilities
├── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── security/
│   └── e2e/
├── docs/
│   ├── ARCHITECTURE.md
│   └── PROGRESS.md
├── docker-compose.yml
├── .env.example
├── .gitignore
└── README.md
```

The exact workspace/package manager layout should be selected and
documented during Phase 0. Avoid premature microservices: separate
deployable services only where the security, runtime, or scaling
boundary justifies them. A modular monolith for the API/domain layer is
acceptable initially; keep the MCP server and agent worker boundaries
clear.

## 18. Engineering rules for AI coding assistants

Any AI model or coding agent working in this repository must follow
these rules:

1.  Read `docs/ARCHITECTURE.md`, `docs/PROGRESS.md`, and the root
    `README.md` before proposing or changing architecture.
2.  Inspect the existing repository before editing. Do not assume the
    repository is empty.
3.  Treat this architecture as the agreed direction, but call out a real
    conflict or necessary change before making a major architectural
    deviation.
4.  Never claim a feature is implemented without inspecting the code and
    running relevant tests.
5.  Do not overwrite working code or make broad refactors for cosmetic
    reasons.
6.  Make small, incremental, reviewable changes.
7.  Add or update tests with every behavior change.
8.  Do not weaken tenant isolation, RLS, authorization, idempotency, or
    auditability to make a test pass.
9.  Never let an LLM authorize or directly bypass financial operations.
10. Never expose secrets in code, logs, prompts, frontend bundles, or
    documentation.
11. Do not use live payment credentials or execute real refunds during
    development.
12. Do not make destructive database, Git, deployment, or
    external-service changes without explicit approval.
13. Report exact files changed, commands run, test results, known gaps,
    and next steps.
14. Update `docs/PROGRESS.md` after each meaningful milestone.
15. If requirements are ambiguous, ask one focused question rather than
    silently inventing business rules.

## 19. Progress tracking template

Keep `docs/PROGRESS.md` current. Use this template:

``` markdown
# RefundOS Progress

Last updated: YYYY-MM-DD
Current phase: Phase 0 — Repository foundation
Overall status: Not started / In progress / Blocked / Complete

## Verified repository facts
- Repository:
- Branch:
- Latest commit:
- Runtime versions:
- Services that boot:

## Milestones
| Milestone | Status | Evidence |
|---|---|---|
| Phase 0 — Foundation | Not started | |
| Phase 1 — Multi-tenancy | Not started | |
| Phase 2 — Commerce | Not started | |
| Phase 3 — Refund domain | Not started | |
| Phase 4 — MCP | Not started | |
| Phase 5 — Agents | Not started | |
| Phase 6 — Human approval | Not started | |
| Phase 7 — Operations | Not started | |

## Tests
- Command:
- Result:
- Date:

## Implemented
- Only verified functionality.

## Known gaps / risks
- Explicitly list unfinished or unverified behavior.

## Decisions made
- Date — decision — reason.

## Next task
- One small, concrete task.
```

## 20. Definition of done

RefundOS is successful when a reviewer can demonstrate this complete
flow:

1.  Two independent businesses register and configure different
    policies.
2.  Each business creates products and accepts sandbox purchases.
3.  Customers submit refund requests against their own orders.
4.  Agents investigate requests using tenant-scoped MCP tools.
5.  Deterministic policy code blocks invalid, duplicate, and
    unauthorized refunds.
6.  A genuine refund at or below the tenant's threshold is automatically
    processed.
7.  A genuine refund above the threshold creates a ticket for an
    available reviewer from that tenant.
8.  The reviewer approves or rejects the request.
9.  Approval causes the backend to execute the refund exactly once.
10. The customer receives the final status.
11. Every step is traceable through workflow history and audit logs.
12. Automated security tests prove that tenants cannot access each
    other's data.

## 21. Non-goals for the initial release

-   Live-money transactions.
-   Autonomous approval of high-value refunds.
-   Unrestricted LLM access to the database or payment provider.
-   A generic chatbot with no real workflow execution.
-   Premature microservice proliferation.
-   Complex vector search/RAG before the deterministic policy and
    commerce foundations work.
-   Claims of production readiness before security, reliability, and
    operational testing.

------------------------------------------------------------------------

**Canonical direction:** Build RefundOS as a secure multi-tenant SaaS,
with FastAPI as the business authority, LangGraph as the workflow
orchestrator, FastMCP as the controlled agent-tool interface,
PostgreSQL/RLS as the tenant data boundary, and a deterministic
authorization layer protecting every financial operation.
