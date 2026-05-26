# ADR-001: Keep StreamCUT as a Modular Monolith

## Status

Accepted

## Context

StreamCUT combines API endpoints, video processing, AI analysis, storage, publishing, and a lightweight frontend. The system needs clearer boundaries, but splitting it into microservices would add deployment and operational complexity before there is evidence that separate scaling or releases are needed.

## Decision

Keep one deployable application and organize backend code by responsibility:

- `backend/main.py` wires FastAPI routes and application services.
- `backend/routers/` owns HTTP-specific route groups.
- `backend/models/` owns request and response schemas.
- `backend/services/` owns application use cases and infrastructure adapters.
- `backend/utils/` owns small shared helpers.
- `tests/` covers schema validation, helpers, and service behavior.

Heavy work stays asynchronous in Celery. Redis remains the current job state, auth, cache, and post collection store until the product needs relational guarantees or richer queries.

## Consequences

The codebase stays simple to run and deploy, while service classes make business flows easier to test. If a module later needs separate scaling, its use case/service boundary gives us a natural extraction point.
