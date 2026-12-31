export interface ShopRates {
  labor_hour_cents: number | null;
  wear_hour_cents: number | null;
  packaging_order_cents: number | null;
}

export interface Estimate extends ShopRates {
  grams: number;
  kg_cents: number;
  print_minutes: number;
  watts: number;
  kwh_mills: number;
  labor_minutes: number;
  other_cents: number;
  freight_cents: number;
  shipping_cents: number;
  marketplace: 'direct' | 'etsy' | 'ebay' | 'other';
  fee_bps: number;
  fixed_cents: number;
  reserve_bps: number;
  margin_bps: number;
}

export interface EstimateRecord {
  revision: number;
  inputs: Estimate;
}

// Round each expense to cents. Use integer ceiling division for price floors.
export function calculate(e: Estimate, shop: ShopRates, price: number | null) {
  const labor = e.labor_hour_cents ?? shop.labor_hour_cents;
  const wear = e.wear_hour_cents ?? shop.wear_hour_cents;
  const packaging = e.packaging_order_cents ?? shop.packaging_order_cents;
  const retained = 10000 - e.fee_bps - e.reserve_bps;
  if ((labor === null && e.labor_minutes > 0) || wear === null || packaging === null ||
      retained <= e.margin_bps || e.print_minutes <= 0) return null;
  const costs = {
    material: Math.round(e.grams * e.kg_cents / 1000),
    power: Math.round(e.watts * e.print_minutes * e.kwh_mills / 600000),
    machine: Math.round(e.print_minutes * wear / 60),
    handsOn: Math.round(e.labor_minutes * (labor ?? 0) / 60),
    packaging,
    extras: e.other_cents,
    freight: e.freight_cents,
    fixedFee: e.fixed_cents,
  };
  const base = Object.values(costs).reduce((sum, n) => sum + n, 0);
  function floorPrice(rate: number) {
    const gross = (BigInt(base) * 10000n + BigInt(rate - 1)) / BigInt(rate);
    return Math.max(0, Number(gross) - e.shipping_cents);
  }
  const floors = { costs, base, breakEven: floorPrice(retained), recommended: floorPrice(retained - e.margin_bps) };
  if (price === null) return { ...floors, sale: null };
  const revenue = price + e.shipping_cents;
  const variable = Math.round(revenue * e.fee_bps / 10000);
  const reserve = Math.round(revenue * (e.fee_bps + e.reserve_bps) / 10000) - variable;
  const total = base + variable + reserve;
  const profit = revenue - total;
  return {
    ...floors,
    sale: { revenue, variable, reserve, total, profit,
      margin: revenue ? profit * 100 / revenue : null,
      hourly: Math.round(profit * 60 / e.print_minutes) },
  };
}
