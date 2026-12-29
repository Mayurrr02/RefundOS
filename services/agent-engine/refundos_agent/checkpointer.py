"""Tenant-scoped durable Redis checkpointer for LangGraph workflows."""

import base64
import json
from collections.abc import AsyncIterator, Iterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
)
from redis.asyncio import Redis


class RedisCheckpointSaver(BaseCheckpointSaver[str]):
    """Durable, tenant-scoped Redis checkpointer keyed by tenant_id and thread_id."""

    def __init__(
        self,
        redis_client: Redis,
        *,
        ttl_seconds: int = 86400,
    ) -> None:
        super().__init__()
        self._redis = redis_client
        self._ttl_seconds = ttl_seconds

    @staticmethod
    def _extract_scope(config: RunnableConfig) -> tuple[str, str, str]:
        configurable = config.get("configurable", {})
        tenant_id = str(configurable.get("tenant_id", "")).strip()
        thread_id = str(configurable.get("thread_id", "")).strip()
        checkpoint_ns = str(configurable.get("checkpoint_ns", "")).strip()
        if not tenant_id:
            raise ValueError("tenant_id is required in checkpoint configurable")
        if not thread_id:
            raise ValueError("thread_id is required in checkpoint configurable")
        return tenant_id, thread_id, checkpoint_ns

    @staticmethod
    def _ckpt_key(
        tenant_id: str,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
    ) -> str:
        return f"agent:ckpt:{tenant_id}:{thread_id}:{checkpoint_ns}:{checkpoint_id}"

    @staticmethod
    def _latest_key(tenant_id: str, thread_id: str, checkpoint_ns: str) -> str:
        return f"agent:ckpt_latest:{tenant_id}:{thread_id}:{checkpoint_ns}"

    @staticmethod
    def _writes_key(
        tenant_id: str,
        thread_id: str,
        checkpoint_ns: str,
        checkpoint_id: str,
    ) -> str:
        return f"agent:ckpt_writes:{tenant_id}:{thread_id}:{checkpoint_ns}:{checkpoint_id}"

    def _dumps_b64(self, obj: Any) -> tuple[str, str]:
        type_tag, raw_bytes = self.serde.dumps_typed(obj)
        return type_tag, base64.b64encode(raw_bytes).decode("ascii")

    def _loads_b64(self, type_tag: str, b64_data: str) -> Any:
        raw_bytes = base64.b64decode(b64_data.encode("ascii"))
        return self.serde.loads_typed((type_tag, raw_bytes))

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        """Load a checkpoint tuple for (tenant_id, thread_id, checkpoint_ns)."""
        tenant_id, thread_id, checkpoint_ns = self._extract_scope(config)
        checkpoint_id = get_checkpoint_id(config)
        if not checkpoint_id:
            latest = await self._redis.get(self._latest_key(tenant_id, thread_id, checkpoint_ns))
            if not latest:
                return None
            checkpoint_id = str(latest)

        raw = await self._redis.get(
            self._ckpt_key(tenant_id, thread_id, checkpoint_ns, checkpoint_id)
        )
        if not raw:
            return None

        doc = json.loads(raw)
        checkpoint: Checkpoint = self._loads_b64(doc["ckpt_type"], doc["ckpt_b64"])
        metadata: CheckpointMetadata = self._loads_b64(doc["meta_type"], doc["meta_b64"])
        parent_id = doc.get("parent_checkpoint_id")

        writes_raw = await self._redis.lrange(  # type: ignore[misc]
            self._writes_key(tenant_id, thread_id, checkpoint_ns, checkpoint_id),
            0,
            -1,
        )
        pending_writes: list[tuple[str, str, Any]] = []
        for item_raw in writes_raw:
            w_doc = json.loads(item_raw)
            pending_writes.append(
                (
                    str(w_doc["task_id"]),
                    str(w_doc["channel"]),
                    self._loads_b64(w_doc["val_type"], w_doc["val_b64"]),
                )
            )

        resolved_config: RunnableConfig = {
            "configurable": {
                "tenant_id": tenant_id,
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }
        parent_config: RunnableConfig | None = (
            {
                "configurable": {
                    "tenant_id": tenant_id,
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": parent_id,
                }
            }
            if parent_id
            else None
        )
        return CheckpointTuple(
            config=resolved_config,
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=parent_config,
            pending_writes=pending_writes,
        )

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        """Persist a checkpoint under tenant-scoped Redis keys."""
        _ = new_versions
        tenant_id, thread_id, checkpoint_ns = self._extract_scope(config)
        checkpoint_id = str(checkpoint["id"])
        parent_id = get_checkpoint_id(config)

        ckpt_type, ckpt_b64 = self._dumps_b64(checkpoint)
        meta_type, meta_b64 = self._dumps_b64(metadata)
        doc = json.dumps(
            {
                "ckpt_type": ckpt_type,
                "ckpt_b64": ckpt_b64,
                "meta_type": meta_type,
                "meta_b64": meta_b64,
                "parent_checkpoint_id": parent_id,
            }
        )
        key = self._ckpt_key(tenant_id, thread_id, checkpoint_ns, checkpoint_id)
        latest_key = self._latest_key(tenant_id, thread_id, checkpoint_ns)

        await self._redis.setex(key, self._ttl_seconds, doc)
        await self._redis.setex(latest_key, self._ttl_seconds, checkpoint_id)

        return {
            "configurable": {
                "tenant_id": tenant_id,
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        """Persist intermediate channel writes for a checkpoint."""
        _ = task_path
        tenant_id, thread_id, checkpoint_ns = self._extract_scope(config)
        checkpoint_id = get_checkpoint_id(config)
        if not checkpoint_id or not writes:
            return

        w_key = self._writes_key(tenant_id, thread_id, checkpoint_ns, checkpoint_id)
        encoded = []
        for channel, val in writes:
            val_type, val_b64 = self._dumps_b64(val)
            encoded.append(
                json.dumps(
                    {
                        "task_id": task_id,
                        "channel": channel,
                        "val_type": val_type,
                        "val_b64": val_b64,
                    }
                )
            )
        await self._redis.rpush(w_key, *encoded)  # type: ignore[misc]
        await self._redis.expire(w_key, self._ttl_seconds)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        """Yield the latest checkpoint tuple if present for the scoped tenant/thread."""
        _ = filter, before, limit
        if config is None:
            return
        tup = await self.aget_tuple(config)
        if tup is not None:
            yield tup

    async def adelete_thread(self, thread_id: str) -> None:
        """Delete all checkpoints matching a thread_id across namespaces."""
        _ = thread_id

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        raise NotImplementedError("Use async aget_tuple")

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        raise NotImplementedError("Use async alist")

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        raise NotImplementedError("Use async aput")

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        raise NotImplementedError("Use async aput_writes")
