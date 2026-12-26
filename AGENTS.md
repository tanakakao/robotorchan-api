# AGENTS.md — robotorchan-api

## 1. Purpose and scope

This file defines standing development instructions for the `robotorchan-api` repository (Stage 1). It applies to the entire repository unless a more specific AGENTS.md applies to a subtree. Read this file before making changes.

- Repository: `tanakakao/robotorchan-api`
- Distribution: `robotorchan-api` / Python import: `robotorchan_api`
- Goal: build a local-first FastAPI service for the robotorchan ecosystem, suitable for a future integrated web application (robotorchan-studio).
- Support operation on a local Windows/Linux CPU environment. Internet services, cloud hosting, Docker, GPU, Redis and Celery must not be required for normal local use.
- Keep the API independent of Studio, MCP, RAG and AI agents. Those are downstream or later-stage concerns.
- Real equipment control is out of scope for Stage 1. MPC integration is for local simulation only.

Detailed scope, phases and acceptance criteria are defined in `docs/development-plan.md`. Do not duplicate the full roadmap in this file.

## 2. Read before acting

Inspect the working tree, active branch, Git status, existing PRs/CI when accessible, and applicable instructions. Read the documents relevant to the change:

| Document | Responsibility |
|---|---|
| `docs/development-plan.md` | Stage 1 scope and Phase 01–15 roadmap |
| `docs/architecture.md` | Layer boundaries, dependencies and design decisions |
| `docs/api-contracts.md` | HTTP, OpenAPI, resource and error contracts |
| `docs/numerical-contracts.md` | Tensor, posterior, model, optimization and reproducibility semantics |
| `docs/security.md` | Local access, resource limits and threat model |
| `docs/implementation-status.md` | Current phase, coverage, evidence and known limitations |
| `docs/phase-completion-criteria.md` | Acceptance gates and completion evidence |

If the repository is new, establish the missing documents during Phase 1. The initial development plan is provided separately; copy it to `docs/development-plan.md` and record justified changes. Do not invent missing API contracts or silently expand scope.

## 3. Non-negotiable architecture rules

1. **Dependency direction:** studio → api → computational libraries. Never introduce FastAPI or service infrastructure as a required dependency of robotorchan or its numerical extensions.
2. **Reuse Stage 0:** the public Configuration, Discovery, Factory/Registry, Workflow/Compatibility and Reproducibility APIs are the source of truth. Do not rebuild their registries, selection logic or descriptor schemas in the API.
3. **BoTorch-first:** use native public APIs and existing robotorchan implementations. Do not reimplement GP, acquisition functions, optimizers, BO, AL, UQ or other mathematical methods in the service.
4. No monkey patches, reliance on private APIs, speculative imports, duplicate numerical wrappers, or name-based capability guessing. If public functionality is missing, document it and propose a separate upstream change.
5. Maintain clear responsibilities:
   - routers: transport, validation, status codes;
   - schemas: HTTP DTOs and typed resource contracts;
   - services: orchestration and use cases, independent of FastAPI;
   - adapters: thin integration with public numerical APIs;
   - storage: metadata, migrations, durable artifacts and references;
   - workers: long-running execution and recovery;
   - workflows: typed DAG validation and execution;
   - client: HTTP API consumption, not direct numerical execution.
6. Prefer a modular monolith to premature microservices. Introduce infrastructure only when justified by actual requirements and tests.
7. Optional extensions (anomaly, twin, mpc, UQ where applicable, future reliability and others) must be independent, explicitly registered, and discoverable. Missing dependencies must not prevent core API startup. Never advertise mock operations as real capabilities.
8. Use documented, versioned public contracts. Pin reproducible upstream dependencies and record the actual source revision. Do not assume all functions mentioned in a plan are implemented or released.

## 4. Stage 0 integration

Inspect the actual upstream version before connecting APIs:

- `robotorchan.configuration`: `list_configuration_kinds`, `list_configurable_components`, `configuration_schema`, `validate_config`, `build_component`, `check_workflow_config`.
- `robotorchan.discovery`: `list_components`, `describe_component`, `configuration_coverage`, `configuration_parameter_audit`.
- `robotorchan.reproducibility`: configuration digests, environment provenance, configuration persistence and supported Study history restoration.
- `robotorchan.workflow`: public problem specifications, compatibility evaluation and recommendations.

Reference: https://github.com/tanakakao/robotorchan/blob/main/docs/capability_workflow.md

These names were verified while preparing the Stage 1 plan; verify available signatures and semantics in the pinned version rather than assuming future compatibility.

