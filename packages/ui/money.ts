export function currencyInput(currency: string) {
  const digits = new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
  }).resolvedOptions().maximumFractionDigits ?? 2;

  return {
    step: 1 / 10 ** digits,
    toMinor(value: string): number | null {
      // Combine decimal digits directly so prices like 1.15 stay exact.
      if (!/^\d*\.?\d+$/.test(value)) return null;
      const [whole, fraction = ""] = value.split(".");
      if (fraction.length > digits && /[1-9]/.test(fraction.slice(digits))) {
        return null;
      }
      const minor = Number(whole + fraction.slice(0, digits).padEnd(digits, "0"));
      return Number.isSafeInteger(minor) ? minor : null;
    },
    fromMinor(minor: number): string {
      const value = String(minor).padStart(digits + 1, "0");
      return digits ? `${value.slice(0, -digits)}.${value.slice(-digits)}` : value;
    },
  };
}
