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

export interface CartItemResponse {
  id: string;
  product_id: string;
  product_name: string;
  unit_price_minor: number;
  currency: string;
  quantity: number;
  line_total_minor: number;
}

export interface CartResponse {
  id: string;
  tenant_id: string;
  customer_id: string;
  status: string;
  items: CartItemResponse[];
  subtotal_minor: number;
  tax_minor: number;
  shipping_minor: number;
  total_minor: number;
  currency: string;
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

export interface CheckoutResponse {
  order: OrderResponse;
  payment: PaymentAttemptResponse;
  replayed: boolean;
}

export interface ReturnItemResponse {
  id: string;
  order_item_id: string;
  quantity: number;
}

export interface ReturnResponse {
  id: string;
  tenant_id: string;
  order_id: string;
  customer_id: string;
  reason: string;
  status: string;
  evidence_urls: string[];
  items: ReturnItemResponse[];
  created_at: string;
  updated_at: string;
}

export interface RefundEligibilityResponse {
  order_id: string;
  outcome: string;
  eligible: boolean;
  calculated_amount_minor: number;
  remaining_refundable_minor: number;
  currency: string;
  requires_human_approval: boolean;
  risk_score: number;
  risk_signals: string[];
  reasons: string[];
  rule_ids: string[];
  policy_version: number;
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
  rule_ids: string[];
  created_at: string;
}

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

export interface RefundTimelineEventResponse {
  timestamp: string;
  event_type: string;
  summary: string;
  details: Record<string, unknown>;
}

export interface RefundTimelineResponse {
  refund_request_id: string;
  current_status: string;
  events: RefundTimelineEventResponse[];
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

export const ALLOWED_EVIDENCE_MIME_TYPES = [
  "image/jpeg",
  "image/png",
  "image/webp",
  "application/pdf",
  "video/mp4",
] as const;

export const MAX_EVIDENCE_SIZE_BYTES = 5 * 1024 * 1024;

export function validateEvidenceFile(file: File): string | null {
  if (file.size <= 0) {
    return "Evidence file must not be empty.";
  }
  if (file.type === "video/mp4") return file.size > 25 * 1024 * 1024 ? "Video exceeds the 25 MB maximum size." : null;
  if (file.size > MAX_EVIDENCE_SIZE_BYTES) {
    return "Evidence file exceeds the 5 MB maximum size.";
  }
  if (
    !ALLOWED_EVIDENCE_MIME_TYPES.includes(
      file.type as (typeof ALLOWED_EVIDENCE_MIME_TYPES)[number],
    )
  ) {
    return "Unsupported file type. Allowed: JPEG, PNG, WebP, PDF or MP4.";
  }
  return null;
}

export const REFUND_STATUS_META: Record<
  string,
  { label: string; badgeClass: string }
> = {
  submitted: {
    label: "Submitted",
    badgeClass: "border-slate-200 bg-slate-50 text-slate-700",
  },
  needs_information: {
    label: "Needs Information",
    badgeClass: "border-amber-200 bg-amber-50 text-amber-800",
  },
  awaiting_human_approval: {
    label: "Awaiting Human Approval",
    badgeClass: "border-amber-200 bg-amber-50 text-amber-800",
  },
  risk_review: {
    label: "Risk Review",
    badgeClass: "border-amber-200 bg-amber-50 text-amber-800",
  },
  approved: {
    label: "Approved",
    badgeClass: "border-emerald-200 bg-emerald-50 text-emerald-700",
  },
  rejected: {
    label: "Rejected",
    badgeClass: "border-red-200 bg-red-50 text-red-700",
  },
  processing: {
    label: "Processing",
    badgeClass: "border-sky-200 bg-sky-50 text-sky-700",
  },
  succeeded: {
    label: "Succeeded",
    badgeClass: "border-emerald-200 bg-emerald-50 text-emerald-700",
  },
  failed: {
    label: "Failed",
    badgeClass: "border-red-200 bg-red-50 text-red-700",
  },
  cancelled: {
    label: "Cancelled",
    badgeClass: "border-slate-200 bg-slate-100 text-slate-600",
  },
};

export function formatMoney(minorUnits: number, currency = "INR"): string {
  try {
    const formatter = new Intl.NumberFormat(undefined, {style:"currency", currency});
    const digits = formatter.resolvedOptions().maximumFractionDigits ?? 2;
    return formatter.format(minorUnits / 10 ** digits);
  } catch {
    return `${currency} ${minorUnits} minor units`;
  }
}