- Preserve the upstream versioned descriptor format (`version`, `kind`, `type`, `params`). Do not build a second model configuration language.
- Expose dynamic registry/schema metadata to support future UI forms. Resolve references to trusted, server-managed objects only.
- Keep canonical names and aliases distinct; do not double-count aliases in coverage.
- Preserve upstream status (direct, alias-only, base-class-only, unverified, unavailable) and distinguish it from runtime verification.
- Model construction must not implicitly fit or optimize unless the native public contract explicitly requires it.
- Compatibility and recommendation are not proof of numerical accuracy or a ranking of model performance.

## 5. Numerical correctness and usability

- Respect model input/output shapes, batch/q dimensions, dtype, device, transforms, units, observation semantics, class ordering and uncertainty semantics.
- Preserve the distinction between input constraints and outcome constraints, continuous/mixed variables, single-/multi-objective tasks, and marginal/joint posterior distributions.
- Do not force every task through a single generic model or optimizer if native contracts differ. Expose the appropriate public operation and a clear unsupported result when necessary.
- Prefer existing native optimizers (including mixed-variable/constraint-capable interfaces when appropriate); avoid requiring users to repeat bounds or redundant settings.
- Do not silently convert classification probabilities to regression outputs, use Gaussian intervals for arbitrary posteriors, discard constraints, substitute methods, or fabricate convergence.
- Pass numerical errors and warnings through a stable service contract. Do not hide failed fit, invalid predictions, or unavailable capabilities.
- Track seed, upstream version/revision, descriptor digest, dtype/device, dataset/model versions and required transform information. Do not claim deterministic or bitwise reproducibility unless actually verified.
- Distinguish Study history restoration from restoration of learned model, optimizer and RNG state. Advertise only guarantees supported by actual tests.
- Large tensors should be transferred through versioned artifact references; limit JSON size and prevent non-finite JSON output. Explicitly document missing-data and NaN/Inf handling.

## 6. API, data, execution and security

- Maintain a versioned HTTP API (`/api/v1`) and OpenAPI contract. Preserve backwards compatibility; document and version intentional breaking changes.
- Use Pydantic validation, consistent error codes and safe messages, correct HTTP status codes, pagination where appropriate, and request identifiers.
- Use versioned project, dataset, model, study, job, artifact and workflow resources. Validate project ownership/scope, existence, version, type and shape of references before executing.
- Keep durable metadata and artifacts consistent across failures/restarts. Do not overwrite a successful model version on failed fitting.
- Move long CPU/GPU operations outside the HTTP event loop. Persistent worker execution must handle failures, cancellation, resource limits and restart recovery. Use honest state transitions; unknown progress is null rather than fabricated percentages.
- Protect Study ask/tell and job submission from concurrent updates and duplicate requests. Track pending trials, revisions and idempotency where specified.
- Workflows must use typed ports and explicit conversions. Validate DAG cycles, dependencies, missing inputs and compatibility before execution.
- Default to loopback (`127.0.0.1`). Implement the local access protections described in the plan and security documentation. Do not enable unrestricted CORS or public binding as defaults.
- Treat all HTTP payloads and uploads as untrusted. Prohibit arbitrary code execution, dynamic import from user input, shell execution, arbitrary remote fetch, path traversal and unsafe object deserialization. Do not load untrusted pickle files.
- Enforce bounded upload, tensor shape/size, iteration, concurrency and computation budgets. Never expose secrets, arbitrary filesystem paths or internal tracebacks in API responses.
- Never transmit project data externally by default. No mandatory online telemetry or external AI services.
- Use safe persistence for supported model types, including all state/transform data needed for correct restoration. Declare non-persistable models explicitly rather than returning false success.

## 7. Coding standards and verification

- Use the existing project layout and public interfaces. Keep changes small in conceptual scope, cohesive and reviewable; avoid unnecessary abstractions and unrelated refactors.
- Write typed Python, descriptive names, clear docstrings for public APIs and actionable error messages. Follow the repository's configured Ruff and pytest settings; initial line-length target is 100 characters.
- Use Python versions and dependency combinations supported by actual upstream requirements. Test confirmed Windows and Linux CPU configurations; do not assume an unsupported torch/Python pairing works.
- Before committing, run applicable formatting, lint, unit, contract, integration and end-to-end tests. Typical commands once configured:

```bash
python -m ruff check .
python -m ruff format --check .
python -m pytest
```

  Use targeted suites for iteration and the required full CI checks before completion. Use the actual documented commands, markers and environment, not invented commands.

