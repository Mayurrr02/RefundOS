"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Container } from "./Container";

const pages = ["Catalog", "Cart", "Orders", "Refunds", "Notifications"];

export function Header({ surfaceName, tenantSlug }: {
  surfaceName: string;
  tenantSlug?: string;
}) {
  const pathname = usePathname();
  const query = tenantSlug ? `?tenant=${encodeURIComponent(tenantSlug)}` : "";
  return (
    <header className="site-header">
      <Container className="shell">
        <Link href={`/${query}`} className="brand">
          <svg aria-hidden="true" viewBox="0 0 36 36" fill="none">
            <rect width="36" height="36" rx="11" fill="#006e67"/>
            <path d="m14 7-5 5 5 5m-5-5h11a7 7 0 0 1 0 14h-7" stroke="white" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/>
            <circle cx="10" cy="26" r="2.5" fill="#8be9ce"/>
          </svg>
          RefundOS <small>{surfaceName}</small>
        </Link>
        <nav aria-label="Main">
          {pages.map((label, index) => {
            const path = index === 0 ? "/" : `/${label.toLowerCase()}`;
            const active = pathname === path || pathname.startsWith(path + "/") || (index === 0 && pathname.startsWith("/products/"));
            return (
              <Link key={path} href={path + query} aria-current={active ? "page" : undefined}>
                {label}
              </Link>
            );
          })}
        </nav>
        <span className="sandbox-flag">Sandbox · No real payments</span>
        {tenantSlug && (
          <span className="store-label">
            <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round">
              <path d="M3 10l2-6h14l2 6a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0ZM5 13v7h14v-7M10 20v-5h4v5"/>
            </svg>
            {tenantSlug}
          </span>
        )}
      </Container>
    </header>
  );
}
