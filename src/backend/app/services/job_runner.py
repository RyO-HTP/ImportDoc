from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_audit
from ..config import parallel_limit, DEFAULT_PARALLEL_DOCUMENTS
from ..db import session_scope
from ..models import Document, ExtractedField, Job, JobDocumentStage, Shipment, utcnow
from .llm import LLMClient
from . import pipeline

log = logging.getLogger("importdoc.jobs")

StageCallback = Callable[[int, str], Awaitable[None]]

# Pipeline stages reported per document, in order. Either the file parses its text
# layer (PARSING) or it is rendered to an image, but the UI always sees the same plan
# so the stepper does not jump around between documents.
DOCUMENT_STAGES = ("PARSING", "CLASSIFYING", "EXTRACTING", "PERSISTING")
FINAL_STAGE = "FINALIZING"



# A transient SQLite write error on the progress tables is retried on this cadence;
# after the last delay the update is dropped so processing can continue.
_PROGRESS_RETRY_DELAYS = (0.25, 1.0, 3.0)


async def _update_progress(job_id: int, _retry: int = 0, **values) -> None:
    """Overwrite job progress fields. Only called between files, never per stage.

    Best-effort by design: progress cosmetics must never fail (or roll back) the
    document processing that reported them.
    """
    try:
        async with session_scope() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status not in {"PENDING", "RUNNING"}:
                return
            for key, value in values.items():
                setattr(job, key, value)
            job.updated_at = utcnow()
    except SQLAlchemyError as exc:
        if _retry < len(_PROGRESS_RETRY_DELAYS):
            await asyncio.sleep(_PROGRESS_RETRY_DELAYS[_retry])
            return await _update_progress(job_id, _retry=_retry + 1, **values)
        log.warning("progress update for job %s failed (continuing): %s", job_id, exc)


# Live stages live in their own table, one row per in-flight file. SQLite has no row
# locks (`with_for_update` compiles to a plain SELECT), so editing a shared JSON map
# would lose entries when two files report at once; an upsert on a unique key cannot.
# The map in the API response is projected from these rows, never stored twice.
async def _set_document_stage(
    job_id: int, document_id: int, stage: str | None, attempt: int | None = None, _retry: int = 0
) -> None:
    try:
        async with session_scope() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status not in {"PENDING", "RUNNING"}:
                return
            if attempt is not None and attempt != job.attempts:
                # A worker whose lease expired must not publish into the retry that replaced it.
                return
            if stage is None:
                await session.execute(
                    delete(JobDocumentStage).where(
                        JobDocumentStage.job_id == job_id,
                        JobDocumentStage.document_id == document_id,
                    )
                )
                await session.execute(
                    update(Job).where(Job.id == job_id, Job.attempts == job.attempts).values(
                        document_done=case((Job.document_done < Job.document_total, Job.document_done + 1),
                                           else_=Job.document_total),
                        current_document_id=case((Job.current_document_id == document_id, None),
                                                 else_=Job.current_document_id),
                        current_stage=case((Job.current_document_id == document_id, None), else_=Job.current_stage),
                        updated_at=utcnow(),
                    )
                )
                return
            await session.execute(
                sqlite_insert(JobDocumentStage)
                .values(job_id=job_id, document_id=document_id, stage=stage, attempt=job.attempts)
                .on_conflict_do_update(
                    index_elements=[JobDocumentStage.job_id, JobDocumentStage.document_id],
                    set_={"stage": stage},
                )
            )
            job.current_stage = stage
            job.current_document_id = document_id
            job.updated_at = utcnow()
    except SQLAlchemyError as exc:
        # The stage table only feeds the UI stepper, so a write that cannot succeed
        # must not abort the extraction that reported the stage. Retry first: losing
        # a completion update would leave `document_done` permanently short.
        if _retry < len(_PROGRESS_RETRY_DELAYS):
            await asyncio.sleep(_PROGRESS_RETRY_DELAYS[_retry])
            return await _set_document_stage(job_id, document_id, stage, attempt, _retry=_retry + 1)
        log.warning("stage update for job %s doc %s failed (continuing): %s", job_id, document_id, exc)
async def refresh_shipment_status(session: AsyncSession, shipment_id: int) -> None:
    shipment = await session.get(Shipment, shipment_id)
    if shipment is None:
        return
    statuses = (await session.execute(select(Document.status).where(Document.shipment_id == shipment_id))).scalars().all()
    if not statuses:
        shipment.status = "DRAFT"
        return
    if any(s in {"PROCESSING", "UPLOADED", "CLASSIFIED"} for s in statuses):
        shipment.status = "PROCESSING"
        return
    unreviewed = (
        await session.execute(
            select(func.count())
            .select_from(ExtractedField)
            .join(Document, ExtractedField.document_id == Document.id)
            .where(
                Document.shipment_id == shipment_id,
                ExtractedField.critical.is_(True),
                or_(
                    ExtractedField.review_status.in_(["UNREVIEWED", "NEEDS_REVIEW"]),
                    ExtractedField.grounding_verified.is_(False),
                ),
            )
        )
    ).scalar_one()
    if any(s == "FAILED" for s in statuses) or unreviewed > 0:
        shipment.status = "NEEDS_REVIEW"
    else:
        shipment.status = "READY_TO_EXPORT"


