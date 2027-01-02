"""Customer, tenant admin, and reviewer refund domain endpoints (Phase 3)."""

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import PurePath
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile, status
from redis.asyncio import Redis
from refundos_database import (
    AuditLog,
    Customer,
    MembershipRole,
    NotificationEventType,
    Order,
    OrderItem,
    PaymentAttempt,
    PaymentAttemptStatus,
    RefundApproval,
    RefundApprovalDecision,
    RefundAuthorization,
    RefundAuthorizationStatus,
    RefundDecisionRecord,
    RefundExecution,
    RefundExecutionStatus,
    RefundPolicy,
    RefundRequest,
    RefundRequestStatus,
    ReturnRequest,
    ReturnRequestItem,
    ReturnRequestStatus,
    User,
    can_transition_refund_request,
    set_tenant_rls_context,
)
from refundos_database.models.refund import EvidenceFile
from refundos_shared_schemas import (
    ApprovalCaseDetailResponse,
    ApprovalCustomerSummary,
    ApprovalDecisionRequest,
    ApprovalOrderItemSummary,
    ApprovalOrderSummary,
    ApprovalPaymentSummary,
    ApprovalRejectionRequest,
    RefundEligibilityResponse,
    RefundInformationSubmitRequest,
    RefundPolicyResponse,
    RefundPolicyUpdateRequest,
    RefundRequestCreateRequest,
    RefundRequestResponse,
    RefundTimelineResponse,
    ReturnCreateRequest,
    ReturnResponse,
)
from refundos_tenant_context import TenantContext
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from refundos_api.auth import get_current_user, require_tenant_roles
from refundos_api.dependencies import get_db_session, get_payment_adapter, get_redis_client
from refundos_api.errors import AppError
from refundos_api.payments import PaymentProviderAdapter, PaymentProviderError
from refundos_api.routers.storefront import (
    _get_or_provision_customer,
    _resolve_active_tenant_id,
)
from refundos_api.services import (
    AUTHORIZATION_TTL_MINUTES,
    build_refund_timeline,
    enqueue_notification,
    evaluate_and_route_refund_request,
    execute_authorized_refund,
    get_active_refund_policy,
    load_refund_request_response,
    load_refund_request_responses,
    preview_refund_eligibility,
    returned_quantities,
    serialize_refund_policy,
    serialize_return_request,
    serialize_return_requests,
)
from refundos_api.services.refund_sync import settle_refund

storefront_refund_router = APIRouter(
    prefix="/storefront/{tenant_slug}",
    tags=["storefront-refunds"],
)
admin_refund_router = APIRouter(tags=["refund-policies-and-requests"])
reviewer_ticket_router = APIRouter(prefix="/approval-tickets", tags=["approval-tickets"])

_ADMIN_ROLES = (MembershipRole.OWNER.value, MembershipRole.ADMIN.value)
_STAFF_READ_ROLES = (
    MembershipRole.OWNER.value,
    MembershipRole.ADMIN.value,
    MembershipRole.REFUND_REVIEWER.value,
)
_ALLOWED_EVIDENCE_MIME_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/webp", "application/pdf", "video/mp4"}
)


