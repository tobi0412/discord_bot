# ADR-0003: pgvector for VectorStore v1

**Status:** Accepted
**Date:** 2026-07-10
**Deciders:** Team

## Context

The product requires A2 to ground pedagogical answers in subject-isolated KB
material selected by semantic relevance. `CONTEXT.md` already defines
`VectorStore` as an index-only port: embeddings are keyed by `chunk_id +
subject_id`, while canonical chunk text, source labels, citations, and source
versions stay in KB Store.

The backend was still TBD. The project already standardizes on Postgres,
SQLAlchemy, and Alembic in ADR-0000. Adding a separate managed vector service
would increase deployment and secret-management surface before the retrieval
contract has stabilized.

## Decision

Use Postgres with the `pgvector` extension as the v1 `VectorStore` backend.

The domain/application boundary remains unchanged:

- `application/` depends on a `VectorStore` domain port only.
- The pgvector implementation lives under `adapters/persistence/`.
- Alembic revisions under `adapters/persistence/alembic/` own the vector index
  schema and extension setup.
- KB Store remains the source of truth for text, citations, source labels, and
  source versions.
- The vector index is rebuildable from KB Store and may be deleted/recreated
  without losing canonical course material.

## Considered Options

- **pgvector (chosen):** reuses the existing Postgres footprint, migrations,
  local development model, and persistence adapter boundary. This is the lowest
  operational cost for v1 and keeps subject isolation in the same database
  family as the canonical KB rows.
- **Pinecone:** useful for managed vector scale, but adds a new external
  service, credentials, network dependency, and adapter surface before the
  retrieval model needs that scale.
- **Chroma:** useful for local experimentation, but would introduce another
  runtime service and persistence model alongside Postgres.
- **In-memory vectors:** simple for tests and prototypes, but not durable and
  not acceptable for production retrieval.

## Consequences

Positive:

- Semantic retrieval can ship without adding a new production service.
- Rebuild and migration workflows stay near existing SQLAlchemy/Alembic code.
- Subject isolation can be enforced in database queries as well as in the
  domain port contract.

Trade-offs:

- Postgres now requires the `pgvector` extension in environments that enable
  semantic retrieval.
- Very large KBs may eventually outgrow this choice; a future ADR can replace
  the adapter with Pinecone, Chroma, or another backend without changing A2.
- Embedding dimensions and index type must be chosen by the implementation
  slice and kept behind the adapter boundary.

## References

- [ADR-0000: Stack defaults](0000-team-sync.md)
- [ADR-0001: Hexagonal source layout](0001-hexagonal-layout.md)
- [Architecture: Teacher Knowledge Updates](../architecture.md#teacher-knowledge-updates)
