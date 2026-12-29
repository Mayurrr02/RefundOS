"""Security tests for tenant context isolation across concurrent async tasks."""

import asyncio
from uuid import uuid4

import pytest
from refundos_tenant_context import TenantContext, get_current_tenant, tenant_context_scope

pytestmark = pytest.mark.security


async def test_tenant_context_does_not_leak_across_async_tasks() -> None:
    tenant_a = uuid4()
    tenant_b = uuid4()

    async def worker(tenant_id_val: object, delay: float) -> object:
        ctx = TenantContext(tenant_id=tenant_id_val)  # type: ignore[arg-type]
        with tenant_context_scope(ctx):
            await asyncio.sleep(delay)
            active = get_current_tenant()
            return active.tenant_id if active else None

    result_a, result_b = await asyncio.gather(
        worker(tenant_a, 0.02),
        worker(tenant_b, 0.01),
    )
    assert result_a == tenant_a
    assert result_b == tenant_b
    assert get_current_tenant() is None
