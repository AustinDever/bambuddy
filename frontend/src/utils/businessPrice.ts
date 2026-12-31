// Do not round dollars through floating-point arithmetic. A blank price means
// unknown, not zero. The server uses a signed 32-bit integer column.
export function parsePriceCents(raw: string): number | null | undefined {
  const value = raw.trim();
  if (!value) return null;
  if (!/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(value)) return undefined;
  const [whole = '', fraction = ''] = value.split('.');
  const cents = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  return Number.isSafeInteger(cents) && cents <= 2147483647 ? cents : undefined;
}
