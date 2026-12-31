import { describe, expect, it } from 'vitest';
import { calculate, type Estimate } from '../utils/profitability';

const shop = { wear_hour_cents: 50, labor_hour_cents: 1800, packaging_order_cents: 100 };
const inputs: Estimate = {
  grams: 100, kg_cents: 2000, print_minutes: 120, watts: 100, kwh_mills: 150,
  labor_minutes: 10, labor_hour_cents: null, wear_hour_cents: null, packaging_order_cents: null,
  other_cents: 0, freight_cents: 500, shipping_cents: 300, marketplace: 'etsy',
  fee_bps: 1000, fixed_cents: 45, reserve_bps: 0, margin_bps: 3000,
};

describe('Unit economics', () => {
  it('includes buyer shipping in fees and separates it from seller freight', () => {
    const quote = calculate(inputs, shop, 2200)!;
    expect(quote.base).toBe(1248);
    expect(quote.breakEven).toBe(1087);
    expect(quote.recommended).toBe(1780);
    expect(quote.sale).toEqual({
      revenue: 2500, variable: 250, reserve: 0, total: 1498, profit: 1002, hourly: 501, margin: 40.08,
    });
  });

  it('distinguishes missing, free and inherited values', () => {
    expect(calculate(inputs, shop, null)?.sale).toBeNull();
    expect(calculate(inputs, { ...shop, wear_hour_cents: null }, 0)).toBeNull();
    const free = calculate({ ...inputs, shipping_cents: 0, wear_hour_cents: 0 }, shop, 0)!;
    expect(free.sale?.margin).toBeNull();
    expect(free.sale?.profit).toBe(-1148);
    expect(calculate({ ...inputs, margin_bps: 9000 }, shop, 100)).toBeNull();
  });
});
