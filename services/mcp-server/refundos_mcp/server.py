"""FastMCP server definition exposing the 12 authenticated, tenant-scoped RefundOS tools."""

from collections.abc import Awaitable, Callable
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_http_headers
from redis.asyncio import Redis
from refundos_api.config import Settings, get_settings
from refundos_api.payments import PaymentProviderAdapter, RazorpayTestAdapter
from refundos_api.redis import create_redis_client
from refundos_database import create_async_engine_from_url, create_session_factory
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from refundos_mcp.auth import MCPCallerContext, authenticate_mcp_request
from refundos_mcp.schemas import (
    CheckRefundEligibilityInput,
    CreateRefundRequestInput,
    CreateReturnRequestInput,
    EmptyInput,
    ListOrdersInput,
    OrderIdInput,
    RefundRequestIdInput,
    ReturnRequestIdInput,
    SubmitRefundInfoInput,
)
from refundos_mcp.service import (
    svc_check_refund_eligibility,
    svc_create_refund_request,
    svc_create_return_request,
    svc_get_approval_case_details,
    svc_get_order_details,
    svc_get_refund_request_status,
    svc_get_refund_timeline,
    svc_get_return_request,
    svc_get_reviewer_availability,
    svc_list_orders,
    svc_list_pending_approvals,
    svc_submit_refund_information,
)


def _default_payment_adapter(settings: Settings) -> PaymentProviderAdapter:
    key_secret = (
        settings.razorpay_key_secret.get_secret_value() if settings.razorpay_key_secret else ""
    )
    webhook_secret = (
        settings.razorpay_webhook_secret.get_secret_value()
        if settings.razorpay_webhook_secret
        else ""
    )
    return RazorpayTestAdapter(
        key_id=settings.razorpay_key_id,
        key_secret=key_secret,
        webhook_secret=webhook_secret,
    )


def create_mcp_server(
    settings: Settings | None = None,
    *,
    auth_header_provider: Callable[[], dict[str, str]] | None = None,
    payment_adapter: PaymentProviderAdapter | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
    redis_client: Redis | None = None,
) -> FastMCP:
    """Create and configure the RefundOS FastMCP server."""
    resolved_settings = settings or get_settings()
    resolved_adapter = payment_adapter or _default_payment_adapter(resolved_settings)

    if session_factory is None:
        engine = create_async_engine_from_url(
            resolved_settings.database_url,
            echo=resolved_settings.db_echo,
            pool_size=resolved_settings.db_pool_size,
            max_overflow=resolved_settings.db_max_overflow,
        )
        resolved_session_factory = create_session_factory(engine)
    else:
        resolved_session_factory = session_factory

    resolved_redis = redis_client or create_redis_client(resolved_settings.redis_url)

    mcp = FastMCP("RefundOS MCP Server")

    def _get_headers() -> dict[str, str]:
        if auth_header_provider is not None:
            return auth_header_provider()
        try:
            return dict(get_http_headers(include_all=True))
        except Exception:
            return {}

    async def _run_authenticated(
        fn: Callable[[AsyncSession, MCPCallerContext], Awaitable[Any]],
    ) -> Any:
        headers = _get_headers()
        try:
            from refundos_api.metrics import metrics_registry

            metrics_registry.inc("mcp_tool_calls_total")
        except Exception:
            pass
        async with resolved_session_factory() as session, session.begin():
            ctx = await authenticate_mcp_request(
                headers=headers,
                settings=resolved_settings,
                session=session,
                redis_client=resolved_redis,
            )
            return await fn(session, ctx)

    @mcp.tool()
    async def list_orders(payload: ListOrdersInput) -> list[dict[str, Any]]:
        """List orders scoped to the authenticated caller's tenant or customer profile."""
        res = await _run_authenticated(
            lambda session, ctx: svc_list_orders(session, ctx, limit=payload.limit)
        )
        return [item.model_dump(mode="json") for item in res]

    @mcp.tool()
    async def get_order_details(payload: OrderIdInput) -> dict[str, Any]:
        """Get order line items and payment status for an order owned by the caller/tenant."""
        res = await _run_authenticated(
            lambda session, ctx: svc_get_order_details(session, ctx, order_id=payload.order_id)
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def check_refund_eligibility(payload: CheckRefundEligibilityInput) -> dict[str, Any]:
        """Read-only deterministic refund eligibility and minor-unit amount calculation."""
        res = await _run_authenticated(
            lambda session, ctx: svc_check_refund_eligibility(session, ctx, payload)
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def create_refund_request(payload: CreateRefundRequestInput) -> dict[str, Any]:
        """Create (or idempotently replay) a refund request and run deterministic routing."""
        res = await _run_authenticated(
            lambda session, ctx: svc_create_refund_request(session, ctx, payload, resolved_adapter)
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def get_refund_request_status(payload: RefundRequestIdInput) -> dict[str, Any]:
        """Get status, policy decision, approval, and execution summary for a refund request."""
        res = await _run_authenticated(
            lambda session, ctx: svc_get_refund_request_status(
                session, ctx, refund_request_id=payload.refund_request_id
            )
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def create_return_request(payload: CreateReturnRequestInput) -> dict[str, Any]:
        """Create a partial or full return request for a customer-owned order."""
        res = await _run_authenticated(
            lambda session, ctx: svc_create_return_request(session, ctx, payload)
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def get_return_request(payload: ReturnRequestIdInput) -> dict[str, Any]:
        """Get a return request and its items."""
        res = await _run_authenticated(
            lambda session, ctx: svc_get_return_request(
                session, ctx, return_request_id=payload.return_request_id
            )
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def submit_refund_information(payload: SubmitRefundInfoInput) -> dict[str, Any]:
        """Submit additional evidence for a needs_information refund request and re-evaluate."""
        res = await _run_authenticated(
            lambda session, ctx: svc_submit_refund_information(
                session, ctx, payload, resolved_adapter
            )
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def list_pending_approvals(payload: EmptyInput) -> list[dict[str, Any]]:
        """Read-only list of refund requests awaiting human approval (staff only)."""
        _ = payload
        res = await _run_authenticated(
            lambda session, ctx: svc_list_pending_approvals(session, ctx)
        )
        return [item.model_dump(mode="json") for item in res]

    @mcp.tool()
    async def get_approval_case_details(payload: RefundRequestIdInput) -> dict[str, Any]:
        """Read-only approval case details for staff reviewers (no approve/reject actions)."""
        res = await _run_authenticated(
            lambda session, ctx: svc_get_approval_case_details(
                session, ctx, refund_request_id=payload.refund_request_id
            )
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def get_reviewer_availability(payload: EmptyInput) -> dict[str, Any]:
        """Get active staff reviewers and pending approval queue count (staff only)."""
        _ = payload
        res = await _run_authenticated(
            lambda session, ctx: svc_get_reviewer_availability(session, ctx)
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    @mcp.tool()
    async def get_refund_timeline(payload: RefundRequestIdInput) -> dict[str, Any]:
        """Get chronological lifecycle timeline for a refund request."""
        res = await _run_authenticated(
            lambda session, ctx: svc_get_refund_timeline(
                session, ctx, refund_request_id=payload.refund_request_id
            )
        )
        return res.model_dump(mode="json")  # type: ignore[no-any-return]

    return mcp


def main() -> None:
    """Run the RefundOS FastMCP server over stdio."""
    server = create_mcp_server()
    server.run()


if __name__ == "__main__":
    main()
