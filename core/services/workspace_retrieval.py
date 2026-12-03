"""Internal, publication-scoped retrieval; no HTTP route or shared-access activation."""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal, TypeAlias
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.schemas.search import (
    HybridSearchRequest,
    KeywordMatch,
    KeywordSearchRequest,
    SemanticMatch,
    SemanticSearchRequest,
)
from core.contracts import SHA, Contract
from core.services import (
    hybrid_retrieval,
    keyword_retrieval,
    resource_authorization,
    semantic_retrieval,
    workspace_publication,
)
from core.services.keyword_retrieval import SearchLimits, Snapshot
from core.services.resource_authorization import (
    ResourcePermission,
    WorkspacePublicationScope,
)
from ingestion.embeddings.approved import EmbeddingError, validate_vectors
from rag.retriever.revision_rrf import fuse


@dataclass(frozen=True, slots=True)
class PersonalRetrievalContext:
    """Legacy owner scope; authorization remains in existing personal services."""

    principal_id: str | UUID
    repository_id: str | UUID
    revision_id: str | UUID


@dataclass(frozen=True, slots=True)
class WorkspacePublicationRetrievalContext:
    """Exact publication scope. All identities are re-resolved from current DB state."""

    principal_id: str | UUID
    workspace_id: str | UUID
    publication_id: str | UUID
    repository_id: str | UUID
    revision_ids: tuple[str | UUID, ...]
    permission: ResourcePermission = ResourcePermission.RETRIEVAL


RetrievalContext: TypeAlias = PersonalRetrievalContext | WorkspacePublicationRetrievalContext


class WorkspaceEvidence(Contract):
    """Canonical source citation produced from one verified pinned chunk."""

    workspace_id: UUID
    publication_id: UUID
    repository_id: UUID
    revision_id: UUID
    source_id: UUID
    chunk_id: UUID
    commit_sha: SHA
    path: str = Field(max_length=1024)
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    quote: str = Field(max_length=16 * 1024)

    @model_validator(mode="after")
    def ordered_lines(self):
        if self.line_end < self.line_start:
            raise ValueError("Invalid citation line range")
        return self


class WorkspaceMatch(Contract):
    evidence: WorkspaceEvidence
    rank: int = Field(ge=1)
    bm25_score: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    cosine_distance: float | None = Field(default=None, allow_inf_nan=False)
    rrf_score: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    keyword_rank: int | None = None
    semantic_rank: int | None = None
    retrieval_source: Literal["keyword", "semantic", "both"]


class WorkspaceRetrievalResponse(Contract):
    workspace_id: UUID
    publication_id: UUID
    repository_id: UUID
    revision_ids: list[UUID]
    mode: Literal["keyword", "semantic", "hybrid"]
    query_character_count: int = Field(ge=1)
    query_term_count: int | None = Field(default=None, ge=0)
    candidate_count: int = Field(ge=0)
    keyword_match_count: int | None = Field(default=None, ge=0)
    semantic_match_count: int | None = Field(default=None, ge=0)
    configuration_fingerprint: str | None = None
    matches: list[WorkspaceMatch]


@dataclass(frozen=True, slots=True)
class _AuthorizedScope:
    principal_id: str
    workspace_id: str
    publication_id: str
    repository_id: str
    profile_id: str
    resource_owner_id: str
    revision_shas: tuple[tuple[str, str], ...]
    permission_role: str

    @property
    def revision_ids(self):
        return tuple(revision for revision, _ in self.revision_shas)

    @property
    def signature(self):
        return hashlib.sha256(
            json.dumps(
                [
                    self.principal_id,
                    self.workspace_id,
                    self.publication_id,
                    self.repository_id,
                    self.profile_id,
                    self.resource_owner_id,
                    self.permission_role,
                    self.revision_shas,
                ],
                separators=(",", ":"),
            ).encode()
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class _Corpus:
    chunks: tuple


def _uuid(value, *, status=404):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status, "Workspace publication not found") from None


