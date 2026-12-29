"""Admin analytics, CSV export, and refund operations service."""

import csv
import io
from collections import defaultdict
from datetime import datetime
from uuid import UUID

from refundos_database import (
    AuditLog,
    RefundExecution,
    RefundExecutionStatus,
    RefundRequest,
    RefundRequestStatus,
)
from refundos_shared_schemas import (
    CurrencyAnalytics,
    DailyTrendPoint,
    OperationsAnalyticsResponse,
    OperationsExecutionItem,
    OperationsRefundItem,
    OperationsRefundListResponse,
    RecentActivityItem,
)
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


async def compute_operations_analytics(
    session: AsyncSession,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> OperationsAnalyticsResponse:
    """Compute tenant-scoped analytics keeping currencies strictly separate."""
    # Aggregate the two populations separately so retries never multiply request totals.
    day = func.date(func.timezone("UTC", RefundRequest.created_at)).label("request_day")
    currency = func.upper(RefundRequest.currency).label("currency")
    filters = []
    if date_from is not None:
        filters.append(RefundRequest.created_at >= date_from)
    if date_to is not None:
        filters.append(RefundRequest.created_at <= date_to)
    requests = await session.execute(
        select(
            day,
            currency,
            RefundRequest.status,
            func.count().label("request_count"),
            func.sum(
                func.coalesce(
                    RefundRequest.requested_amount_minor, RefundRequest.approved_amount_minor, 0
                )
            ).label("requested"),
            func.sum(func.coalesce(RefundRequest.approved_amount_minor, 0)).label("approved"),
        )
        .where(*filters)
        .group_by(day, currency, RefundRequest.status)
    )
    executions = await session.execute(
        select(
            day,
            currency,
            RefundExecution.status,
            func.sum(RefundExecution.amount_minor).label("amount"),
        )
        .select_from(RefundRequest)
        .join(RefundExecution, RefundExecution.refund_request_id == RefundRequest.id)
        .where(*filters)
        .group_by(day, currency, RefundExecution.status)
    )

    status_dist: dict[str, int] = defaultdict(int)
    pending_approvals = 0
    reconciliation_backlog = 0
    risk_review_count = 0

    ccy_buckets: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "requested": 0,
            "approved": 0,
            "succeeded": 0,
            "pending": 0,
            "count": 0,
        }
    )
    daily_counts: dict[str, int] = defaultdict(int)
    daily_succeeded: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for row in requests:
        status, count = row.status, row.request_count
        status_dist[status] += count
        if status in (RefundRequestStatus.AWAITING_HUMAN_APPROVAL, RefundRequestStatus.RISK_REVIEW):
            pending_approvals += count
        if status == RefundRequestStatus.RISK_REVIEW:
            risk_review_count += count
        if status == RefundRequestStatus.RECONCILIATION_REQUIRED:
            reconciliation_backlog += count
        bucket = ccy_buckets[row.currency]
        bucket["count"] += count
        bucket["requested"] += int(row.requested)
        bucket["approved"] += int(row.approved)
        daily_counts[row.request_day.isoformat()] += count

    for execution in executions:
        ccy, status, amount = execution.currency, execution.status, execution.amount
        if status == RefundExecutionStatus.SUCCEEDED:
            ccy_buckets[ccy]["succeeded"] += int(amount)
            daily_succeeded[execution.request_day.isoformat()][ccy] += int(amount)
        elif status in (
            RefundExecutionStatus.SUBMITTED,
            RefundExecutionStatus.PROCESSING,
            RefundExecutionStatus.RECONCILIATION_REQUIRED,
        ):
            ccy_buckets[ccy]["pending"] += int(amount)

    currency_metrics = {
        ccy: CurrencyAnalytics(
            currency=ccy,
            total_requested_minor=vals["requested"],
            total_approved_minor=vals["approved"],
            total_succeeded_minor=vals["succeeded"],
            total_pending_minor=vals["pending"],
            request_count=vals["count"],
        )
        for ccy, vals in sorted(ccy_buckets.items())
    }

    daily_trends = [
        DailyTrendPoint(
            date=day,
            request_count=count,
            succeeded_by_currency_minor=dict(daily_succeeded[day]),
        )
        for day, count in sorted(daily_counts.items())
    ]

    recent_audits = (
        (await session.execute(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(15)))
        .scalars()
        .all()
    )

    return OperationsAnalyticsResponse(
        total_refund_requests=sum(status_dist.values()),
        pending_approvals_count=pending_approvals,
        reconciliation_backlog_count=reconciliation_backlog,
        risk_review_count=risk_review_count,
        status_distribution=dict(status_dist),
        currency_metrics=currency_metrics,
        daily_trends=daily_trends,
        recent_activity=[
            RecentActivityItem(
                id=a.id,
                action=a.action,
                resource_type=a.resource_type,
                resource_id=a.resource_id,
                created_at=a.created_at,
            )
            for a in recent_audits
        ],
    )


