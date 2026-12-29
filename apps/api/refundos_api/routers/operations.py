"""Admin analytics, CSV export, refund operations, reconciliation, and observability."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from refundos_database import (
    MembershipRole,
    NotificationOutbox,
    NotificationOutboxStatus,
    ReconciliationStatus,
    RefundExecution,
    RefundExecutionStatus,
)
from refundos_shared_schemas import (
    ObservabilityResponse,
    OperationsAnalyticsResponse,
    OperationsRefundListResponse,
    ReconcileResultResponse,
)
from refundos_tenant_context import TenantContext
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import require_tenant_roles
from refundos_api.dependencies import get_payment_adapter
from refundos_api.metrics import evaluate_operational_alerts, metrics_registry
from refundos_api.payments import PaymentProviderAdapter
from refundos_api.services import (
    compute_operations_analytics,
    export_analytics_csv,
    list_operations_refunds,
    reconcile_pending_refund_executions,
)

router = APIRouter(prefix="/operations", tags=["operations"])

_OPS_ROLES = (MembershipRole.OWNER.value, MembershipRole.ADMIN.value)


@router.get(
    "/analytics",
    response_model=OperationsAnalyticsResponse,
    summary="Get currency-isolated refund analytics for the active tenant",
)
async def get_analytics(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_OPS_ROLES)),
    ],
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> OperationsAnalyticsResponse:
    """Return tenant analytics keeping every currency strictly separate."""
    _tenant_ctx, session = ctx_and_session
    return await compute_operations_analytics(session, date_from=date_from, date_to=date_to)


@router.get(
    "/analytics/export",
    summary="Export redacted refund analytics as CSV",
)
async def export_analytics(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_OPS_ROLES)),
    ],
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Response:
    """Download redacted refund analytics CSV for the active tenant."""
    _tenant_ctx, session = ctx_and_session
    csv_text = await export_analytics_csv(session, date_from=date_from, date_to=date_to)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="refundos-analytics.csv"'},
    )


@router.get(
    "/refunds",
    response_model=OperationsRefundListResponse,
    summary="Search and filter refund requests with execution history",
)
async def list_ops_refunds(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_OPS_ROLES)),
    ],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    reconciliation_status: str | None = None,
    search: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> OperationsRefundListResponse:
    """List paginated refund requests and their execution history."""
    _tenant_ctx, session = ctx_and_session
    return await list_operations_refunds(
        session,
        status_filter=status_filter,
        reconciliation_status=reconciliation_status,
        search=search,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/reconcile",
    response_model=ReconcileResultResponse,
    summary="Safely reconcile pending/timed-out refund executions",
)
async def reconcile_ops_refunds(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_OPS_ROLES)),
    ],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
) -> ReconcileResultResponse:
    """Reconcile pending refund executions without blind duplicate retries."""
    tenant_ctx, session = ctx_and_session
    reconciled = await reconcile_pending_refund_executions(
        session,
        tenant_id=tenant_ctx.tenant_id,
        payment_adapter=payment_adapter,
    )
    metrics_registry.inc("refund_reconciliations_total", len(reconciled))
    return ReconcileResultResponse(
        reconciled_count=len(reconciled),
        execution_ids=[ex.id for ex in reconciled],
    )


@router.get(
    "/observability",
    response_model=ObservabilityResponse,
    summary="Get JSON observability metrics and operational alerts",
)
async def get_observability(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_OPS_ROLES)),
    ],
) -> ObservabilityResponse:
    """Return in-process metrics, tenant backlog counts, and evaluated alerts."""
    _tenant_ctx, session = ctx_and_session
    reconciliation_backlog = int(
        (
            await session.execute(
                select(func.count(RefundExecution.id)).where(
                    RefundExecution.reconciliation_status == ReconciliationStatus.PENDING.value
                )
            )
        ).scalar_one()
    )
    failed_executions = int(
        (
            await session.execute(
                select(func.count(RefundExecution.id)).where(
                    RefundExecution.status == RefundExecutionStatus.FAILED.value
                )
            )
        ).scalar_one()
    )
    dead_letter_notifications = int(
        (
            await session.execute(
                select(func.count(NotificationOutbox.id)).where(
                    NotificationOutbox.status == NotificationOutboxStatus.DEAD_LETTER.value
                )
            )
        ).scalar_one()
    )

    counters, avg_ms = metrics_registry.snapshot()
    alerts = evaluate_operational_alerts(
        reconciliation_backlog=reconciliation_backlog,
        dead_letter_notifications=dead_letter_notifications,
        failed_executions=failed_executions,
        api_5xx_count=counters.get("http_5xx_total", 0),
    )
    return ObservabilityResponse(
        counters=counters,
        latency_avg_ms=avg_ms,
        backlog={
            "reconciliation_pending": reconciliation_backlog,
            "failed_executions": failed_executions,
            "notification_dead_letter": dead_letter_notifications,
        },
        alerts=alerts,
    )
