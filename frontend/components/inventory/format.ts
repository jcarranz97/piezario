/** Money and quantities as the inventory shows them. Client-safe. */

/** "$12.99"; more digits for sub-cent unit prices, so 0.0227 stays readable. */
export function money(currency: string, value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const digits = n !== 0 && Math.abs(n) < 1 ? 4 : 2;
  return `${currency}${n.toFixed(digits).replace(/(\.\d{2}\d*?)0+$/, "$1")}`;
}

/** A Decimal string without trailing zeros: "100.0000" to "100". */
export function quantity(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  return Number.isFinite(n) ? String(n) : value;
}
