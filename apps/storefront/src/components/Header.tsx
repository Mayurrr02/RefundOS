import Link from "next/link";
import { Container } from "./Container";

interface HeaderProps {
  surfaceName: string;
  port: number;
  tenantSlug?: string;
}

export function Header({ surfaceName, port, tenantSlug }: HeaderProps) {
  const query = tenantSlug ? `?tenant=${encodeURIComponent(tenantSlug)}` : "";

  return (
    <header className="border-b border-slate-200 bg-white">
      <Container className="flex min-h-16 flex-wrap items-center justify-between gap-3 py-3">
        <div className="flex min-w-0 flex-wrap items-center gap-3 md:gap-6">
          <div className="flex items-center gap-3">
            <Link
              href={`/${query}`}
              className="text-base font-semibold tracking-tight text-slate-900"
            >
              RefundOS
            </Link>
            <span className="text-slate-300">/</span>
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700">
              {surfaceName}
            </span>
          </div>

          <nav className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm font-medium text-slate-600">
            <Link href={`/${query}`} className="hover:text-slate-900">
              Catalog
            </Link>
            <Link href={`/cart${query}`} className="hover:text-slate-900">
              Cart
            </Link>
            <Link href={`/orders${query}`} className="hover:text-slate-900">
              Orders
            </Link>
            <Link href={`/refunds${query}`} className="hover:text-slate-900">
              Refunds
            </Link>
            <Link
              href={`/notifications${query}`}
              className="hover:text-slate-900"
            >
              Notifications
            </Link>
          </nav>
        </div>

        <div className="flex min-w-0 items-center gap-3 break-all text-xs text-slate-500">
          {tenantSlug ? (
            <span className="rounded-md border border-slate-200 bg-slate-50 px-2.5 py-0.5 font-mono text-slate-700">
              {tenantSlug}
            </span>
          ) : null}
          <span className="font-mono text-slate-400">:{port}</span>
        </div>
      </Container>
    </header>
  );
}