- Prefer real robotorchan/BoTorch integration tests to mock-only testing. Mocks are appropriate for isolated error paths and hypothetical extension contracts, not proof of real numerical execution.
- For native-vs-HTTP tests, compare shapes, means/variances, constraints, objective values and appropriate numerical tolerances. Do not demand exact stochastic optimizer candidate equality without justification.
- Test invalid input, incompatible configurations, stale versions, unavailable optional dependencies, persistence/restoration, worker crashes, cancellation, concurrent requests, malformed files and resource limits.
- Maintain small deterministic synthetic fixtures instead of requiring proprietary real-world datasets. Validate actual notebooks, examples and OpenAPI output.
- Keep PR CI efficient. Put expensive benchmarks, broad optional-extension checks and long-running tests into suitable separately scheduled suites where possible. Do not reduce correctness coverage or skip failing tests just to obtain green CI.

## 8. Working agreement for Codex

- When asked to start or continue a Phase, execute the next actionable implementation task. **Do not stop at inspection, a plan, or a status report if implementation is possible.**
- Identify any existing active branch/PR and unresolved CI failures. Continue the appropriate PR instead of creating unnecessary competing PRs.
- Prefer one cohesive PR per Phase. Splitting a Phase is allowed for a real cross-repository dependency, independent substantial work, or review/CI blocker; document the reason.
- If an existing PR has failing CI, inspect logs and resolve the root cause. For formatting issues (line length, blanks, imports, etc.), fix them and continue related remaining work when feasible. Never suppress failures to pass CI.
- If CI is green and the requested Phase still has work, make progress rather than merely confirming success.
- Preserve user work. Never discard unrelated modifications, rewrite public history, force-push, directly push to main, merge/publish releases without authorization, or change protected settings.
- After implementing and verifying, create a meaningful commit and push/open or update the appropriate PR when authorized and possible. No empty commits or claims of remote actions that did not occur.
- When blocked by environment, dependency or permissions, still perform safe independent implementation and tests where feasible. Explain the exact blocking action, attempted route and remaining work. If remote write is unavailable, retain a patch/commit locally where possible. Test results must distinguish executed, skipped and blocked.
- Do not make destructive changes or change agreed architectural direction to work around a transient problem. Escalate consequential decisions, not routine implementation choices.
- Follow the current user request and applicable higher-priority constraints if they conflict with this working agreement.

## 9. Documentation and completion criteria

Update `docs/implementation-status.md` as part of each Phase PR. Keep the roadmap, API contract, numerical contract, security documentation, README and changelog synchronized as relevant. Add architecture decision records for consequential changes.

Public examples and numbered notebooks should show actual supported operations, reproducible synthetic data, clear theory and API explanations, and links to upstream mathematical documentation. Never document placeholder endpoints or mocked outputs as implemented.

Measure coverage using the recorded upstream revision and explicit denominators:

| Metric | What it measures |
|---|---|
| Catalog coverage | Target identifiers discoverable with accurate status |
| Descriptor exposure | Configurable canonical components whose schemas/validation are exposed |
| Runtime coverage | Components/operations actually executed through the API and verified |
| Persistence coverage | Supported types whose restored model/output is verified |
| Workflow coverage | Planned E2E scenarios actually completed |
| Phase completion | Phase acceptance gates satisfied with evidence |

No percentage without numerator, denominator and interpretation. Do not treat Stage 0 descriptor support as Stage 1 runtime support. Record unavailable, native-only, conditional and unverified cases separately.

A Phase is complete only when:
- the requested code and documentation exist;
- acceptance criteria are met with appropriate tests;
- required CI checks are successful (or completion is explicitly pending);
- numerical behavior and persistence guarantees are validated where relevant;
- limitations and remaining work are documented;
- changes are reviewable in the intended branch/PR, or remote publication is explicitly blocked and reported.

A green formatter or CI alone is not a Phase completion judgment.

## 10. End-of-task report

Report concisely in Japanese unless the user requests otherwise:

1. 対象Phase・リポジトリ・ブランチ
2. 実際に実装した内容・主な変更ファイル
3. 実行した検証コマンド・結果・CIの状態
4. 対応率（対象範囲、件数、分母）と完了条件の達否
5. コミットSHA・PR URL（未作成の場合はその理由）
6. 残作業・制約・次に実行すべき内容

Never imply implementation, testing, push, PR creation, merge or release occurred unless it actually did.

## 11. Initial task

Start with Phase 01 of the accompanying Stage 1 plan when the user authorizes development. Confirm the real upstream source and working repository, record architecture decisions, bootstrap a minimal runnable FastAPI application with health endpoint(s), CLI, tests and CI, and establish the development documents. Do not end Phase 01 with research/design notes only. Further development proceeds according to the current user request and the verified completion criteria.
