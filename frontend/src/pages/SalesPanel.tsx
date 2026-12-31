import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { businessDefaultsApi, businessProductsApi, estimateApi, getAuthToken } from '../api/client';
import { OrderShipment, type ShippingInfo } from './OrderShipment';
import { QrLabel } from './QrLabel';
import { calculate } from '../utils/profitability';
import { parsePriceCents } from '../utils/businessPrice';

interface Customer {
  id: number; revision: number; name: string; contact: string; address: string; notes: string;
}
interface Item {
  sku: string; name: string; product_id: number; quantity: number; price: number; cost: number; allocated: number;
}
interface Order extends ShippingInfo {
  id: number; revision: number; customer: string; address: string; channel: string; reference: string;
  created_at: string; status: string; items: Item[]; profit: number; revenue: number; freight: number;
}
type Write = { path: string; data: unknown; method?: string };
const salesActionLabels: Record<string, string> = { allocate: 'salesAllocate', cancel: 'salesCancel', ship: 'salesShip', complete: 'salesComplete' };
const field = 'block w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark p-2 text-white';
const button = 'border border-bambu-green rounded-lg px-3 py-2 text-white disabled:opacity-40 hover:bg-bambu-dark-tertiary';
const grid = 'grid gap-3 sm:grid-cols-2 lg:grid-cols-4';
const usd = (n: number) => (n / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' });
const keys = ['business-sales'];

async function sales<T>(path: string, data?: unknown, method = data === undefined ? 'GET' : 'POST'): Promise<T> {
  const token = getAuthToken();
  const response = await fetch('/api/v1/business/products/sales/' + path, {
    method, cache: 'no-store', credentials: 'include', body: JSON.stringify(data),
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) },
  });
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check all entries and reload if needed.');
  return result;
}

function LineEditor({ remove }: { remove?: () => void }) {
  const { t } = useTranslation('customBusiness');
  const [search, setSearch] = useState('');
  const [id, setId] = useState(0);
  const products = useQuery({
    queryKey: [...keys, 'products', search],
    queryFn: () => businessProductsApi.list({ search, includeArchived: false, offset: 0, limit: 100 }),
  });
  const product = products.data?.find(p => p.id === id);
  const estimate = useQuery({ queryKey: ['estimate', id], queryFn: () => estimateApi.get(id), enabled: !!id });
  const shop = useQuery({ queryKey: ['business-cost-defaults'], queryFn: businessDefaultsApi.get });
  const calc = estimate.data && shop.data ? calculate(estimate.data.inputs, shop.data, null) : null;
  const cost = calc && (calc.base - calc.costs.freight - calc.costs.packaging - calc.costs.fixedFee);
  return <div className={grid}>
    <label>{t("salesFindSku")}<input className={field} value={search} onChange={e => { setSearch(e.target.value); setId(0); }} /></label>
    <label>{t("salesProduct")}<select className={field} name="product" required value={id || ''} onChange={e => setId(Number(e.target.value))}>
      <option value="">{t("salesSelectProduct")}</option>
      {products.data?.map(p => <option key={p.id} value={p.id}>{p.sku} · {p.name}</option>)}
    </select></label>
    <label>{t("salesUnits")}<input className={field} required type="number" min="1" max="10000" name="quantity" defaultValue="1" /></label>
    <label>{t("salesUnitPrice")}<input key={id} className={field} required type="number" min="0" step=".01" name="price"
      defaultValue={product?.price_cents == null ? '' : product.price_cents / 100} /></label>
    <label>{t("salesUnitCost")}<input key={id + '-' + cost} className={field} required type="number" min="0" step=".01" name="cost"
      disabled={!!id && (estimate.isLoading || shop.isLoading)} defaultValue={cost == null ? '' : cost / 100} /></label>
    {products.isError && <p role="alert">{t("salesProductsFailed")}</p>}
    {remove && <button className={button} type="button" onClick={remove}>{t("salesRemoveLine")}</button>}
  </div>;
}

