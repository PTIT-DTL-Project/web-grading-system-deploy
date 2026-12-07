---
name: api-reference-documentation
description: API reference documentation for this repository; use when adding or reviewing controller, endpoint, DTO, service, or client-facing behavior in docs/api/docs/. Requires source-verified Vietnamese docs, exact JSON examples, full flow, function details, and error mapping.
---

# API reference documentation

Use for API/controller/service documentation in `docs/api/docs/`. The matching project instruction in `AGENTS.md` is authoritative; this skill makes the review workflow repeatable.

## Source-first review

- Read the controller, request/response DTOs, service and helpers, exception handlers/advice, security config, and relevant callers before writing. Follow actual calls end-to-end; do not infer behavior from a class name, old docs, frontend assumptions, or intended design.
- Separate contract guarantees from implementation details and known gaps. If source lacks a check, handler, or status mapping, say so rather than describing intended behavior as implemented.
- Distinguish binding/Bean Validation failures that occur before the controller, errors caught by the controller, service exceptions, and global advice. Cite exact HTTP status only when source establishes it.
- Record method path, verb, content type, auth/role/ownership, preconditions, input/output, transaction or async boundaries, idempotency, and downstream calls as applicable.

## Data and examples

- Document each DTO field with JSON name, Java/wire type, required/validation constraints, default/null behavior, and relevant normalization. Include nested fields and enum values.
- Use examples that deserialize into the actual DTO and satisfy the source validation. Keep JSON objects distinct from JSON encoded inside a `String`, `JsonNode`, form-data part, CSV/text field, or SSE event.
- Do not invent default fields, omitted-null behavior, pagination shapes, status codes, response envelopes, or error codes. Check Jackson inclusion/serialization settings and response advice.
- Examples must be valid JSON where marked as JSON. For partial/abbreviated output, label it explicitly as an excerpt and use valid syntax; never use ellipses in a JSON code block.
- Do not include real credentials or secrets. Use placeholders with the right data type.

## Explain implementation flow — line by line

- Include every controller handler and its service counterpart, plus every private/helper function that changes validation, authorization, ordering, idempotency, persistence, side effects, concurrency, or result mapping.
- For each documented function, add a **source-order, line-by-line walkthrough** of every executable statement and decision: assignments, guards/early returns, conditions, loops, try/catch/finally, reactive operators, repository/client calls, state mutations, mapping, and return/response construction. Tie each explanation to the exact source expression or a short exact code excerpt; do not replace this with only a high-level numbered flow.
- Formatting-only lines, braces, imports, and generated Lombok accessors need not get separate entries. Explain annotations, field initializers, and constructor wiring as a unit where they affect runtime behavior. For trivial getters/setters, state the effect once and identify the grouped methods.
- Preserve source order and explain both sides of every branch, including why a check is before/after another call when it affects behavior. State when the source does not implement a check or mapping.
- Keep the existing request-to-response/use-case flow as a separate end-to-end view: caller → API → handler → service/helper → DB/downstream dependency → response, including transaction/async boundaries.
- Keep endpoint use-case flow docs in `docs/design/usecase-flows.md` synchronized whenever an API/client-facing behavior changes.

## Quality check

- Search nearby docs for stale claims, placeholders such as “will be documented”, invalid sample JSON, and contradictory examples.
- Re-read every code block for valid JSON/HTTP syntax and compare field names/status examples against source.
- Keep prose Vietnamese, precise, and concise; use machine error codes as code literals and explain what is source-guaranteed versus environment-dependent.
