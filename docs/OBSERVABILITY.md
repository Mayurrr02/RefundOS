# Observability, Metrics & Alerting (Phase 7)

This document describes the Phase 7 observability, structured logging, Prometheus metrics, and operational alerting in RefundOS.

---

## 1. Metrics Registry (`apps/api/refundos_api/metrics.py`)

`MetricsRegistry` tracks:
- **API HTTP metrics:** Request counts, latency averages (`latency_avg_ms`), and error rates
- **MCP & Agent metrics:** FastMCP tool call counts and LangGraph workflow run counters
- **Payment & Refund metrics:** Payment/refund execution outcomes and reconciliation backlog
- **Notification metrics:** Outbox deliveries, failures, and dead-lettered notifications

---

## 2. Endpoints

- **`GET /metrics`:** Prometheus text exposition endpoint (`text/plain; version=0.0.4`). Protected by `Authorization: Bearer <METRICS_AUTH_TOKEN>` when `METRICS_AUTH_TOKEN` is configured, and disabled (`403 Forbidden`) in `staging`/`production` if `METRICS_AUTH_TOKEN` is unset. (`/health` and `/health/ready` remain open for load balancer/container probes.)
- **`GET /api/v1/operations/observability`:** Tenant-scoped (`owner` / `admin`) JSON endpoint returning `ObservabilityResponse` (`counters`, `latency_avg_ms`, `backlog`, `alerts`), rendered in the `apps/admin` `/operations` Observability & Alerts panel.

---

## 3. Alert Evaluation (`evaluate_operational_alerts`)

Evaluates live operational thresholds (such as pending reconciliation backlog, elevated error rates, and notification dead-letter counts) and surfaces structured alert items in `ObservabilityResponse.alerts`.

---

## 4. Structured Logging & Privacy

- All API, MCP, and LangGraph logs emit structured JSON with `correlation_id` / `trace_id`.
- Secrets (`AUTH_TOKEN_SECRET`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`), JWTs, `RefundAuthorization` tokens, and `password_hash` are **never** logged or exposed in metrics labels.