async def run_process_job(job_id: int, llm: LLMClient) -> bool:
    """Background task body. Idempotent: documents already EXTRACTED are skipped.

    Returns False for unexpected processing errors so the worker can retry the job.
    Recorded document failures can be retried individually.
    """
    async with session_scope() as session:
        job = await session.get(Job, job_id)
        if job is None or job.status == "DONE":
            return True
        payload = dict(job.payload or {})
        attempt = job.attempts
        await session.commit()

    # Duplicate ids would run the same file twice and double-count it.
    doc_ids = list(dict.fromkeys(int(doc_id) for doc_id in (payload.get("document_ids") or [])))
    await _update_progress(
        job_id,
        document_total=len(doc_ids),
        document_done=0,
        current_document_id=None,
        current_stage=None,
    )
    async with session_scope() as session:
        await session.execute(delete(JobDocumentStage).where(JobDocumentStage.job_id == job_id))

    async def on_stage(doc_id: int, stage: str) -> None:
        await _set_document_stage(job_id, doc_id, stage, attempt)

    async def run_document(doc_id: int) -> None:
        try:
            async with session_scope() as session:
                await pipeline.process_document(
                    session, llm, doc_id, force=bool(payload.get("force")), on_stage=on_stage
                )
        except Exception as exc:
            log.exception("process job %s doc %s failed", job_id, doc_id)
            failures.append(f"doc {doc_id}: {exc}")
        finally:
            await _set_document_stage(job_id, doc_id, None, attempt)

    failures: list[str] = []
    if doc_ids:
        gate = asyncio.Semaphore(parallel_limit())

        async def run_limited(doc_id: int) -> None:
            async with gate:
                await run_document(doc_id)

        await asyncio.gather(*(run_limited(doc_id) for doc_id in doc_ids))

    async with session_scope() as session:
        await session.execute(delete(JobDocumentStage).where(JobDocumentStage.job_id == job_id))
    await _update_progress(job_id, current_document_id=None, current_stage=FINAL_STAGE)

    async with session_scope() as session:
        shipment_id = payload.get("shipment_id")
        resolution_error: str | None = None
        failed_docs = (await session.scalars(select(Document).where(
            Document.id.in_(doc_ids), Document.status == "FAILED",
        ).order_by(Document.id))).all()
        failed_doc_ids = [doc.id for doc in failed_docs]
        doc_error = None
        if failed_docs:
            detail = next((doc.error for doc in failed_docs if doc.error), "")
            doc_error = f"{len(failed_docs)}/{len(doc_ids)} chứng từ xử lý thất bại. {detail}".strip()
        if shipment_id:
            has_extracted = await session.scalar(select(Document.id).where(
                Document.shipment_id == shipment_id, Document.status == "EXTRACTED",
            ).limit(1))
            can_finalize = has_extracted is not None or not (failures or failed_doc_ids)
            try:
                if can_finalize:
                    from .resolution import resolve_shipment

                    await pipeline.upsert_parties_and_transactions(session, shipment_id)
                    report = await resolve_shipment(session, shipment_id, "tokhai_import_v1", llm)
                    if report.stale:
                        # Sources changed mid-resolve. Preserve the existing data and surface the error.
                        resolution_error = f"RESOLUTION_STALE: {report.message}"
            except Exception as exc:
                # Resolution is a separate, retryable stage: a failure here must not
                # erase the extraction that already succeeded, and must not be reported
                # as a generic worker crash. Roll back so a half-written resolution is
                # never committed by the surrounding session_scope.
                log.exception("resolution failed for shipment %s", shipment_id)
                await session.rollback()
                resolution_error = f"RESOLUTION_FAILED: {exc}"
            # Commit resolution first: the consistency check below may roll back on
            # failure, and that rollback must never discard resolved values.
            await session.commit()
            try:
                # Cross-document check only warns. Its failure is logged and stored on
                # its own run row, never added to job.error or allowed to fail the job.
                if can_finalize:
                    from . import consistency

                    await consistency.run_consistency_check(session, llm, shipment_id)
            except Exception:
                log.exception("consistency check failed for shipment %s", shipment_id)
                await session.rollback()
            await refresh_shipment_status(session, shipment_id)
        job = await session.get(Job, job_id)
        if job is not None:
            errors = [message for message in ("; ".join(failures), doc_error, resolution_error) if message]
            job.error = "; ".join(errors) if errors else None
            record_audit(session, "job", job_id, "FAILED" if failures else "DONE",
                         payload={"failures": failures, "failed_document_ids": failed_doc_ids})
    return not failures