def _workspace_context(context: WorkspacePublicationRetrievalContext):
    principal = _uuid(context.principal_id, status=401)
    workspace = _uuid(context.workspace_id)
    publication = _uuid(context.publication_id)
    repository = _uuid(context.repository_id)
    if not isinstance(context.revision_ids, tuple) or not 1 <= len(context.revision_ids) <= 100:
        raise HTTPException(404, "Workspace publication not found")
    revisions = tuple(_uuid(value) for value in context.revision_ids)
    if len(set(revisions)) != len(revisions):
        raise HTTPException(404, "Workspace publication not found")
    try:
        permission = ResourcePermission(context.permission)
    except (ValueError, TypeError):
        raise HTTPException(403, "Permission denied") from None
    if permission is not ResourcePermission.RETRIEVAL:
        raise HTTPException(403, "Permission denied")
    return principal, workspace, publication, repository, revisions


async def _authorize(
    db: AsyncSession, context: WorkspacePublicationRetrievalContext
) -> _AuthorizedScope:
    """Lock and verify live authorization, pins, consent/approval and owner eligibility."""
    principal, workspace_id, publication_id, repository_id, revision_ids = _workspace_context(
        context
    )
    workspace, members = await workspace_publication._locked_workspace_members(db, workspace_id)
    requester = workspace_publication._active_member(members, principal)
    if workspace.status != "active" or requester is None:
        raise workspace_publication._not_found()
    publication_identity = (
        await db.execute(
            select(
                workspace_publication.WorkspaceRepositoryPublication.resource_owner_id,
                workspace_publication.WorkspaceRepositoryPublication.repository_id,
            ).where(
                workspace_publication.WorkspaceRepositoryPublication.id == publication_id,
                workspace_publication.WorkspaceRepositoryPublication.workspace_id == workspace_id,
            )
        )
    ).one_or_none()
    if publication_identity is None or publication_identity.repository_id != repository_id:
        raise workspace_publication._not_found()
    owner_id = publication_identity.resource_owner_id
    if workspace_publication._active_member(members, owner_id) is None:
        raise workspace_publication._not_found()
    active_users = await workspace_publication._lock_active_users(
        db, {principal, owner_id}, read_only=True
    )
    if principal not in active_users or owner_id not in active_users:
        raise workspace_publication._not_found()
    publication = await workspace_publication._lock_publication(
        db, workspace_id, publication_id, read_only=True
    )
    if (
        publication.status != "active"
        or publication.repository_id != repository_id
        or publication.resource_owner_id != owner_id
    ):
        raise workspace_publication._not_found()
    resource = await workspace_publication._lock_current_repository(
        db, repository_id, owner_id, read_only=True
    )
    if resource is None or not resource.owner_active:
        raise workspace_publication._not_found()
    profile_id = str(resource.profile_id)
    if (
        resource.repository_id != repository_id
        or resource.repository_profile_id != profile_id
        or profile_id != publication.profile_id
    ):
        raise workspace_publication._not_found()
    revision_shas = await workspace_publication._lock_revisions(
        db, repository_id, profile_id, list(revision_ids), read_only=True
    )
    pins = await workspace_publication._lock_pins(db, publication_id, read_only=True)
    pin_scope = {
        (pin.workspace_id, pin.repository_id, pin.profile_id, pin.revision_id) for pin in pins
    }
    if set(revision_ids) != set(revision_shas) or any(
        (workspace_id, repository_id, profile_id, revision_id) not in pin_scope
        for revision_id in revision_ids
    ):
        raise workspace_publication._not_found()

    role_value = requester.role
    for revision_id in revision_ids:
        candidate_scope = WorkspacePublicationScope(
            workspace_id, repository_id, publication_id, revision_id
        )
        for permission in (ResourcePermission.RETRIEVAL, ResourcePermission.EVIDENCE_READ):
            candidate = await resource_authorization._validate_workspace_publication_candidate(
                db, principal, candidate_scope, permission
            )
            if (
                candidate.profile_id != profile_id
                or candidate.resource_owner_id != owner_id
                or candidate.role.value != role_value
            ):
                raise workspace_publication._not_found()
        if not await workspace_publication._has_canonical_audit_provenance(
            db, publication, revision_id, revision_shas[revision_id]
        ):
            raise workspace_publication._not_found()
    return _AuthorizedScope(
        principal,
        workspace_id,
        publication_id,
        repository_id,
        profile_id,
        owner_id,
        tuple(sorted(revision_shas.items())),
        role_value,
    )