def matches_header(data: bytes, mime: str) -> bool:
    if mime == "image/webp":
        return data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    if mime == "video/mp4":
        return (
            len(data) >= 16
            and data[4:8] == b"ftyp"
            and data[8:12] in {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V "}
        )
    signatures = {
        "image/png": b"\x89PNG\r\n\x1a\n",
        "image/jpeg": b"\xff\xd8\xff",
        "application/pdf": b"%PDF-",
    }
    return mime in signatures and data.startswith(signatures[mime])


# ---------------------------------------------------------------------------
# Customer Storefront Return & Refund Endpoints
# ---------------------------------------------------------------------------


async def _validate_refund_return(
    session: AsyncSession, order: Order, return_request_id: UUID
) -> None:
    ret = (
        await session.execute(
            select(ReturnRequest).where(
                ReturnRequest.id == return_request_id,
                ReturnRequest.order_id == order.id,
                ReturnRequest.customer_id == order.customer_id,
            )
        )
    ).scalar_one_or_none()
    if ret is None:
        raise AppError(
            code="return_request_not_found",
            message="Return request not found for this order",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    if ret.status not in (ReturnRequestStatus.REQUESTED.value, ReturnRequestStatus.APPROVED.value):
        raise AppError(
            code="invalid_return_state",
            message="This return is no longer eligible for a refund",
            status_code=status.HTTP_409_CONFLICT,
        )
    refunded = await session.scalar(
        select(RefundRequest.id)
        .where(
            RefundRequest.return_request_id == ret.id,
            RefundRequest.status == RefundRequestStatus.SUCCEEDED.value,
        )
        .limit(1)
    )
    if refunded is not None:
        raise AppError(
            code="return_already_refunded",
            message="This return has already been refunded",
            status_code=status.HTTP_409_CONFLICT,
        )


@storefront_refund_router.get(
    "/orders/{order_id}/refund-eligibility",
    response_model=RefundEligibilityResponse,
    summary="Read-only deterministic refund eligibility preview for a customer order",
)
async def get_order_refund_eligibility(
    tenant_slug: str,
    order_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    return_request_id: UUID | None = None,
    requested_amount_minor: Annotated[int | None, Query(gt=0, le=2_147_483_647)] = None,
) -> RefundEligibilityResponse:
    """Preview deterministic refund eligibility without mutating state."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        order = (
            await session.execute(
                select(Order).where(Order.id == order_id, Order.customer_id == customer.id)
            )
        ).scalar_one_or_none()
        if order is None:
            raise AppError(
                code="order_not_found",
                message="Order not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if return_request_id is not None:
            await _validate_refund_return(session, order, return_request_id)
        policy = await get_active_refund_policy(session, tenant_id)
        return await preview_refund_eligibility(
            session,
            tenant_id=tenant_id,
            order=order,
            policy=policy,
            return_request_id=return_request_id,
            requested_amount_minor=requested_amount_minor,
        )


@storefront_refund_router.get(
    "/returns",
    response_model=list[ReturnResponse],
    summary="List the customer's return requests",
)
async def list_customer_return_requests(
    tenant_slug: str,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[ReturnResponse]:
    """List return requests belonging to the authenticated customer in this storefront."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        rets = (
            (
                await session.execute(
                    select(ReturnRequest)
                    .where(ReturnRequest.customer_id == customer.id)
                    .order_by(ReturnRequest.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        return await serialize_return_requests(session, rets)


@storefront_refund_router.post(
    "/returns",
    response_model=ReturnResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a return request for an order",
)
async def create_return_request(
    tenant_slug: str,
    payload: ReturnCreateRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ReturnResponse:
    """Create a partial or full return request for a customer-owned order."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)

        order = (
            await session.execute(
                select(Order)
                .where(
                    Order.id == payload.order_id,
                    Order.customer_id == customer.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise AppError(
                code="order_not_found",
                message="Order not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if order.status not in ("paid", "fulfilled"):
            raise AppError(
                code="order_not_returnable",
                message="Only paid or fulfilled orders can be returned.",
                status_code=400,
            )

        order_items = (
            (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id)))
            .scalars()
            .all()
        )
        items_by_id = {oi.id: oi for oi in order_items}

        reserved = await returned_quantities(session, order.id)
        ret_id = uuid4()
        ret = ReturnRequest(
            id=ret_id,
            tenant_id=tenant_id,
            order_id=order.id,
            customer_id=customer.id,
            reason=payload.reason.strip(),
            status=ReturnRequestStatus.REQUESTED.value,
            evidence_urls=list(payload.evidence_urls),
        )
        session.add(ret)

        seen_oi: set[UUID] = set()
        for item in payload.items:
            if item.order_item_id in seen_oi:
                raise AppError(
                    code="duplicate_return_item",
                    message="Duplicate order_item_id in return request",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            seen_oi.add(item.order_item_id)
            oi = items_by_id.get(item.order_item_id)
            if oi is None:
                raise AppError(
                    code="order_item_not_found",
                    message="Order item does not belong to this order",
                    status_code=status.HTTP_404_NOT_FOUND,
                )
            if item.quantity > oi.quantity - reserved.get(oi.id, 0):
                raise AppError(
                    code="invalid_return_quantity",
                    message="Return quantity exceeds remaining returnable quantity",
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            session.add(
                ReturnRequestItem(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    return_request_id=ret_id,
                    order_item_id=item.order_item_id,
                    quantity=item.quantity,
                )
            )

        await session.flush()
        await session.refresh(ret)
        return await serialize_return_request(session, ret)


@storefront_refund_router.post(
    "/refund-requests",
    response_model=RefundRequestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a refund request for deterministic evaluation",
)
async def create_refund_request(
    tenant_slug: str,
    payload: RefundRequestCreateRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
) -> RefundRequestResponse:
    """Submit a refund request, evaluate deterministic policy, and route or auto-execute."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)

        # Serialize retries even when the key is reused across different orders.
        await session.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(f"refund:{tenant_id}:{payload.idempotency_key}", 0)
                )
            )
        )
        existing = (
            await session.execute(
                select(RefundRequest).where(
                    RefundRequest.idempotency_key == payload.idempotency_key
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            if (
                existing.customer_id != customer.id
                or existing.order_id != payload.order_id
                or existing.return_request_id != payload.return_request_id
                or existing.requested_amount_minor != payload.requested_amount_minor
                or existing.currency != payload.currency
                or existing.reason != payload.reason.strip()
            ):
                raise AppError(
                    code="idempotency_conflict",
                    message="Idempotency key already used for a different refund",
                    status_code=status.HTTP_409_CONFLICT,
                )
            return await load_refund_request_response(session, existing)

        order = (
            await session.execute(
                select(Order)
                .where(Order.id == payload.order_id, Order.customer_id == customer.id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if order is None:
            raise AppError(
                code="order_not_found",
                message="Order not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        if payload.return_request_id is not None:
            await _validate_refund_return(session, order, payload.return_request_id)

        policy = await get_active_refund_policy(session, tenant_id)
        req = RefundRequest(
            id=uuid4(),
            tenant_id=tenant_id,
            order_id=order.id,
            customer_id=customer.id,
            return_request_id=payload.return_request_id,
            policy_id=policy.id,
            policy_version=policy.version,
            requested_amount_minor=payload.requested_amount_minor,
            currency=payload.currency,
            reason=payload.reason.strip(),
            evidence={k: v for k, v in payload.evidence.items() if k != "files"},
            status=RefundRequestStatus.SUBMITTED.value,
            idempotency_key=payload.idempotency_key,
        )
        session.add(req)
        await session.flush()

        await evaluate_and_route_refund_request(
            session,
            tenant_id=tenant_id,
            refund_request=req,
            order=order,
            policy=policy,
            payment_adapter=payment_adapter,
        )
        return await load_refund_request_response(session, req)


@storefront_refund_router.get(
    "/refund-requests",
    response_model=list[RefundRequestResponse],
    summary="List the customer's refund requests",
)
async def list_customer_refund_requests(
    tenant_slug: str,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> list[RefundRequestResponse]:
    """List the signed-in customer's history without provisioning a new customer."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        reqs = (
            await session.scalars(
                select(RefundRequest)
                .join(Customer, Customer.id == RefundRequest.customer_id)
                .where(
                    RefundRequest.tenant_id == tenant_id,
                    Customer.tenant_id == tenant_id,
                    Customer.user_id == user.id,
                )
                .order_by(RefundRequest.created_at.desc(), RefundRequest.id.desc())
            )
        ).all()
        return await load_refund_request_responses(session, reqs)


@storefront_refund_router.get(
    "/refund-requests/{request_id}",
    response_model=RefundRequestResponse,
    summary="Get a customer refund request detail",
)
async def get_customer_refund_request(
    tenant_slug: str,
    request_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> RefundRequestResponse:
    """Fetch a single refund request owned by the authenticated customer."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        req = (
            await session.execute(
                select(RefundRequest).where(
                    RefundRequest.id == request_id,
                    RefundRequest.customer_id == customer.id,
                )
            )
        ).scalar_one_or_none()
        if req is None:
            raise AppError(
                code="refund_request_not_found",
                message="Refund request not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return await load_refund_request_response(session, req)


@storefront_refund_router.post(
    "/refund-requests/{request_id}/information",
    response_model=RefundRequestResponse,
    summary="Submit additional evidence/information and re-evaluate",
)
async def submit_refund_information(
    tenant_slug: str,
    request_id: UUID,
    payload: RefundInformationSubmitRequest,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
) -> RefundRequestResponse:
    """Attach requested evidence to a needs_information refund request and re-evaluate."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        req = (
            await session.execute(
                select(RefundRequest)
                .where(
                    RefundRequest.id == request_id,
                    RefundRequest.customer_id == customer.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if req is None:
            raise AppError(
                code="refund_request_not_found",
                message="Refund request not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if req.status != RefundRequestStatus.NEEDS_INFORMATION.value:
            raise AppError(
                code="invalid_refund_state",
                message=(
                    "Additional information can only be submitted for needs_information requests"
                ),
                status_code=status.HTTP_409_CONFLICT,
            )

        merged_evidence = dict(req.evidence or {})
        merged_evidence.update({k: v for k, v in payload.evidence.items() if k != "files"})
        if payload.note:
            merged_evidence["note"] = payload.note
        req.evidence = merged_evidence

        order = (await session.execute(select(Order).where(Order.id == req.order_id))).scalar_one()
        policy = (
            await session.execute(select(RefundPolicy).where(RefundPolicy.id == req.policy_id))
        ).scalar_one()

        await evaluate_and_route_refund_request(
            session,
            tenant_id=tenant_id,
            refund_request=req,
            order=order,
            policy=policy,
            payment_adapter=payment_adapter,
        )
        return await load_refund_request_response(session, req)


@storefront_refund_router.post(
    "/refund-requests/{request_id}/evidence",
    response_model=RefundRequestResponse,
    summary="Upload validated evidence file for a refund request",
)
async def upload_refund_evidence(
    tenant_slug: str,
    request_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
    file: Annotated[UploadFile, File()],
    note: Annotated[str | None, Form()] = None,
) -> RefundRequestResponse:
    """Validate header and size, store private evidence, and re-evaluate if needed."""
    content_type = (file.content_type or "").strip().lower()
    if content_type not in _ALLOWED_EVIDENCE_MIME_TYPES:
        raise AppError(
            code="invalid_evidence_type",
            message=(
                "Unsupported file type. Allowed types: image/jpeg, image/png, "
                "image/webp, application/pdf, video/mp4"
            ),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    limit_mb = 25 if content_type == "video/mp4" else 5
    limit = limit_mb * 1024 * 1024
    raw_bytes = await file.read(limit + 1)
    if len(raw_bytes) == 0:
        raise AppError(
            code="empty_evidence_file",
            message="Evidence file must not be empty",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    if len(raw_bytes) > limit:
        raise AppError(
            code="evidence_file_too_large",
            message=f"Evidence file exceeds maximum allowed size of {limit_mb} MB",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    if not matches_header(raw_bytes, content_type):
        raise AppError(
            code="invalid_evidence_header",
            message="The file header does not match its type.",
            status_code=422,
        )
    safe_filename = PurePath(file.filename or "evidence").name[:120]
    digest = hashlib.sha256(raw_bytes).hexdigest()

    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        req = (
            await session.execute(
                select(RefundRequest)
                .where(
                    RefundRequest.id == request_id,
                    RefundRequest.customer_id == customer.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if req is None:
            raise AppError(
                code="refund_request_not_found",
                message="Refund request not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if req.status not in (
            RefundRequestStatus.SUBMITTED.value,
            RefundRequestStatus.NEEDS_INFORMATION.value,
            RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
            RefundRequestStatus.RISK_REVIEW.value,
        ):
            raise AppError(
                code="invalid_refund_state",
                message=f"Evidence cannot be uploaded when status is '{req.status}'",
                status_code=status.HTTP_409_CONFLICT,
            )

        evidence_dict = dict(req.evidence or {})
        files = list(evidence_dict.get("files") or [])
        digests = set(
            await session.scalars(
                select(EvidenceFile.digest).where(EvidenceFile.request_id == req.id)
            )
        )
        if digest in digests:
            raise AppError(
                code="duplicate_evidence", message="This file is already attached.", status_code=409
            )
        if len(digests) >= 8:
            raise AppError(
                code="evidence_limit",
                message="A request can contain up to eight files.",
                status_code=422,
            )
        file_id = uuid4()
        session.add(
            EvidenceFile(
                id=file_id,
                tenant_id=tenant_id,
                request_id=req.id,
                digest=digest,
                content_type=content_type,
                data=raw_bytes,
            )
        )
        await session.flush()
        files.append(
            {
                "file_id": str(file_id),
                "filename": safe_filename,
                "content_type": content_type,
                "size_bytes": len(raw_bytes),
                "sha256": digest,
                "uploaded_at": datetime.now(UTC).isoformat(),
            }
        )
        evidence_dict["files"] = files
        if note and note.strip():
            evidence_dict["note"] = note.strip()
        req.evidence = evidence_dict

        if req.status == RefundRequestStatus.NEEDS_INFORMATION.value:
            order = (
                await session.execute(select(Order).where(Order.id == req.order_id))
            ).scalar_one()
            policy = (
                await session.execute(select(RefundPolicy).where(RefundPolicy.id == req.policy_id))
            ).scalar_one()
            await evaluate_and_route_refund_request(
                session,
                tenant_id=tenant_id,
                refund_request=req,
                order=order,
                policy=policy,
                payment_adapter=payment_adapter,
            )
        else:
            await session.flush()
            await session.refresh(req)

        return await load_refund_request_response(session, req)


@storefront_refund_router.get(
    "/refund-requests/{request_id}/timeline",
    response_model=RefundTimelineResponse,
    summary="Get sanitized chronological timeline for a customer refund request",
)
async def get_customer_refund_timeline(
    tenant_slug: str,
    request_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> RefundTimelineResponse:
    """Return chronological refund lifecycle events without exposing authorization IDs."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        req = (
            await session.execute(
                select(RefundRequest).where(
                    RefundRequest.id == request_id,
                    RefundRequest.customer_id == customer.id,
                )
            )
        ).scalar_one_or_none()
        if req is None:
            raise AppError(
                code="refund_request_not_found",
                message="Refund request not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        return await build_refund_timeline(session, req)


@storefront_refund_router.post(
    "/refund-requests/{request_id}/cancel",
    response_model=RefundRequestResponse,
    summary="Cancel a pending customer refund request",
)
async def cancel_customer_refund_request(
    tenant_slug: str,
    request_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> RefundRequestResponse:
    """Cancel a refund request if it has not yet been approved or executed."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        customer = await _get_or_provision_customer(session, tenant_id=tenant_id, user=user)
        req = (
            await session.execute(
                select(RefundRequest)
                .where(
                    RefundRequest.id == request_id,
                    RefundRequest.customer_id == customer.id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if req is None:
            raise AppError(
                code="refund_request_not_found",
                message="Refund request not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        if not can_transition_refund_request(req.status, RefundRequestStatus.CANCELLED.value):
            raise AppError(
                code="invalid_refund_state",
                message=f"Refund request in status '{req.status}' cannot be cancelled",
                status_code=status.HTTP_409_CONFLICT,
            )
        req.status = RefundRequestStatus.CANCELLED.value
        await session.flush()
        await session.refresh(req)
        return await load_refund_request_response(session, req)


# ---------------------------------------------------------------------------
# Tenant Admin Refund Policy & Request Endpoints
# ---------------------------------------------------------------------------


@admin_refund_router.get(
    "/refund-policies",
    response_model=list[RefundPolicyResponse],
    summary="List versioned refund policies for the active tenant",
)
async def list_refund_policies(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_ADMIN_ROLES)),
    ],
) -> list[RefundPolicyResponse]:
    """List all refund policy versions (newest first) for the active tenant."""
    _tenant_ctx, session = ctx_and_session
    policies = (
        (await session.execute(select(RefundPolicy).order_by(RefundPolicy.version.desc())))
        .scalars()
        .all()
    )
    return [serialize_refund_policy(p) for p in policies]


@admin_refund_router.put(
    "/refund-policies",
    response_model=RefundPolicyResponse,
    summary="Publish a new active version of the tenant refund policy",
)
async def update_refund_policy(
    payload: RefundPolicyUpdateRequest,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_ADMIN_ROLES)),
    ],
) -> RefundPolicyResponse:
    """Create a new active RefundPolicy version while preserving historical versions."""
    tenant_ctx, session = ctx_and_session
    current = (
        await session.execute(
            select(RefundPolicy).where(RefundPolicy.is_active.is_(True)).with_for_update()
        )
    ).scalar_one_or_none()

    next_version = 1
    if current is not None:
        current.is_active = False
        next_version = current.version + 1
        await session.flush()

    if current:
        # Older clients omit media flags and currency-specific thresholds.
        retained = {
            key: getattr(current, key)
            for key in ("require_photo", "require_video", "auto_refund_threshold_minor")
            if key not in payload.model_fields_set
        }
        payload = payload.model_copy(update=retained)
    new_policy = RefundPolicy(
        id=uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        version=next_version,
        is_active=True,
        auto_refund_threshold_minor=payload.auto_refund_threshold_minor,
        return_window_days=payload.return_window_days,
        require_photo=payload.require_photo,
        require_video=payload.require_video,
        require_evidence_above_minor=payload.require_evidence_above_minor,
        refund_tax_proportionally=payload.refund_tax_proportionally,
        refund_shipping=payload.refund_shipping,
        allow_partial_refunds=payload.allow_partial_refunds,
        max_prior_refund_ratio_pct=payload.max_prior_refund_ratio_pct,
        restricted_product_ids=[str(pid) for pid in payload.restricted_product_ids],
        created_by_user_id=tenant_ctx.actor_id,
    )
    session.add(new_policy)
    session.add(
        AuditLog(
            id=uuid4(),
            tenant_id=tenant_ctx.tenant_id,
            actor_user_id=tenant_ctx.actor_id,
            action="refund_policy.updated",
            resource_type="refund_policy",
            resource_id=str(new_policy.id),
            details={
                "version": next_version,
                "auto_refund_threshold_minor": payload.auto_refund_threshold_minor,
            },
        )
    )
    await session.flush()
    await session.refresh(new_policy)
    return serialize_refund_policy(new_policy)


@admin_refund_router.get(
    "/refund-requests",
    response_model=list[RefundRequestResponse],
    summary="List all refund requests in the active tenant",
)
async def list_tenant_refund_requests(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_STAFF_READ_ROLES)),
    ],
) -> list[RefundRequestResponse]:
    """List all refund requests for the active tenant."""
    _tenant_ctx, session = ctx_and_session
    reqs = (
        (await session.execute(select(RefundRequest).order_by(RefundRequest.created_at.desc())))
        .scalars()
        .all()
    )
    return await load_refund_request_responses(session, reqs)


@admin_refund_router.get(
    "/refund-requests/{request_id}",
    response_model=RefundRequestResponse,
    summary="Get refund request details in the active tenant",
)
async def get_tenant_refund_request(
    request_id: UUID,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_STAFF_READ_ROLES)),
    ],
) -> RefundRequestResponse:
    """Fetch a refund request with decision, approval, and execution details."""
    _tenant_ctx, session = ctx_and_session
    req = (
        await session.execute(select(RefundRequest).where(RefundRequest.id == request_id))
    ).scalar_one_or_none()
    if req is None:
        raise AppError(
            code="refund_request_not_found",
            message="Refund request not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await load_refund_request_response(session, req)


@admin_refund_router.post(
    "/refund-requests/{request_id}/execute",
    response_model=RefundRequestResponse,
    summary="Execute an approved refund via the one-time authorization boundary",
)
async def execute_approved_refund(
    request_id: UUID,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_STAFF_READ_ROLES)),
    ],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
) -> RefundRequestResponse:
    """Execute an approved refund request by consuming its durable one-time authorization."""
    tenant_ctx, session = ctx_and_session
    await execute_authorized_refund(
        session,
        tenant_id=tenant_ctx.tenant_id,
        refund_request_id=request_id,
        payment_adapter=payment_adapter,
    )
    req = (
        await session.execute(select(RefundRequest).where(RefundRequest.id == request_id))
    ).scalar_one()
    return await load_refund_request_response(session, req)


# ---------------------------------------------------------------------------
# Reviewer Approval Ticket Endpoints
# ---------------------------------------------------------------------------

_REVIEWER_ROLES = (
    MembershipRole.REFUND_REVIEWER.value,
    MembershipRole.ADMIN.value,
    MembershipRole.OWNER.value,
)


@reviewer_ticket_router.get(
    "",
    response_model=list[RefundRequestResponse],
    summary="List pending approval tickets for the active tenant",
)
async def list_pending_approval_tickets(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_REVIEWER_ROLES)),
    ],
) -> list[RefundRequestResponse]:
    """List refund requests awaiting human approval or risk review."""
    _tenant_ctx, session = ctx_and_session
    reqs = (
        (
            await session.execute(
                select(RefundRequest)
                .where(
                    RefundRequest.status.in_(
                        (
                            RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
                            RefundRequestStatus.RISK_REVIEW.value,
                        )
                    )
                )
                .order_by(RefundRequest.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    return await load_refund_request_responses(session, reqs)


@reviewer_ticket_router.get(
    "/history",
    response_model=list[RefundRequestResponse],
    summary="List decided approval tickets for the active tenant",
)
async def list_approval_ticket_history(
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_REVIEWER_ROLES)),
    ],
) -> list[RefundRequestResponse]:
    """List refund requests that have a human reviewer approval/rejection record."""
    _tenant_ctx, session = ctx_and_session
    reqs = (
        (
            await session.execute(
                select(RefundRequest)
                .join(RefundApproval, RefundApproval.refund_request_id == RefundRequest.id)
                .order_by(RefundApproval.decided_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return await load_refund_request_responses(session, reqs)


@reviewer_ticket_router.get(
    "/{request_id}",
    response_model=ApprovalCaseDetailResponse,
    summary="Get full reviewer case detail for an approval ticket",
)
async def get_approval_ticket(
    request_id: UUID,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_REVIEWER_ROLES)),
    ],
) -> ApprovalCaseDetailResponse:
    """Fetch complete sanitized reviewer context for an approval ticket."""
    _tenant_ctx, session = ctx_and_session
    req = (
        await session.execute(select(RefundRequest).where(RefundRequest.id == request_id))
    ).scalar_one_or_none()
    if req is None:
        raise AppError(
            code="refund_request_not_found",
            message="Approval ticket not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    refund_resp = await load_refund_request_response(session, req)
    customer = (
        await session.execute(select(Customer).where(Customer.id == req.customer_id))
    ).scalar_one()
    order = (await session.execute(select(Order).where(Order.id == req.order_id))).scalar_one()
    order_items = (
        (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id)))
        .scalars()
        .all()
    )
    payment = (
        await session.execute(
            select(PaymentAttempt)
            .where(PaymentAttempt.order_id == order.id)
            .order_by(PaymentAttempt.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    # Match the reviewer's order-level history and never combine customers or currencies.
    history = (
        await session.execute(
            select(
                func.count(RefundRequest.id.distinct()).label("request_count"),
                func.coalesce(func.sum(RefundExecution.amount_minor), 0).label("amount"),
            )
            .select_from(RefundRequest)
            .join(RefundExecution, RefundExecution.refund_request_id == RefundRequest.id)
            .where(
                RefundRequest.order_id == req.order_id,
                RefundRequest.customer_id == req.customer_id,
                RefundRequest.id != req.id,
                RefundRequest.status == RefundRequestStatus.SUCCEEDED.value,
                RefundExecution.status == RefundExecutionStatus.SUCCEEDED.value,
                RefundExecution.currency == order.currency,
            )
        )
    ).one()

    return ApprovalCaseDetailResponse(
        refund_request=refund_resp,
        customer=ApprovalCustomerSummary(
            id=customer.id,
            name=customer.name,
            email=customer.email,
        ),
        order=ApprovalOrderSummary(
            id=order.id,
            order_number=order.order_number,
            status=order.status,
            subtotal_minor=order.subtotal_minor,
            tax_minor=order.tax_minor,
            shipping_minor=order.shipping_minor,
            total_minor=order.total_minor,
            currency=order.currency,
            created_at=order.created_at,
            items=[
                ApprovalOrderItemSummary(
                    id=oi.id,
                    product_id=oi.product_id,
                    product_name=oi.product_name,
                    sku=oi.sku,
                    unit_price_minor=oi.unit_price_minor,
                    quantity=oi.quantity,
                    line_total_minor=oi.line_total_minor,
                )
                for oi in order_items
            ],
        ),
        payment=(
            ApprovalPaymentSummary(
                provider=payment.provider,
                provider_payment_id=payment.provider_payment_id,
                amount_minor=payment.amount_minor,
                currency=payment.currency,
                status=payment.status,
            )
            if payment
            else None
        ),
        prior_refund_count=int(history.request_count),
        prior_refunded_amount_minor=int(history.amount),
    )


@reviewer_ticket_router.post(
    "/{request_id}/approve",
    response_model=RefundRequestResponse,
    summary="Approve a pending refund ticket (issues durable authorization)",
)
async def approve_ticket(
    request_id: UUID,
    payload: ApprovalDecisionRequest,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_REVIEWER_ROLES)),
    ],
) -> RefundRequestResponse:
    """Record durable human approval and issue one-time authorization without executing payment."""
    tenant_ctx, session = ctx_and_session
    assert tenant_ctx.membership_id is not None
    assert tenant_ctx.actor_id is not None

    req = (
        await session.execute(
            select(RefundRequest).where(RefundRequest.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if req is None:
        raise AppError(
            code="refund_request_not_found",
            message="Approval ticket not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    # Separation of duties: the user who submitted the refund request cannot approve it
    customer = (
        await session.execute(select(Customer).where(Customer.id == req.customer_id))
    ).scalar_one()
    if customer.user_id is not None and customer.user_id == tenant_ctx.actor_id:
        raise AppError(
            code="separation_of_duties_violation",
            message="Separation of duties: you cannot approve your own refund request",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if req.status not in (
        RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
        RefundRequestStatus.RISK_REVIEW.value,
    ):
        raise AppError(
            code="invalid_ticket_state",
            message=f"Ticket in status '{req.status}' cannot be approved",
            status_code=status.HTTP_409_CONFLICT,
        )

    existing_approval = (
        await session.execute(
            select(RefundApproval).where(RefundApproval.refund_request_id == req.id)
        )
    ).scalar_one_or_none()
    if existing_approval is not None:
        raise AppError(
            code="ticket_already_decided",
            message="A reviewer decision already exists for this ticket",
            status_code=status.HTTP_409_CONFLICT,
        )

    decision_rec = (
        await session.execute(
            select(RefundDecisionRecord)
            .where(RefundDecisionRecord.refund_request_id == req.id)
            .order_by(RefundDecisionRecord.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if decision_rec is None or not decision_rec.eligible:
        raise AppError(
            code="decision_invalid",
            message="Ticket lacks an eligible deterministic decision record",
            status_code=status.HTTP_409_CONFLICT,
        )

    payment = (
        await session.execute(
            select(PaymentAttempt)
            .where(
                PaymentAttempt.order_id == req.order_id,
                PaymentAttempt.status == PaymentAttemptStatus.CAPTURED.value,
            )
            .order_by(PaymentAttempt.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if payment is None:
        raise AppError(
            code="payment_not_captured",
            message="No captured payment found for this order",
            status_code=status.HTTP_409_CONFLICT,
        )

    now = datetime.now(UTC)
    approval = RefundApproval(
        id=uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        refund_request_id=req.id,
        reviewer_membership_id=tenant_ctx.membership_id,
        reviewer_user_id=tenant_ctx.actor_id,
        decision=RefundApprovalDecision.APPROVED.value,
        note=payload.note,
        decided_at=now,
    )
    session.add(approval)

    req.status = RefundRequestStatus.APPROVED.value
    req.approved_amount_minor = decision_rec.calculated_amount_minor

    auth = RefundAuthorization(
        id=uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        refund_request_id=req.id,
        payment_attempt_id=payment.id,
        authorized_amount_minor=decision_rec.calculated_amount_minor,
        currency=req.currency,
        decision=decision_rec.outcome,
        policy_version=decision_rec.policy_version,
        approval_id=approval.id,
        status=RefundAuthorizationStatus.ACTIVE.value,
        expires_at=now + timedelta(minutes=AUTHORIZATION_TTL_MINUTES),
    )
    session.add(auth)
    session.add(
        AuditLog(
            id=uuid4(),
            tenant_id=tenant_ctx.tenant_id,
            actor_user_id=tenant_ctx.actor_id,
            action="approval_ticket.approved",
            resource_type="refund_request",
            resource_id=str(req.id),
            details={"approval_id": str(approval.id), "amount_minor": auth.authorized_amount_minor},
        )
    )
    await session.flush()
    if customer.user_id is not None:
        await enqueue_notification(
            session,
            tenant_id=tenant_ctx.tenant_id,
            recipient_user_id=customer.user_id,
            event_type=NotificationEventType.REFUND_APPROVED,
            idempotency_key=f"notif:{req.id}:approved",
            payload={"refund_request_id": str(req.id), "status": req.status},
        )
    await session.refresh(req)
    return await load_refund_request_response(session, req)


@reviewer_ticket_router.post(
    "/{request_id}/reject",
    response_model=RefundRequestResponse,
    summary="Reject a pending refund ticket with mandatory reason (never executes payment)",
)
async def reject_ticket(
    request_id: UUID,
    payload: ApprovalRejectionRequest,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession],
        Depends(require_tenant_roles(*_REVIEWER_ROLES)),
    ],
) -> RefundRequestResponse:
    """Record durable human rejection; never creates authorization or executes payment."""
    tenant_ctx, session = ctx_and_session
    assert tenant_ctx.membership_id is not None
    assert tenant_ctx.actor_id is not None

    req = (
        await session.execute(
            select(RefundRequest).where(RefundRequest.id == request_id).with_for_update()
        )
    ).scalar_one_or_none()
    if req is None:
        raise AppError(
            code="refund_request_not_found",
            message="Approval ticket not found",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if req.status not in (
        RefundRequestStatus.AWAITING_HUMAN_APPROVAL.value,
        RefundRequestStatus.RISK_REVIEW.value,
    ):
        raise AppError(
            code="invalid_ticket_state",
            message=f"Ticket in status '{req.status}' cannot be rejected",
            status_code=status.HTTP_409_CONFLICT,
        )

    existing_approval = (
        await session.execute(
            select(RefundApproval).where(RefundApproval.refund_request_id == req.id)
        )
    ).scalar_one_or_none()
    if existing_approval is not None:
        raise AppError(
            code="ticket_already_decided",
            message="A reviewer decision already exists for this ticket",
            status_code=status.HTTP_409_CONFLICT,
        )

    now = datetime.now(UTC)
    approval = RefundApproval(
        id=uuid4(),
        tenant_id=tenant_ctx.tenant_id,
        refund_request_id=req.id,
        reviewer_membership_id=tenant_ctx.membership_id,
        reviewer_user_id=tenant_ctx.actor_id,
        decision=RefundApprovalDecision.REJECTED.value,
        note=payload.note,
        decided_at=now,
    )
    session.add(approval)
    req.status = RefundRequestStatus.REJECTED.value
    req.approved_amount_minor = 0

    session.add(
        AuditLog(
            id=uuid4(),
            tenant_id=tenant_ctx.tenant_id,
            actor_user_id=tenant_ctx.actor_id,
            action="approval_ticket.rejected",
            resource_type="refund_request",
            resource_id=str(req.id),
            details={"approval_id": str(approval.id)},
        )
    )
    await session.flush()
    customer = (
        await session.execute(select(Customer).where(Customer.id == req.customer_id))
    ).scalar_one_or_none()
    if customer is not None and customer.user_id is not None:
        await enqueue_notification(
            session,
            tenant_id=tenant_ctx.tenant_id,
            recipient_user_id=customer.user_id,
            event_type=NotificationEventType.REFUND_REJECTED,
            idempotency_key=f"notif:{req.id}:rejected",
            payload={"refund_request_id": str(req.id), "status": req.status},
        )
    await session.refresh(req)
    return await load_refund_request_response(session, req)


@reviewer_ticket_router.get("/{request_id}/evidence/{file_id}")
async def download_evidence(
    request_id: UUID,
    file_id: UUID,
    ctx_and_session: Annotated[
        tuple[TenantContext, AsyncSession], Depends(require_tenant_roles(*_REVIEWER_ROLES))
    ],
) -> Response:
    """Download only attachments belonging to this tenant and ticket."""
    ctx, session = ctx_and_session
    attachment = await session.scalar(
        select(EvidenceFile).where(
            EvidenceFile.id == file_id,
            EvidenceFile.request_id == request_id,
            EvidenceFile.tenant_id == ctx.tenant_id,
        )
    )
    if attachment is None:
        raise AppError(code="evidence_not_found", message="Evidence unavailable", status_code=404)
    extension = attachment.content_type.split("/")[-1]
    return Response(
        attachment.data,
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="{file_id}.{extension}"',
        },
    )


@storefront_refund_router.post("/refund-requests/{request_id}/sync")
async def sync_customer_refund(
    tenant_slug: str,
    request_id: UUID,
    user: Annotated[User, Depends(get_current_user)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    payment_adapter: Annotated[PaymentProviderAdapter, Depends(get_payment_adapter)],
    redis: Annotated[Redis, Depends(get_redis_client)],
) -> dict[str, str]:
    """Look up an existing provider refund. Never authorize, create or retry a payment."""
    async with session.begin():
        tenant_id = await _resolve_active_tenant_id(session, tenant_slug)
        await set_tenant_rls_context(session, tenant_id)
        row = (
            await session.execute(
                select(
                    RefundRequest.status,
                    RefundExecution.provider_refund_id,
                    PaymentAttempt.provider_payment_id,
                )
                .join(Customer, Customer.id == RefundRequest.customer_id)
                .outerjoin(
                    RefundExecution,
                    (RefundExecution.refund_request_id == RefundRequest.id)
                    & (RefundExecution.provider == "razorpay")
                    & (RefundExecution.reconciliation_status == "pending"),
                )
                .outerjoin(
                    PaymentAttempt,
                    (PaymentAttempt.id == RefundExecution.payment_attempt_id)
                    & (PaymentAttempt.provider == "razorpay"),
                )
                .where(
                    RefundRequest.id == request_id,
                    RefundRequest.tenant_id == tenant_id,
                    Customer.user_id == user.id,
                )
            )
        ).one_or_none()
        if row is None:
            raise AppError(
                code="refund_request_not_found", message="Refund request not found", status_code=404
            )
        current, refund_id, payment_id = row

    # Release the DB connection before contacting Razorpay. Throttle across tabs and workers.
    if (
        current not in ("processing", "reconciliation_required")
        or not payment_id
        or not refund_id
        or payment_adapter.provider_name != "razorpay"
        or not await redis.set(f"refund-sync:{tenant_id}:{request_id}", "1", nx=True, ex=25)
    ):
        return {"status": current}
    try:
        result = await payment_adapter.fetch_refund_status(
            provider_refund_id=refund_id, provider_payment_id=payment_id
        )
    except PaymentProviderError:
        return {"status": current}
    if (
        result.provider != "razorpay"
        or result.provider_refund_id != refund_id
        or result.amount_minor is None
        or result.currency is None
    ):
        return {"status": current}
    async with session.begin():
        await set_tenant_rls_context(session, tenant_id)
        if await settle_refund(
            session,
            tenant_id=tenant_id,
            payment_id=payment_id,
            refund_id=refund_id,
            amount=result.amount_minor,
            currency=result.currency,
            outcome=result.status,
            source="provider_lookup",
        ):
            return {"status": result.status.value}
        return {"status": current}
