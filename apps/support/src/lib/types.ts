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

export interface ReviewerCheckResponse {
  tenant_id: string;
  user_id: string;
  role: string;
  status: string;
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

export interface RefundDecisionResponse {
  id: string;
  policy_id: string;
  policy_version: number;
  outcome: string;
  eligible: boolean;
  calculated_amount_minor: number;
  currency: string;
  requires_human_approval: boolean;
  risk_score: number;
  risk_signals: string[];
  reasons: string[];
  rule_ids: list_str;
  created_at: string;
}

type list_str = string[];

export interface RefundApprovalResponse {
  id: string;
  reviewer_membership_id: string;
  reviewer_user_id: string;
  decision: string;
  note: string | null;
  decided_at: string;
}

export interface RefundExecutionResponse {
  id: string;
  provider: string;
  provider_refund_id: string | null;
  amount_minor: number;
  currency: string;
  idempotency_key: string;
  status: string;
  reconciliation_status: string;
  last_error_code: string | null;
  last_error_detail: string | null;
  submitted_at: string | null;
  completed_at: string | null;
}

export interface RefundRequestResponse {
  id: string;
  tenant_id: string;
  order_id: string;
  customer_id: string;
  return_request_id: string | null;
  policy_id: string;
  policy_version: number;
  requested_amount_minor: number | null;
  approved_amount_minor: number | null;
  currency: string;
  reason: string;
  evidence: Record<string, unknown>;
  status: string;
  idempotency_key: string;
  latest_decision: RefundDecisionResponse | null;
  approval: RefundApprovalResponse | null;
  latest_execution: RefundExecutionResponse | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalCustomerSummary {
  id: string;
  name: string;
  email: string;
}

export interface ApprovalOrderItemSummary {
  id: string;
  product_id: string;
  product_name: string;
  sku: string | null;
  unit_price_minor: number;
  quantity: number;
  line_total_minor: number;
}

export interface ApprovalOrderSummary {
  id: string;
  order_number: string;
  status: string;
  subtotal_minor: number;
  tax_minor: number;
  shipping_minor: number;
  total_minor: number;
  currency: string;
  created_at: string;
  items: ApprovalOrderItemSummary[];
}

export interface ApprovalPaymentSummary {
  provider: string;
  provider_payment_id: string | null;
  amount_minor: number;
  currency: string;
  status: string;
}

export interface ApprovalCaseDetailResponse {
  refund_request: RefundRequestResponse;
  customer: ApprovalCustomerSummary;
  order: ApprovalOrderSummary;
  payment: ApprovalPaymentSummary | null;
  prior_refund_count: number;
  prior_refunded_amount_minor: number;
}

export interface InAppNotificationResponse {
  id: string;
  tenant_id: string;
  user_id: string;
  event_type: string;
  title: string;
  body: string;
  resource_type: string | null;
  resource_id: string | null;
  is_read: boolean;
  read_at: string | null;
  created_at: string;
}

export interface NotificationPreferenceResponse {
  tenant_id: string;
  user_id: string;
  in_app_enabled: boolean;
  email_enabled: boolean;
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
