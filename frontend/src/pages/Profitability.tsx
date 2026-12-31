import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { businessDefaultsApi, estimateApi, type BusinessProduct } from '../api/client';
import { Button } from '../components/Button';
import { ShippingQuotes } from './ShippingQuotes';
import { calculate, type Estimate, type EstimateRecord, type ShopRates } from '../utils/profitability';
import { parsePriceCents } from '../utils/businessPrice';

const field = 'block w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark p-2 text-white';
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const money = (cents: number) => usd.format(cents / 100);
const max = 2147483647;
type Numeric = Exclude<keyof Estimate, 'marketplace'>;
// Decimal places and maximum stored integer, matching the API.
const limits: Record<Numeric, [number, number]> = {
  grams: [0, 1000000], kg_cents: [2, 10000000], print_minutes: [0, 1000000],
  watts: [0, 100000], kwh_mills: [3, 100000], wear_hour_cents: [2, max],
  labor_minutes: [0, 1000000], labor_hour_cents: [2, max], other_cents: [2, max],
  packaging_order_cents: [2, max], freight_cents: [2, max], shipping_cents: [2, max],
  fee_bps: [2, 9999], fixed_cents: [2, max], reserve_bps: [2, 9999], margin_bps: [2, 9999],
};
const keys = Object.keys(limits) as Numeric[];
const initial = {
  grams: '', kg_cents: '', print_minutes: '', watts: '', kwh_mills: '', wear_hour_cents: '',
  labor_minutes: '', labor_hour_cents: '', other_cents: '0', packaging_order_cents: '',
  freight_cents: '0', shipping_cents: '0', fee_bps: '0', fixed_cents: '0', reserve_bps: '0', margin_bps: '30',
};

function draft(saved: EstimateRecord | null) {
  const fields = { ...initial };
  if (saved) for (const k of keys) {
    const value = saved.inputs[k];
    if (value !== null) fields[k] = (value / 10 ** limits[k][0]).toFixed(limits[k][0]);
  }
  return fields;
}

function parse(fields: typeof initial, marketplace: Estimate['marketplace']) {
  const inputs = { marketplace } as Estimate;
  for (const k of keys) {
    const raw = fields[k].trim();
    if (!raw && (k === 'wear_hour_cents' || k === 'labor_hour_cents' || k === 'packaging_order_cents')) {
      inputs[k] = null;
      continue;
    }
    const [places, upper] = limits[k];
    if (!/^(?:\d+\.?\d*|\.\d+)$/.test(raw) || (raw.split('.')[1]?.length ?? 0) > places) return null;
    const n = Math.round(Number(raw) * 10 ** places);
    if (n > upper || (k === 'print_minutes' && !n)) return null;
    inputs[k] = n;
  }
  return inputs;
}

type Props = { product: BusinessProduct };

export function Profitability({ product }: Props) {
  const { t } = useTranslation('customBusiness');
  const shop = useQuery({ queryKey: ['business-cost-defaults'], queryFn: businessDefaultsApi.get });
  const saved = useQuery({
    queryKey: ['estimate', product.id], queryFn: () => estimateApi.get(product.id),
    staleTime: 0, refetchOnWindowFocus: false,
  });
  if (shop.isError || saved.isError) return <p role="alert">{t('estimateLoadFailed')}</p>;
  if (!shop.data || saved.data === undefined) return <p role="status">{t('loading')}</p>;
  return <Calculator product={product} shop={shop.data} saved={saved.data} />;
}

