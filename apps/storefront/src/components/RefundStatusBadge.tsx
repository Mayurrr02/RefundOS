import { REFUND_STATUS_META } from "@/lib/types";

interface RefundStatusBadgeProps {
  status: string;
}

export function RefundStatusBadge({ status }: RefundStatusBadgeProps) {
  const meta = REFUND_STATUS_META[status] ?? {
    label: status.replaceAll("_", " "),
    badgeClass: "border-slate-200 bg-slate-50 text-slate-700",
  };

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${meta.badgeClass}`}
    >
      {meta.label}
    </span>
  );
}