async def export_analytics_csv(
    session: AsyncSession,
    *,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> str:
    """Export redacted refund analytics rows as CSV."""
    stmt = select(RefundRequest).order_by(RefundRequest.created_at.desc())
    if date_from is not None:
        stmt = stmt.where(RefundRequest.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(RefundRequest.created_at <= date_to)
    requests = (await session.execute(stmt)).scalars().all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "refund_request_id",
            "order_id",
            "status",
            "currency",
            "requested_amount_minor",
            "approved_amount_minor",
            "policy_version",
            "created_at",
        ]
    )
    for req in requests:
        writer.writerow(
            [
                str(req.id),
                str(req.order_id),
                req.status,
                req.currency,
                req.requested_amount_minor if req.requested_amount_minor is not None else "",
                req.approved_amount_minor if req.approved_amount_minor is not None else "",
                req.policy_version,
                req.created_at.isoformat(),
            ]
        )
    return buf.getvalue()


async def list_operations_refunds(
    session: AsyncSession,
    *,
    status_filter: str | None = None,
    reconciliation_status: str | None = None,
    search: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 20,
    offset: int = 0,
) -> OperationsRefundListResponse:
    """Paginated refund operations list with execution history and redacted errors."""
    stmt = select(RefundRequest)
    if status_filter:
        stmt = stmt.where(RefundRequest.status == status_filter)
    if date_from is not None:
        stmt = stmt.where(RefundRequest.created_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(RefundRequest.created_at <= date_to)
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(RefundRequest.reason.ilike(term), cast(RefundRequest.id, String).ilike(term))
        )
    if reconciliation_status:
        sub = select(RefundExecution.refund_request_id).where(
            RefundExecution.reconciliation_status == reconciliation_status
        )
        stmt = stmt.where(RefundRequest.id.in_(sub))

    total = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    )
    rows = (
        (
            await session.execute(
                stmt.order_by(RefundRequest.created_at.desc(), RefundRequest.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )

    req_ids = [r.id for r in rows]
    execs_by_req: dict[UUID, list[OperationsExecutionItem]] = defaultdict(list)
    if req_ids:
        execs = (
            (
                await session.execute(
                    select(RefundExecution)
                    .where(RefundExecution.refund_request_id.in_(req_ids))
                    .order_by(RefundExecution.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        for ex in execs:
            execs_by_req[ex.refund_request_id].append(
                OperationsExecutionItem(
                    id=ex.id,
                    provider=ex.provider,
                    provider_refund_id=ex.provider_refund_id,
                    amount_minor=ex.amount_minor,
                    currency=ex.currency,
                    status=ex.status,
                    reconciliation_status=ex.reconciliation_status,
                    last_error_code=ex.last_error_code,
                    last_error_detail=ex.last_error_detail,
                    submitted_at=ex.submitted_at,
                    completed_at=ex.completed_at,
                )
            )

    return OperationsRefundListResponse(
        items=[
            OperationsRefundItem(
                id=r.id,
                order_id=r.order_id,
                status=r.status,
                requested_amount_minor=r.requested_amount_minor,
                approved_amount_minor=r.approved_amount_minor,
                currency=r.currency,
                policy_version=r.policy_version,
                reason=r.reason,
                executions=execs_by_req.get(r.id, []),
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            for r in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