function Calculator({ product, shop, saved }: Props & { shop: ShopRates; saved: EstimateRecord | null }) {
  const { t } = useTranslation('customBusiness');
  const client = useQueryClient();
  const [revision, setRevision] = useState(saved?.revision ?? 0);
  const [fields, setFields] = useState(() => draft(saved));
  const [channel, setChannel] = useState<Estimate['marketplace']>(saved?.inputs.marketplace ?? 'direct');
  const [trial, setTrial] = useState('');
  const [shipping, setShipping] = useState(false);
  const save = useMutation({
    mutationFn: (inputs: Estimate) => estimateApi.save(product.id, { inputs, revision }),
    retry: false,
    onSuccess: record => {
      setRevision(record.revision);
      client.setQueryData(['estimate', product.id], record);
    },
  });
  const inputs = parse(fields, channel);
  const price = trial.trim() ? parsePriceCents(trial) : product.price_cents;
  const tooHigh = inputs && inputs.fee_bps + inputs.margin_bps + inputs.reserve_bps >= 10000;
  const result = inputs && price !== undefined ? calculate(inputs, shop, price) : null;
  const sale = result?.sale;
  const row = (label: string, value: string) => (
    <div key={label} className="flex flex-wrap justify-between gap-2">
      <dt>{label}</dt><dd className="font-medium tabular-nums">{value}</dd>
    </div>
  );
  return (
    <section className="min-w-0 space-y-4 rounded-lg bg-bambu-dark-tertiary/40 p-4 text-sm text-bambu-gray-light sm:col-span-3">
      <h3 className="font-semibold text-white">{t('profitability')}</h3>
      <p>{t('estimateHelp')}</p>
      <div className="grid gap-5 lg:grid-cols-3">
        <fieldset disabled={save.isPending} className="grid min-w-0 gap-3 sm:grid-cols-2 lg:col-span-2">
          <label>{t('channel')}
            <select className={field} value={channel} onChange={e => {
              setChannel(e.target.value as Estimate['marketplace']);
              save.reset();
            }}>
              {(['direct', 'etsy', 'ebay', 'other'] as const).map(c => <option key={c} value={c}>{t(c)}</option>)}
            </select>
          </label>
          <label>{t('trial')}
            <input className={field} inputMode="decimal" maxLength={16} value={trial}
              placeholder={product.price_cents === null ? t('priceNotSet') : money(product.price_cents)}
              onChange={e => setTrial(e.target.value)} />
          </label>
          {keys.map(k => {
            const rate = k in shop ? shop[k as keyof ShopRates] : undefined;
            return <label key={k}>{t(k)}
              <input className={field} inputMode={limits[k][0] ? 'decimal' : 'numeric'} maxLength={16}
                placeholder={rate === undefined ? '' : rate === null ? t('priceNotSet') : money(rate)}
                value={fields[k]} onChange={e => {
                  setFields({ ...fields, [k]: e.target.value });
                  save.reset();
                }} />
            </label>;
          })}
        </fieldset>
        <div className="space-y-3 rounded-lg bg-bambu-dark p-4" aria-live="polite">
          {!inputs ? <p>{t('estimateInvalid')}</p> : tooHigh ? <p>{t('ratesHigh')}</p>
            : price === undefined ? <p>{t('invalidPrice')}</p> : !result ? <p>{t('missingShop')}</p> : <>
              <dl className="space-y-1">
                {Object.entries(result.costs).map(([key, value]) => row(t(key as keyof typeof result.costs), money(value)))}
                {row(t('beforeFees'), money(result.base))}
                {sale && <>
                  {row(t('variable'), money(sale.variable))}
                  {row(t('reserve'), money(sale.reserve))}
                  {row(t('totalCost'), money(sale.total))}
                  {row(t('revenue'), money(sale.revenue))}
                </>}
              </dl>
              {sale ? <dl className={sale.profit < 0 ? 'text-red-400' : 'text-bambu-green'}>
                {row(t('profit'), money(sale.profit))}
                {row(t('margin'), sale.margin === null ? t('undefinedMargin') : sale.margin.toFixed(2) + '%')}
                {row(t('hourly'), money(sale.hourly))}
              </dl> : <p>{t('needPrice')}</p>}
              <dl className="border-t border-bambu-dark-tertiary pt-3 text-white">
                {row(t('breakEven'), money(result.breakEven))}
                {row(t('recommended'), money(result.recommended))}
              </dl>
              <p>{t('priceHelp')}</p>
            </>}
        </div>
      </div>
      <Button size="sm" variant="secondary" aria-expanded={shipping} onClick={() => setShipping(!shipping)}>
        {t("shippingTools")}
      </Button>
      {shipping && <ShippingQuotes disabled={save.isPending} apply={cents => {
        setFields({ ...fields, freight_cents: (cents / 100).toFixed(2) });
        save.reset();
      }} />}
      {product.active && <Button size="sm" disabled={!result || save.isPending}
        onClick={() => { if (inputs && result) save.mutate(inputs); }}>{t('saveEstimate')}</Button>}
      {save.isSuccess && <p role="status">{t('estimateSaved')}</p>}
      {save.isError && <p role="alert">{t('estimateSaveFailed')}</p>}
    </section>
  );
}
