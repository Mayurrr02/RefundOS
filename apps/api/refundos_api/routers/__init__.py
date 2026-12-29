"""API routers."""

from refundos_api.routers.auth import router as auth_router
from refundos_api.routers.health import router as health_router
from refundos_api.routers.orders import router as orders_router
from refundos_api.routers.platform import router as platform_router
from refundos_api.routers.products import router as products_router
from refundos_api.routers.refunds import (
    admin_refund_router,
    reviewer_ticket_router,
    storefront_refund_router,
)
from refundos_api.routers.storefront import router as storefront_router
from refundos_api.routers.tenants import router as tenants_router
from refundos_api.routers.v1 import router as v1_router
from refundos_api.routers.webhooks import router as webhooks_router

__all__ = [
    "admin_refund_router",
    "auth_router",
    "health_router",
    "orders_router",
    "platform_router",
    "products_router",
    "reviewer_ticket_router",
    "storefront_refund_router",
    "storefront_router",
    "tenants_router",
    "v1_router",
    "webhooks_router",
]
