"""Version 1 API router."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from refundos_api.config import Settings
from refundos_api.dependencies import get_app_settings
from refundos_api.routers.auth import router as auth_router
from refundos_api.routers.notifications import admin_dispatch_router
from refundos_api.routers.notifications import router as notifications_router
from refundos_api.routers.operations import router as operations_router
from refundos_api.routers.orders import router as orders_router
from refundos_api.routers.platform import router as platform_router
from refundos_api.routers.products import router as products_router
from refundos_api.routers.refunds import (
    admin_refund_router,
    reviewer_ticket_router,
    storefront_refund_router,
)
from refundos_api.routers.samples import router as samples_router
from refundos_api.routers.storefront import router as storefront_router
from refundos_api.routers.tenants import router as tenants_router
from refundos_api.routers.webhooks import router as webhooks_router

router = APIRouter(tags=["v1"])
router.include_router(auth_router)
router.include_router(tenants_router)
router.include_router(platform_router)
router.include_router(products_router)
router.include_router(orders_router)
router.include_router(storefront_router)
router.include_router(samples_router)
router.include_router(storefront_refund_router)
router.include_router(admin_refund_router)
router.include_router(reviewer_ticket_router)
router.include_router(notifications_router)
router.include_router(admin_dispatch_router)
router.include_router(operations_router)
router.include_router(webhooks_router)


class ApiStatusResponse(BaseModel):
    """Basic API v1 metadata response."""

    model_config = ConfigDict(frozen=True)

    service: str
    version: str
    environment: str
    api_version: str = "v1"
    payment_provider: str
    razorpay_key_id: str | None


@router.get(
    "/status",
    response_model=ApiStatusResponse,
    summary="API v1 status",
)
async def api_status(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ApiStatusResponse:
    """Return API v1 service metadata."""
    return ApiStatusResponse(
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        payment_provider=settings.payment_provider,
        razorpay_key_id=settings.checkout_key_id,
    )