def _remaining_limits(limits: SearchLimits, totals: dict) -> SearchLimits:
    remaining_sources = limits.sources - totals["sources"]
    remaining_chunks = limits.chunks - totals["chunks"]
    remaining_corpus = min(
        limits.corpus_bytes - totals["source_bytes"],
        limits.corpus_bytes - totals["chunk_bytes"],
    )
    remaining_metadata = limits.metadata_bytes - totals["metadata_bytes"]
    if min(remaining_sources, remaining_chunks, remaining_corpus, remaining_metadata) < 0:
        raise HTTPException(413, "Workspace retrieval resource limit exceeded")
    return SearchLimits(
        sources=remaining_sources,
        chunks=remaining_chunks,
        corpus_bytes=remaining_corpus,
        metadata_bytes=remaining_metadata,
        tokens=limits.tokens,
        excerpt_bytes=limits.excerpt_bytes,
        response_bytes=limits.response_bytes,
    )


def _add_snapshot(totals, snapshot: Snapshot, limits: SearchLimits):
    totals["sources"] += snapshot.source_count
    totals["chunks"] += snapshot.chunk_count
    totals["source_bytes"] += snapshot.source_bytes
    totals["chunk_bytes"] += snapshot.chunk_bytes
    totals["metadata_bytes"] += snapshot.metadata_bytes
    if (
        totals["sources"] > limits.sources
        or totals["chunks"] > limits.chunks
        or totals["source_bytes"] > limits.corpus_bytes
        or totals["chunk_bytes"] > limits.corpus_bytes
        or totals["metadata_bytes"] > limits.metadata_bytes
    ):
        raise HTTPException(413, "Workspace retrieval resource limit exceeded")


async def _capture_snapshots(db, scope: _AuthorizedScope, limits: SearchLimits):
    totals = {
        key: 0 for key in ("sources", "chunks", "source_bytes", "chunk_bytes", "metadata_bytes")
    }
    snapshots = {}
    for revision_id, expected_sha in scope.revision_shas:
        snapshot = await keyword_retrieval._snapshot(
            db,
            scope.resource_owner_id,
            scope.repository_id,
            revision_id,
            _remaining_limits(limits, totals),
        )
        if snapshot.sha != expected_sha:
            raise workspace_publication._not_found()
        _add_snapshot(totals, snapshot, limits)
        snapshots[revision_id] = snapshot
        await db.rollback()
    return snapshots


