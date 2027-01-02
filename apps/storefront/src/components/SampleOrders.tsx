"use client";

import { useState } from "react";
import { apiFetch } from "@/lib/api";

function SampleOrder({ id, label }: { id: string; label: string }) {
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);

  async function evaluate() {
    setBusy(true);
    setResult("");
    try {
      const outcome = await apiFetch<string>(`/api/v1/samples/${id}/refund`);
      if (outcome === "auto_approved") setResult("Auto-approved under the sample policy.");
      else if (outcome === "awaiting_human_approval") setResult("Above the limit. A reviewer would need to approve this refund.");
      else setResult("No automatic approval. Check the sample policy.");
    } catch {
      setResult("Could not check the sample policy. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-lg border border-slate-200 p-4">
      <p className="font-medium">{label} · Paid</p>
      <button type="button" className="mt-2 rounded-md bg-slate-900 px-3 py-2 text-white"
        disabled={busy} onClick={evaluate}>
        {busy ? "Checking…" : "Try full refund"}
      </button>
      <p role="status" className="mt-2">{result}</p>
    </div>
  );
}

export function SampleOrders() {
  return (
    <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-800">
      <summary className="cursor-pointer font-semibold">Try a sample refund without signing in or paying</summary>
      <p className="my-3">These fictional orders use a $50 automatic approval limit. No money moves and no request is saved.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        <SampleOrder id="shirt" label="Shirt · $25.00" />
        <SampleOrder id="jeans" label="Jeans · $115.00" />
      </div>
    </details>
  );
}