function Sales() {
  const { t } = useTranslation('customBusiness');
  const client = useQueryClient();
  const [mode, setMode] = useState<'list' | 'customer' | 'order'>('list');
  const [person, setPerson] = useState<Customer>();
  const [lines, setLines] = useState([1]);
  const [filter, setFilter] = useState('');
  const customers = useQuery({ queryKey: [...keys, 'customers'], queryFn: () => sales<Customer[]>('customers'), gcTime: 0 });
  const orders = useQuery({ queryKey: [...keys, 'orders'], queryFn: () => sales<Order[]>('orders'), gcTime: 0 });
  const write = useMutation({
    mutationFn: ({ path, data, method }: Write) => sales(path, data, method),
    retry: false, gcTime: 0,
    onError: () => client.invalidateQueries({ queryKey: [...keys, 'orders'] }),
    onSuccess: async () => {
      setMode('list');
      setPerson(undefined);
      setLines([1]);
      setFilter('');
      await Promise.all([client.invalidateQueries({ queryKey: keys }), client.invalidateQueries({ queryKey: ['finished-stock'] })]);
    },
  });
  const matches = (value: string) => value.toLowerCase().includes(filter.trim().toLowerCase());
  if (customers.isError || orders.isError) return <p role="alert">{t("salesLoadFailed")} <button onClick={() => void client.invalidateQueries({ queryKey: keys })}>{t("salesRetry")}</button></p>;
  return <fieldset disabled={write.isPending} className="space-y-4 min-w-0">
    {write.isError && <p role="alert" className="text-red-400">{write.error.message}</p>}
    {mode !== 'list' && <button className={button} onClick={() => { write.reset(); setMode('list'); setPerson(undefined); setLines([1]); }}>{t("salesBack")}</button>}
    {mode === 'customer' && <form className={grid} onSubmit={e => {
      e.preventDefault();
      const fields = Object.fromEntries(new FormData(e.currentTarget));
      write.mutate(person ? { path: 'customers/' + person.id, method: 'PUT', data: { ...fields, revision: person.revision } }
        : { path: 'customers', data: fields });
    }}>
      <label>{t("salesName")}<input className={field} name="name" required maxLength={150} defaultValue={person?.name} /></label>
      <label>{t("salesContact")}<input className={field} name="contact" maxLength={255} defaultValue={person?.contact} /></label>
      <label>{t("salesAddress")}<textarea className={field} name="address" maxLength={600} defaultValue={person?.address} /></label>
      <label>{t("salesNotes")}<textarea className={field} name="notes" maxLength={1000} defaultValue={person?.notes} /></label>
      <button className={button}>{t("salesSaveCustomer")}</button>
    </form>}
    {mode === 'order' && <form className="space-y-4" onSubmit={e => {
      e.preventDefault();
      const form = new FormData(e.currentTarget);
      const cents = (v: FormDataEntryValue) => parsePriceCents(String(v));
      const items = form.getAll('product').map((id, i) => ({
        product_id: Number(id), quantity: Number(form.getAll('quantity')[i]),
        price: cents(form.getAll('price')[i]), cost: cents(form.getAll('cost')[i]),
      }));
      if (items.some(i => i.cost == null || i.price == null)) return window.alert(t("salesCheckPrices"));
      write.mutate({ path: 'orders', data: {
        customer_id: Number(form.get('customer')), channel: form.get('channel'), reference: form.get('reference'), items,
        ...Object.fromEntries(['fees', 'shipping', 'freight', 'packaging'].map(k => [k, cents(form.get(k)!)])),
      } });
    }}>
      <div className={grid}>
        <label>{t("salesCustomer")}<select className={field} required name="customer" defaultValue=""><option value="">{t("salesSelectCustomer")}</option>
          {customers.data?.map(c => <option key={c.id} value={c.id}>{c.name} · #{c.id}</option>)}</select></label>
        <label>{t("salesChannel")}<select className={field} name="channel">{['Direct','Etsy','eBay','Other'].map(c => <option key={c}>{c}</option>)}</select></label>
        <label>{t("salesOrderReference")}<input className={field} name="reference" maxLength={100} /></label>
      </div>
      <p>{t("salesCostHelp")}</p>
      {lines.map(n => <LineEditor key={n} remove={lines.length > 1 ? () => setLines(lines.filter(v => v !== n)) : undefined} />)}
      <button className={button} type="button" disabled={lines.length >= 50} onClick={() => setLines([...lines, Math.max(...lines) + 1])}>{t("salesAddLine")}</button>
      <div className={grid}>
        {Object.entries({ fees: t("salesFees"), shipping: t("salesBuyerShipping"), freight: t("salesFreight"), packaging: t("salesPackaging") }).map(([k,label]) =>
          <label key={k}>{label} ($)<input name={k} className={field} required min="0" step=".01" type="number" defaultValue="0" /></label>)}
      </div>
      <button className={button}>{t("salesCreateOrder")}</button>
    </form>}
    {mode === 'list' && <>
      <div className="flex flex-wrap gap-3">
        <button className={button} onClick={() => setMode('customer')}>{t("salesNewCustomer")}</button>
        <button className={button} disabled={!customers.data?.length} onClick={() => setMode('order')}>{t("salesNewOrder")}</button>
        <input className={field} aria-label={t("salesFilter")} placeholder={t("salesSearch")} value={filter} onChange={e => setFilter(e.target.value)} />
      </div>
      <details><summary className="cursor-pointer">{t("salesCustomers")} {customers.data?.length ?? 0})</summary>
        {customers.data?.filter(c => matches(c.name + ' ' + c.contact)).map(c => <button key={c.id} className={field + ' text-left'} onClick={() => { setPerson(c); setMode('customer'); }}>{c.name} · #{c.id} · {c.contact} · {t("salesEdit")}</button>)}
      </details>
      {orders.data?.length === 0 && <p>{t("salesEmpty")}</p>}
      {orders.data?.filter(o => matches([o.id,o.reference,o.customer,o.channel,o.status,o.shipment?.tracking,o.shipment?.carrier,...o.items.map(i => i.sku)].join(' '))).map(o =>
        <article key={o.id} className="rounded-xl bg-bambu-dark p-4 space-y-2 break-words">
          <h3 className="font-bold">#{o.id} · {o.customer} · {o.status} · {o.channel} {o.reference}</h3>
          <QrLabel kind="order" targetId={o.id} label="order" />
          <p>{o.created_at.slice(0,10)} {t("salesRevenue")} {usd(o.revenue)} · {o.status === 'cancelled' ? t("salesCancelled") : t("salesEstimatedProfit") + ' ' + usd(o.profit)}</p>
          {o.items.map(i => <p key={i.product_id}>{i.sku} · {i.name} × {i.quantity} at {usd(i.price)} {t("salesCost")} {usd(i.cost)} each
            {o.status !== 'cancelled' && <> {t("salesAllocated")} {i.allocated}/{i.quantity}{o.status === 'production' && <strong>{t("salesMake")} {i.quantity - i.allocated}</strong>}</>}</p>)}
          <OrderShipment order={o} send={request => write.mutate(request)} />
          {o.status === 'production' && <p>{t("salesProductionHelp")}</p>}
          <div className="flex flex-wrap gap-2">
            {Object.entries({ allocate: ['open','production'], cancel: ['open','production','ready'], ship: ['ready'], complete: ['shipped'] })
              .filter(([action,states]) => !o.pending && !(action === 'cancel' && o.shipment) && states.includes(o.status)).map(([action]) =>
                <button key={action} className={button} onClick={() => {
                  if (action !== 'allocate' && !window.confirm(t(salesActionLabels[action]) + ' #' + o.id + '?')) return;
                  write.mutate({ path: 'orders/' + o.id, data: { action, revision: o.revision } });
                }}>{t(salesActionLabels[action])}</button>)}
          </div>
        </article>)}
    </>}
  </fieldset>;
}

export function SalesPanel() {
  const { t } = useTranslation('customBusiness');
  const [open, setOpen] = useState(false);
  return <section className="rounded-xl bg-bambu-dark-secondary p-4 space-y-4">
    <button className="font-semibold text-white" aria-expanded={open} onClick={() => setOpen(!open)}>{t("salesTitle")} {open ? '−' : '+'}</button>
    {open && <Sales />}
  </section>;
}