def _snapshot_signature(snapshots):
    return hashlib.sha256(
        json.dumps(
            [
                (revision, snapshot.digest, snapshot.sha)
                for revision, snapshot in sorted(snapshots.items())
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _scope_chunks(snapshots):
    entries = {}
    chunks = []
    for revision_id, snapshot in sorted(snapshots.items()):
        for chunk, path in snapshot.chunks:
            ident = str(chunk.id)
            if ident in entries:
                raise workspace_publication._not_found()
            entries[ident] = (revision_id, snapshot.sha, path, chunk)
            chunks.append((chunk, path))
    return _Corpus(tuple(chunks)), entries


def _evidence(scope: _AuthorizedScope, entry):
    revision_id, commit_sha, path, chunk = entry
    return WorkspaceEvidence(
        workspace_id=scope.workspace_id,
        publication_id=scope.publication_id,
        repository_id=scope.repository_id,
        revision_id=revision_id,
        source_id=chunk.source_id,
        chunk_id=chunk.id,
        commit_sha=commit_sha,
        path=path,
        line_start=chunk.line_start,
        line_end=chunk.line_end,
        quote=chunk.text,
    )


async def _capture_views(db, scope, config, limits):
    totals = {
        key: 0 for key in ("sources", "chunks", "source_bytes", "chunk_bytes", "metadata_bytes")
    }
    views = {}
    for revision_id, _ in scope.revision_shas:
        view = await semantic_retrieval.view(
            db,
            scope.resource_owner_id,
            scope.repository_id,
            revision_id,
            config,
            _remaining_limits(limits, totals),
        )
        _add_snapshot(totals, view.snapshot, limits)
        views[revision_id] = view
        await db.rollback()
    return views


def _views_match(before, after):
    return set(before) == set(after) and all(
        before[revision].signature == after[revision].signature for revision in before
    )


async def _authorize_and_snapshots(db, context, limits):
    authorized = await _authorize(db, context)
    await db.rollback()
    snapshots = await _capture_snapshots(db, authorized, limits)
    return authorized, snapshots


async def _authorize_and_views(db, context, config, limits):
    authorized = await _authorize(db, context)
    await db.rollback()
    views = await _capture_views(db, authorized, config, limits)
    return authorized, views


async def _current_keyword_state(db, context, initial_scope, initial_signature, limits):
    current_scope, current = await _authorize_and_snapshots(db, context, limits)
    if (
        current_scope.signature != initial_scope.signature
        or _snapshot_signature(current) != initial_signature
    ):
        raise HTTPException(404, "Workspace publication not found")
    return current_scope, current


async def _current_vector_state(db, context, initial_scope, initial_views, config, limits):
    current_scope, current_views = await _authorize_and_views(db, context, config, limits)
    if current_scope.signature != initial_scope.signature or not _views_match(
        initial_views, current_views
    ):
        raise HTTPException(404, "Workspace publication not found")
    return current_scope, current_views


async def _vector_matches(db, scope, views, config, vector, top_k):
    candidates = []
    for revision_id, view in views.items():
        count = len(view.snapshot.chunks)
        if not count:
            continue
        rows = await semantic_retrieval.distances(
            db,
            scope.resource_owner_id,
            view,
            config,
            vector,
            min(top_k, count),
        )
        for row in rows:
            candidates.append((row.cosine_distance, revision_id, row.id))
    candidates.sort(key=lambda item: (item[0], item[2], item[1]))
    return candidates[:top_k]


def _response(limits: SearchLimits, **values) -> WorkspaceRetrievalResponse:
    response = WorkspaceRetrievalResponse(**values)
    if len(response.model_dump_json().encode("utf-8")) > limits.response_bytes:
        raise HTTPException(413, "Workspace retrieval response limit exceeded")
    return response


async def search(
    db: AsyncSession,
    context: RetrievalContext,
    request,
) -> WorkspaceRetrievalResponse | object:
    """Retrieve only within an authorized published revision set.

    This service is intentionally not wired to an HTTP route, worker, report, or MCP
    tool. Personal scopes delegate to their unchanged owner-only services.
    """
    if db.new or db.dirty or db.deleted:
        raise RuntimeError("Retrieval requires a clean session")
    mode = (
        request.get("mode", "keyword")
        if isinstance(request, dict)
        else getattr(request, "mode", "keyword")
    )
    if isinstance(context, PersonalRetrievalContext):
        if mode == "semantic":
            return await semantic_retrieval.search(
                db,
                context.principal_id,
                context.repository_id,
                context.revision_id,
                request,
            )
        if mode == "hybrid":
            return await hybrid_retrieval.search(
                db,
                context.principal_id,
                context.repository_id,
                context.revision_id,
                request,
            )
        return await keyword_retrieval.search(
            db,
            context.principal_id,
            context.repository_id,
            context.revision_id,
            request,
        )
    if not isinstance(context, WorkspacePublicationRetrievalContext):
        raise HTTPException(403, "Retrieval scope is not enabled")

    if mode not in {"keyword", "semantic", "hybrid"}:
        raise HTTPException(422, "Unsupported retrieval mode")
    if mode == "keyword":
        request = KeywordSearchRequest.model_validate(request)
    elif mode == "semantic":
        request = SemanticSearchRequest.model_validate(request)
    else:
        request = HybridSearchRequest.model_validate(request)
    if (
        len(request.query) > semantic_retrieval.settings.keyword_search_max_query_characters
        or request.top_k > semantic_retrieval.settings.keyword_search_max_top_k
    ):
        raise HTTPException(422, "Query or top_k exceeds configured search limit")
    if mode != "keyword" and request.index_id is not None:
        raise HTTPException(404, "Retrieval index not found")
    limits = SearchLimits.configured()

    if mode == "keyword":
        initial_scope, snapshots = await _authorize_and_snapshots(db, context, limits)
        initial_digest = _snapshot_signature(snapshots)
        corpus, entries = _scope_chunks(snapshots)
        await db.rollback()
        ordered, term_count = await keyword_retrieval.rank_snapshot(corpus, request.query, limits)
        current_scope, current_snapshots = await _current_keyword_state(
            db, context, initial_scope, initial_digest, limits
        )
        _, current_entries = _scope_chunks(current_snapshots)
        matches = [
            WorkspaceMatch(
                evidence=_evidence(current_scope, current_entries[ident]),
                rank=position,
                bm25_score=score,
                retrieval_source="keyword",
            )
            for position, (ident, score) in enumerate(ordered[: request.top_k], 1)
        ]
        return _response(
            limits,
            workspace_id=current_scope.workspace_id,
            publication_id=current_scope.publication_id,
            repository_id=current_scope.repository_id,
            revision_ids=list(current_scope.revision_ids),
            mode="keyword",
            query_character_count=len(request.query),
            query_term_count=term_count,
            candidate_count=len(entries),
            keyword_match_count=len(ordered),
            matches=matches,
        )

    config = semantic_retrieval.configuration(request.configuration)
    config.bound(request.query, query=True)
    initial_scope, initial_views = await _authorize_and_views(db, context, config, limits)
    initial_views_digest = {revision: view.signature for revision, view in initial_views.items()}
    snapshots = {revision: view.snapshot for revision, view in initial_views.items()}
    corpus, entries = _scope_chunks(snapshots)
    depth = request.top_k if mode == "semantic" else hybrid_retrieval.candidate_depth(request.top_k)
    keyword_ordered = None
    keyword_term_count = None
    if mode == "hybrid":
        keyword_ordered, keyword_term_count = await keyword_retrieval.rank_snapshot(
            corpus, request.query, limits
        )
    await db.rollback()

    used = 0

    async def reserve():
        nonlocal used
        maximum = min(
            config.max_requests,
            semantic_retrieval.settings.semantic_search_max_provider_requests,
        )
        if used >= maximum:
            raise EmbeddingError("request_budget")
        if (
            semantic_retrieval.configuration(request.configuration).fingerprint
            != config.fingerprint
        ):
            raise semantic_retrieval.conflict()
        await _current_vector_state(db, context, initial_scope, initial_views, config, limits)
        await db.rollback()
        used += 1

    vector = None
    if len(entries):
        provider = semantic_retrieval.retrieval_indexing.make_provider(config)
        vector = validate_vectors(
            [await provider.embed_query(request.query, reserve)], 1, config.dimensions
        )[0]
    if semantic_retrieval.configuration(request.configuration).fingerprint != config.fingerprint:
        raise semantic_retrieval.conflict()
    _, current_views = await _current_vector_state(
        db, context, initial_scope, initial_views, config, limits
    )
    vector_rows = (
        await _vector_matches(db, initial_scope, current_views, config, vector, depth)
        if vector is not None
        else []
    )
    await db.rollback()
    current_scope, final_views = await _current_vector_state(
        db, context, initial_scope, initial_views, config, limits
    )
    final_entries = _scope_chunks(
        {revision: view.snapshot for revision, view in final_views.items()}
    )[1]
    if {revision: view.signature for revision, view in final_views.items()} != initial_views_digest:
        raise HTTPException(404, "Workspace publication not found")

    semantic_matches = []
    for position, (distance, _revision_id, chunk_id) in enumerate(vector_rows, 1):
        entry = final_entries[str(chunk_id)]
        semantic_matches.append(
            SemanticMatch(
                source_id=entry[3].source_id,
                chunk_id=entry[3].id,
                path=entry[2],
                commit_sha=entry[1],
                line_start=entry[3].line_start,
                line_end=entry[3].line_end,
                excerpt=entry[3].text,
                cosine_distance=distance,
                rank=position,
            )
        )
    if mode == "semantic":
        return _response(
            limits,
            workspace_id=current_scope.workspace_id,
            publication_id=current_scope.publication_id,
            repository_id=current_scope.repository_id,
            revision_ids=list(current_scope.revision_ids),
            mode="semantic",
            query_character_count=len(request.query),
            candidate_count=len(final_entries),
            semantic_match_count=len(vector_rows),
            configuration_fingerprint=config.fingerprint,
            matches=[
                WorkspaceMatch(
                    evidence=_evidence(current_scope, final_entries[str(match.chunk_id)]),
                    rank=match.rank,
                    cosine_distance=match.cosine_distance,
                    retrieval_source="semantic",
                )
                for match in semantic_matches[: request.top_k]
            ],
        )

    keyword_candidates = []
    keyword_total = len(keyword_ordered or [])
    for position, (ident, score) in enumerate((keyword_ordered or [])[:depth], 1):
        entry = final_entries[ident]
        keyword_candidates.append(
            KeywordMatch(
                source_id=entry[3].source_id,
                chunk_id=entry[3].id,
                path=entry[2],
                commit_sha=entry[1],
                line_start=entry[3].line_start,
                line_end=entry[3].line_end,
                excerpt=entry[3].text,
                bm25_score=score,
                rank=position,
            )
        )
    fused = fuse(keyword_candidates, semantic_matches, request.top_k)
    results = []
    for position, match in enumerate(fused, 1):
        entry = final_entries[str(match.chunk_id)]
        results.append(
            WorkspaceMatch(
                evidence=_evidence(current_scope, entry),
                rank=position,
                bm25_score=match.bm25_score,
                cosine_distance=match.cosine_distance,
                rrf_score=match.rrf_score,
                keyword_rank=match.keyword_rank,
                semantic_rank=match.semantic_rank,
                retrieval_source=match.retrieval_source,
            )
        )
    return _response(
        limits,
        workspace_id=current_scope.workspace_id,
        publication_id=current_scope.publication_id,
        repository_id=current_scope.repository_id,
        revision_ids=list(current_scope.revision_ids),
        mode="hybrid",
        query_character_count=len(request.query),
        query_term_count=keyword_term_count,
        candidate_count=len(final_entries),
        keyword_match_count=keyword_total,
        semantic_match_count=len(vector_rows),
        configuration_fingerprint=config.fingerprint,
        matches=results,
    )


async def resolve_evidence(
    db: AsyncSession,
    context: WorkspacePublicationRetrievalContext,
    evidence: WorkspaceEvidence,
) -> WorkspaceEvidence:
    """Resolve/revalidate a citation; its IDs are selectors, never capabilities."""
    if not isinstance(evidence, WorkspaceEvidence):
        try:
            evidence = WorkspaceEvidence.model_validate(evidence)
        except (ValueError, TypeError):
            raise workspace_publication._not_found() from None
    principal, workspace_id, publication_id, repository_id, revision_ids = _workspace_context(
        context
    )
    if (
        str(evidence.workspace_id) != workspace_id
        or str(evidence.publication_id) != publication_id
        or str(evidence.repository_id) != repository_id
        or str(evidence.revision_id) not in revision_ids
    ):
        raise workspace_publication._not_found()
    scope = await _authorize(db, context)
    if str(evidence.revision_id) not in scope.revision_ids:
        raise workspace_publication._not_found()
    await db.rollback()
    snapshot = await keyword_retrieval._snapshot(
        db,
        scope.resource_owner_id,
        scope.repository_id,
        str(evidence.revision_id),
        SearchLimits.configured(),
    )
    match = next(
        (
            (chunk, path)
            for chunk, path in snapshot.chunks
            if str(chunk.id) == str(evidence.chunk_id)
        ),
        None,
    )
    if (
        snapshot.sha != str(evidence.commit_sha)
        or match is None
        or str(match[0].source_id) != str(evidence.source_id)
        or match[1] != evidence.path
        or match[0].line_start != evidence.line_start
        or match[0].line_end != evidence.line_end
        or match[0].text != evidence.quote
    ):
        raise workspace_publication._not_found()
    await db.rollback()
    canonical = await workspace_publication.read_canonical_source(
        db,
        principal,
        workspace_id=workspace_id,
        publication_id=publication_id,
        repository_id=repository_id,
        revision_id=str(evidence.revision_id),
        source_id=str(evidence.source_id),
    )
    if (
        canonical.source_type != "repo"
        or canonical.path != evidence.path
        or canonical.commit_sha != evidence.commit_sha
        or canonical.text is None
    ):
        raise workspace_publication._not_found()
    if (
        canonical.source_id != str(evidence.source_id)
        or match[0].line_start != evidence.line_start
        or match[0].line_end != evidence.line_end
        or match[0].text
        != "\n".join(canonical.text.splitlines()[match[0].line_start - 1 : match[0].line_end])
    ):
        raise workspace_publication._not_found()
    return evidence
