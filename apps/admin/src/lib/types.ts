export interface UserResponse {
  id: string;
  email: string;
  full_name: string;
  is_platform_admin: boolean;
  is_active: boolean;
  active_tenant_id: string | null;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  active_tenant_id: string | null;
}

export interface TenantResponse {
  store?: {currency:string;time_zone:string} | null;
  id: string;
  name: string;
  slug: string;
  status: string;
  created_at: string;
}

export interface MembershipSummary {
  membership_id: string;
  tenant_id: string;
  tenant_name: string;
  tenant_slug: string;
  tenant_status: string;
  role: string;
  status: string;
  created_at: string;
}

export interface TenantWithMembershipResponse {
  tenant: TenantResponse;
  membership: MembershipSummary;
}

export interface ProductResponse {
  id: string;
  tenant_id: string;
  name: string;
  slug: string;
  description: string | null;
  sku: string | null;
  price_minor: number;
  currency: string;
  stock_quantity: number;
  is_active: boolean;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface OrderItemResponse {
  id: string;
  product_id: string;
  product_name: string;
  sku: string | null;
  unit_price_minor: number;
  quantity: number;
  line_total_minor: number;
}

export interface PaymentAttemptResponse {
  id: string;
  provider: string;
  provider_order_id: string | null;
  provider_payment_id: string | null;
  amount_minor: number;
  currency: string;
  status: string;
  failure_reason: string | null;
  created_at: string;
}

export interface OrderResponse {
  id: string;
  tenant_id: string;
  customer_id: string;
  order_number: string;
  status: string;
  subtotal_minor: number;
  tax_minor: number;
  shipping_minor: number;
  total_minor: number;
  currency: string;
  shipping_address: Record<string, unknown>;
  billing_address: Record<string, unknown>;
  items: OrderItemResponse[];
  payment_attempts: PaymentAttemptResponse[];
  created_at: string;
  updated_at: string;
}

export interface CurrencyAnalytics {
  currency: string;
  total_requested_minor: number;
  total_approved_minor: number;
  total_succeeded_minor: number;
  total_pending_minor: number;
  request_count: number;
}

export interface DailyTrendPoint {
  date: string;
  request_count: number;
  succeeded_by_currency_minor: Record<string, number>;
}

export interface RecentActivityItem {
  id: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  created_at: string;
}

export interface OperationsAnalyticsResponse {
  total_refund_requests: number;
  pending_approvals_count: number;
  reconciliation_backlog_count: number;
  risk_review_count: number;
  status_distribution: Record<string, number>;
  currency_metrics: Record<string, CurrencyAnalytics>;
  daily_trends: DailyTrendPoint[];
  recent_activity: RecentActivityItem[];
}

export interface OperationsExecutionItem {
  id: string;
  provider: string;
  provider_refund_id: string | null;
  amount_minor: number;
  currency: string;
  status: string;
  reconciliation_status: string;
  last_error_code: string | null;
  last_error_detail: string | null;
  submitted_at: string | null;
  completed_at: string | null;
}

export interface OperationsRefundItem {
  id: string;
  order_id: string;
  status: string;
  requested_amount_minor: number | null;
  approved_amount_minor: number | null;
  currency: string;
  policy_version: number;
  reason: string;
  executions: OperationsExecutionItem[];
  created_at: string;
  updated_at: string;
}

export interface OperationsRefundListResponse {
  items: OperationsRefundItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface ReconcileResultResponse {
  reconciled_count: number;
  execution_ids: string[];
}

export interface OperationalAlert {
  code: string;
  severity: string;
  message: string;
  current_value: number;
}

export interface ObservabilityResponse {
  counters: Record<string, number>;
  latency_avg_ms: Record<string, number>;
  backlog: Record<string, number>;
  alerts: OperationalAlert[];
  extra: Record<string, unknown>;
}

export function formatMoney(minorUnits: number, currency = "INR"): string {
  try {
    const formatter = new Intl.NumberFormat(undefined, {style:"currency", currency});
    const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
    return formatter.format(minorUnits / 10 ** digits);
  } catch {
    return `${currency} ${minorUnits} minor units`;
  }
}
