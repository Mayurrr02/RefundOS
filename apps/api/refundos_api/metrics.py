"""Thread-safe observability metrics registry, Prometheus export, and operational alerts."""

from collections import defaultdict
from threading import Lock

from refundos_shared_schemas import OperationalAlert


class MetricsRegistry:
    """In-process metrics collector for API, MCP, LangGraph, refunds, and notifications."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: dict[str, int] = defaultdict(int)
        self._latency_sum_ms: dict[str, float] = defaultdict(float)
        self._latency_count: dict[str, int] = defaultdict(int)

    def inc(self, name: str, value: int = 1) -> None:
        with self._lock:
            self._counters[name] += value

    def observe_latency(self, name: str, latency_ms: float) -> None:
        with self._lock:
            self._latency_sum_ms[name] += max(0.0, latency_ms)
            self._latency_count[name] += 1

    def snapshot(self) -> tuple[dict[str, int], dict[str, float]]:
        with self._lock:
            counters = dict(self._counters)
            avg_ms = {
                k: round(self._latency_sum_ms[k] / self._latency_count[k], 2)
                for k in self._latency_count
                if self._latency_count[k] > 0
            }
        return counters, avg_ms

    def render_prometheus(self) -> str:
        """Render counters and latency averages in Prometheus text exposition format."""
        counters, avg_ms = self.snapshot()
        lines: list[str] = []
        for k, v in sorted(counters.items()):
            metric_name = k.replace(".", "_").replace("-", "_")
            lines.append(f"# TYPE {metric_name} counter")
            lines.append(f"{metric_name} {v}")
        for k, avg_val in sorted(avg_ms.items()):
            metric_name = f"{k.replace('.', '_').replace('-', '_')}_avg_ms"
            lines.append(f"# TYPE {metric_name} gauge")
            lines.append(f"{metric_name} {avg_val}")
        return "\n".join(lines) + ("\n" if lines else "")

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._latency_sum_ms.clear()
            self._latency_count.clear()


metrics_registry = MetricsRegistry()


def evaluate_operational_alerts(
    *,
    reconciliation_backlog: int,
    dead_letter_notifications: int,
    failed_executions: int,
    api_5xx_count: int,
) -> list[OperationalAlert]:
    """Evaluate deterministic operational alert thresholds."""
    alerts: list[OperationalAlert] = []
    if reconciliation_backlog > 0:
        alerts.append(
            OperationalAlert(
                code="reconciliation_backlog_nonzero",
                severity="warning" if reconciliation_backlog < 5 else "critical",
                message="Pending refund executions require reconciliation",
                current_value=reconciliation_backlog,
            )
        )
    if dead_letter_notifications > 0:
        alerts.append(
            OperationalAlert(
                code="notification_dead_letter_nonzero",
                severity="warning",
                message="Dead-lettered notifications require inspection",
                current_value=dead_letter_notifications,
            )
        )
    if failed_executions > 0:
        alerts.append(
            OperationalAlert(
                code="refund_execution_failures",
                severity="warning",
                message="One or more refund executions failed",
                current_value=failed_executions,
            )
        )
    if api_5xx_count > 0:
        alerts.append(
            OperationalAlert(
                code="api_server_errors",
                severity="critical",
                message="HTTP 5xx errors observed on API",
                current_value=api_5xx_count,
            )
        )
    return alerts
