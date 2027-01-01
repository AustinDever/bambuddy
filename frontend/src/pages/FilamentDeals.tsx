import { useState, type FormEvent } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { filamentDealsApi } from '../api/client';
import { parsePriceCents } from '../utils/businessPrice';

interface Deal {
  id: number;
  store: string;
  link: string;
  brand: string;
  material: string;
  color: string;
  refill: boolean;
  price: number;
  shipping: number | null;
  count: number | null;
  grams: number | null;
  per_spool: number | null;
  per_kg: number | null;
  available: boolean;
  manual: boolean;
  favorite: boolean;
  target: number | null;
  stock_limit: number | null;
  checked: string;
  stale: boolean;
  low: number | null;
  averages: Record<string, number | null>;
  history: [string, number][];
  alerted: boolean;
}

interface Board {
  searchable?: boolean;
  provider?: string;
  attempted?: string;
  configured: boolean;
  hours: number;
  failed: boolean;
  internal: boolean;
  usd: boolean;
  items: Deal[];
}

const field = 'block w-full min-w-0 rounded border border-bambu-dark-tertiary bg-bambu-dark p-2 text-white';
const grid = 'grid gap-3 sm:grid-cols-2 lg:grid-cols-3';
const action = 'rounded bg-bambu-green px-3 py-2 font-medium text-black disabled:opacity-50';
const money = (c: number | null) => c == null ? '—' : '$' + (c / 100).toFixed(2);
const amount = (c?: number | null) => c == null ? '' : (c / 100).toFixed(2);
const filters = ['store', 'brand', 'material', 'color', 'grams'] as const;

function PriceFields({ item }: { item?: Deal }) {
  const { t } = useTranslation('customBusiness');
  return <>
    <label>{t('fdPrice')}<input className={field} name="price" required type="number" step="0.01" min="0.01" max="100000" defaultValue={amount(item?.price)} /></label>
    <label>{t('fdShipping')}<input className={field} name="shipping" type="number" step="0.01" min="0" max="100000" defaultValue={amount(item?.shipping)} /></label>
    <label><input name="available" type="checkbox" defaultChecked={item?.available ?? true} /> {t('fdInStock')}</label>
  </>;
}

function Savings({ rate }: { rate: number }) {
  const { t } = useTranslation('customBusiness');
  const [old, setOld] = useState('');
  const [grams, setGrams] = useState('');
  const [batch, setBatch] = useState('1');
  const before = parsePriceCents(old);
  const valid = (s: string) => /^\d{1,5}$/.test(s) && Number(s) > 0;
  const delta = before != null && before <= 10000000 && valid(grams) && valid(batch) && Number(batch) <= 1000
    ? (before - rate) * Number(grams) : null;
  return <details>
    <summary className="cursor-pointer">{t('fdPreview')}</summary>
    <div className={grid}>
      <label>{t('fdBefore')}<input className={field} type="number" step="0.01" min="0" value={old} onChange={e => setOld(e.target.value)} /></label>
      <label>{t('fdUse')}<input className={field} type="number" min="1" value={grams} onChange={e => setGrams(e.target.value)} /></label>
      <label>{t('fdBatch')}<input className={field} type="number" min="1" max="1000" value={batch} onChange={e => setBatch(e.target.value)} /></label>
    </div>
    {delta != null && <output>{t('fdSavings', { unit: money(Math.round(delta / 1000)), total: money(Math.round(delta * Number(batch) / 1000)) })}</output>}
  </details>;
}

function receiptKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
}

function PriceTrend({ item }: { item: Deal }) {
  const { t } = useTranslation('customBusiness');
  if (item.history.length < 2) return null;
  const values = item.history.map(([, v]) => v);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const dates = item.history.map(([day]) => Date.parse(day));
  const span = dates[dates.length - 1] - dates[0];
  const points = values.map((v, i) =>
    [4 + (dates[i] - dates[0]) * 292 / (span || 1), max === min ? 40 : 76 - (v - min) * 72 / (max - min)].join(',')
  ).join(' ');
  return <figure className="my-2 max-w-md">
    <svg role="img" aria-label={t('fdHistory')} viewBox="0 0 300 80" className="w-full text-bambu-green">
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2" />
    </svg>
    <figcaption>{t('fdRange', { min: money(min), max: money(max) })}</figcaption>
  </figure>;
}

const sites = ['us.elegoo.com', 'www.sunlu.com', 'us.store.bambulab.com', 'shop.polymaker.com'];

function StoreSearch({ board }: { board: Board }) {
  const { t } = useTranslation('customBusiness');
  const [input, setInput] = useState('');
  const term = input.trim();
  const search = useMutation({
    mutationFn: async (term: string) => {
      const result = await filamentDealsApi.save('/search', 'POST', { term }) as Deal[];
      return result.sort((a, b) => Number(b.available) - Number(a.available)
        || (a.per_kg ?? Infinity) - (b.per_kg ?? Infinity));
    },
    retry: false,
  });
  return <section className="space-y-3 rounded-lg border border-bambu-dark-tertiary p-3">
    <form className="flex flex-wrap items-end gap-2" onSubmit={event => {
      event.preventDefault();
      if (board.searchable && term.length >= 2 && !search.isPending) search.mutate(term);
    }}>
      <label className="min-w-0 flex-1">{t('fdSearch')}
        <input type="search" className={field} maxLength={80} value={input} placeholder={t('fdExample')}
          onChange={e => { setInput(e.target.value); search.reset(); }} disabled={search.isPending} />
      </label>
      {board.searchable && <button className={action} disabled={term.length < 2 || search.isPending}>
        {search.isPending ? t('fdLoading') : t('fdSearchStore', { store: board.provider })}
      </button>}
    </form>
    <p>{t('fdSites')}</p>
    {term.length >= 2 && <div className="flex flex-wrap gap-3">{sites.map(site =>
      <a className="text-bambu-green underline" key={site} target="_blank" rel="noopener noreferrer"
        href={'https://www.google.com/search?q=' + encodeURIComponent('site:' + site + ' ' + term)}>{site} ↗</a>
    )}</div>}
    {!board.searchable && <p>{t('fdNoSearch')} <a className="text-bambu-green underline" target="_blank" rel="noopener noreferrer"
      href="https://github.com/AustinDever/bambuddy/blob/custom-dev/docs/custom-business-catalog.md#store-search">{t('fdGuide')}</a></p>}
    {search.isError && <p role="alert">{search.error.message}</p>}
    {search.data && <div aria-live="polite" className="max-h-96 space-y-2 overflow-auto">
      <p>{search.data.length ? t('fdStorePreview') : t('fdNoResults')}</p>
      {search.data.map(item => <div key={item.link} className="rounded bg-bambu-dark p-2">
        <a href={item.link} target="_blank" rel="noopener noreferrer" className="text-bambu-green underline">
          {item.brand} · {item.material} · {item.color} · {item.refill ? t('fdRefill') : t('fdSpool')}
        </a>
        <p>{item.store} · {money(item.price)} · {money(item.per_kg)} / kg · {money(item.per_spool)} {t('fdEach')}</p>
        <p>{t('fdPack', { count: item.count ?? '?', grams: item.grams ?? '?', price: money(item.price), shipping: t('fdUnknown') })}</p>
        {!item.available && <p>{t('fdUnavailable')}</p>}
        {item.per_kg == null && <p>{t('fdUnverified')}</p>}
      </div>)}
    </div>}
  </section>;
}

function DealBoard() {
  const { t } = useTranslation('customBusiness');
  const [filter, setFilter] = useState<Record<string, string>>({});
  const [favorites, setFavorites] = useState(false);
  const [inStock, setInStock] = useState(false);
  const [review, setReview] = useState(false);
  const [sort, setSort] = useState('kg');
  const [limit, setLimit] = useState(12);
  const [receiptKeys, setReceiptKeys] = useState<Record<number, string>>({});
  const query = useQuery({
    queryKey: ['filament-deals'], queryFn: () => filamentDealsApi.list<Board>(),
    refetchOnWindowFocus: false, retry: false, refetchInterval: 300000,
  });
  const save = useMutation({
    mutationFn: ({ path, data }: { path: string; data: object }) =>
      filamentDealsApi.save(path, !path || path === '/refresh' || path.endsWith('/receive') || path.endsWith('/verify') ? 'POST' : 'PUT', data),
    retry: false,
    onSuccess: async () => { await query.refetch(); },
  });
  const board = query.data;
  if (!board) return query.isError
    ? <button type="button" onClick={() => void query.refetch()}>{t('fdRetry')}</button>
    : <p role="status">{t('fdLoading')}</p>;

  function submit(event: FormEvent<HTMLFormElement>, path: string, item?: Deal) {
    event.preventDefault();
    if (save.isPending) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const str = (key: string) => String(data.get(key) ?? '').trim();
    const number = (key: string) => str(key) === '' ? null : Number(str(key));
    const cents = (key: string) => parsePriceCents(str(key));
    const price = { price: cents('price'), shipping: cents('shipping'), available: data.has('available') };
    if (!path) {
      save.mutate({ path, data: {
        ...price, store: str('store'), link: str('link'), brand: str('brand'), material: str('material'),
        color: str('color'), refill: data.has('refill'), grams: number('grams'), count: number('count'),
      } }, { onSuccess: () => form.reset() });
    } else if (path === '/schedule') {
      save.mutate({ path, data: { hours: number('hours') } });
    } else if (path.endsWith('/verify') && item) {
      save.mutate({ path, data: { count: number('count'), grams: number('grams'), checked: item.checked } });
    } else if (path.endsWith('/watch')) {
      save.mutate({ path, data: {
        favorite: data.has('favorite'), target: cents('target'), stock_limit: number('stock_limit'),
      } });
    } else if (path.endsWith('/receive') && item) {
      const quantity = number('quantity');
      const total = cents('total');
      if (!quantity || !total || !window.confirm(t('fdConfirm', {
        quantity, total: money(total), name: [item.brand, item.material, item.color].join(' '), grams: item.grams,
      }))) return;
      const key = receiptKeys[item.id] ?? receiptKey();
      setReceiptKeys(prev => ({ ...prev, [item.id]: key }));
      save.mutate({ path, data: { key, quantity, total_cents: total, confirmed: true } }, {
        onSuccess: () => {
          form.reset();
          setReceiptKeys(prev => ({ ...prev, [item.id]: receiptKey() }));
        },
      });
    } else {
      save.mutate({ path, data: price });
    }
  }

  const rank = (item: Deal) => {
    if (sort === 'spool') return item.per_spool ?? Infinity;
    if (sort === 'drop') return item.averages[30] && item.per_kg != null ? item.per_kg / item.averages[30] : Infinity;
    return item.per_kg ?? Infinity;
  };
  const visible = board.items.filter(item =>
    (!inStock || (item.available && !item.stale)) && (!review || item.per_kg == null) &&
    (!favorites || item.favorite) && filters.every(k => !filter[k] || String(item[k]) === filter[k]) &&
    (!filter.kind || filter.kind === (item.refill ? 'refill' : 'spool'))
  ).sort((a, b) => Number(a.stale || !a.available) - Number(b.stale || !b.available)
    || rank(a) - rank(b));

  return <fieldset className="min-w-0 space-y-4 text-sm" disabled={save.isPending}>
    <StoreSearch board={board} />
    <h3 className="font-medium">{t('fdTracked')}</h3>
    <p>{t('fdBasis')}</p>
    {board.provider && <p>{t('fdSource', { provider: board.provider })} {board.attempted &&
      t('fdAttempt', { time: new Date(board.attempted).toLocaleString() })}</p>}
    {board.configured ? <form className="flex flex-wrap items-end gap-2" onSubmit={e => submit(e, '/schedule')}>
      <label>{t('fdHours')}<input name="hours" className={field} type="number" required min="1" max="168" defaultValue={board.hours} /></label>
      <button className={action}>{t('fdSchedule')}</button>
      <button type="button" className={action} onClick={() => save.mutate({ path: '/refresh', data: {} })}>{t('fdRefresh')}</button>
    </form> : <p>{t('fdManual')}</p>}
    {board.failed && <p role="alert">{t('fdFailed')}</p>}
    <details>
      <summary className="cursor-pointer font-medium text-bambu-green">{t('fdNew')}</summary>
      <form className={grid} onSubmit={e => submit(e, '')}>
        {filters.map(k => <label key={k}>{t('fdFields.' + k)}
          <input name={k} className={field} required={k !== 'grams'} type={k === 'grams' ? 'number' : 'text'} min="1" max="50000" maxLength={k === 'material' ? 50 : k === 'store' ? 80 : 100} />
        </label>)}
        <label>{t('fdCount')}<input name="count" className={field} type="number" min="1" max="1000" /></label>
        <label>{t('fdLink')}<input name="link" type="url" pattern="https://.+" maxLength={1024} required className={field} /></label>
        <label><input name="refill" type="checkbox" /> {t('fdRefill')}</label>
        <PriceFields />
        <button className={action}>{t('fdAdd')}</button>
      </form>
    </details>
    <div className={grid}>
      {filters.map(k => <label key={k}>{t('fdFields.' + k)}
        <select className={field} value={filter[k] ?? ''} onChange={e => setFilter({ ...filter, [k]: e.target.value })}>
          <option value="">{t('fdAll')}</option>
          {[...new Set(board.items.map(i => i[k]).filter(v => v != null))].sort().map(v => <option key={v} value={v}>{v}</option>)}
        </select>
      </label>)}
      <label>{t('fdFormat')}<select className={field} value={filter.kind ?? ''} onChange={e => setFilter({ ...filter, kind: e.target.value })}>
        <option value="">{t('fdAll')}</option><option value="refill">{t('fdRefill')}</option><option value="spool">{t('fdSpool')}</option>
      </select></label>
      <label><input type="checkbox" checked={favorites} onChange={e => setFavorites(e.target.checked)} /> {t('fdFavorites')}</label>
      <label>{t('fdSort')}<select className={field} value={sort} onChange={e => setSort(e.target.value)}>
        <option value="kg">{t('fdKg')}</option><option value="spool">{t('fdUnit')}</option>
        <option value="drop">{t('fdDrop')}</option>
      </select></label>
      <label><input type="checkbox" checked={inStock} onChange={e => setInStock(e.target.checked)} /> {t('fdCurrentStock')}</label>
      <label><input type="checkbox" checked={review} onChange={e => setReview(e.target.checked)} /> {t('fdNeedsReview')}</label>
    </div>
    <div className="sticky top-0 z-10 bg-bambu-dark-secondary" aria-live="polite">
      {save.isPending ? t('fdSaving') : save.isError ? <p role="alert">{save.error.message} · {t('fdError')}</p>
        : save.isSuccess ? t('fdSaved') : null}
      {query.isError && <button type="button" onClick={() => void query.refetch()}>{t('fdRetry')}</button>}
    </div>
    {!visible.length && <p>{board.items.length ? t('fdEmpty') : t('fdNoTracked')}</p>}
    {visible.slice(0, limit).map(item => <article key={item.id} className="space-y-3 rounded-lg border border-bambu-dark-tertiary p-3 break-words">
      <div className="flex flex-wrap justify-between gap-2">
        <a className="font-semibold text-bambu-green underline" href={item.link} target="_blank" rel="noopener noreferrer">
          {item.favorite && '★ '}{item.brand} · {item.material} · {item.color} · {item.refill ? t('fdRefill') : t('fdSpool')}
        </a>
        <strong>{money(item.per_kg)} / kg · {money(item.per_spool)} {t('fdEach')}</strong>
      </div>
      <p>{item.store} · {item.manual ? t('fdEntry') : t('fdFeed')} · {new Date(item.checked).toLocaleString(undefined, { timeZoneName: 'short' })}</p>
      <p>{t('fdPack', { count: item.count ?? '?', grams: item.grams ?? '?', price: money(item.price),
        shipping: item.shipping == null ? t('fdUnknown') : money(item.shipping) })}</p>
      <p className="text-amber-300">
        {item.stale && t('fdStale')} {!item.available && t('fdUnavailable')} {item.per_kg == null && t('fdUnverified')} {item.alerted && t('fdReached')}
      </p>
      {item.per_kg == null && !item.stale && <details><summary className="cursor-pointer">{t('fdVerify')}</summary>
        <form className={grid} onSubmit={e => submit(e, '/' + item.id + '/verify', item)}>
          <label>{t('fdCount')}<input className={field} name="count" type="number" min="1" max="1000" required readOnly={item.count != null} defaultValue={item.count ?? ''} /></label>
          <label>{t('customBusiness:fdFields.grams')}<input className={field} name="grams" type="number" min="1" max="50000" required readOnly={item.grams != null} defaultValue={item.grams ?? ''} /></label>
          <button className={action}>{t('fdVerify')}</button>
        </form>
      </details>}
      {item.manual && <details><summary className="cursor-pointer">{t('fdUpdate')}</summary>
        <form key={item.checked} className={grid} onSubmit={e => submit(e, '/' + item.id + '/price')}>
          <PriceFields item={item} /><button className={action}>{t('fdRecord')}</button>
        </form>
      </details>}
      <details><summary className="cursor-pointer">{t('fdHistory')} · {t('fdLow')} {money(item.low)}</summary>
        <PriceTrend item={item} />
        <p>{Object.entries(item.averages).map(([days, value]) => t('fdAverage', { days, price: money(value) })).join(' · ')}</p>
        <ul className="max-h-40 overflow-y-auto">{item.history.slice().reverse().map(([day, value]) => <li key={day}>{day} · {money(value)}</li>)}</ul>
      </details>
      <details><summary className="cursor-pointer">{t('fdWatch')} · {money(item.target)}</summary>
        <p>{t('fdNotify')}</p>
        <form className={grid} onSubmit={e => submit(e, '/' + item.id + '/watch')}>
          <label><input name="favorite" type="checkbox" defaultChecked={item.favorite} /> {t('fdFavorite')}</label>
          <label>{t('fdTarget')}<input className={field} type="number" step="0.01" min="0.01" max="100000" name="target" disabled={item.per_kg == null} defaultValue={amount(item.target)} /></label>
          {board.internal && <label>{t('fdStock')}<input className={field} type="number" min="0" max="1000000" name="stock_limit" disabled={item.per_kg == null} defaultValue={item.stock_limit ?? ''} /></label>}
          <button className={action}>{t('fdSaveWatch')}</button>
        </form>
      </details>
      {item.per_kg != null && <Savings rate={item.per_kg} />}
      {board.internal && board.usd && item.per_kg != null ? <details>
        <summary className="cursor-pointer">{t('fdReceive')}</summary>
        <p>{t('fdReceiptHelp')}</p>
        <form className={grid} onSubmit={e => submit(e, '/' + item.id + '/receive', item)}>
          <label>{t('fdQuantity')}<input name="quantity" className={field} type="number" min="1" max="100" required /></label>
          <label>{t('fdTotal')}<input name="total" className={field} type="number" min="0.01" max="100000" step="0.01" required /></label>
          <button className={action}>{t('fdReview')}</button>
        </form>
      </details> : <p>{t('fdBlocked')}</p>}
    </article>)}
    {visible.length > limit && <button type="button" className={action} onClick={() => setLimit(limit + 12)}>{t('fdMore')}</button>}
  </fieldset>;
}

export function FilamentDeals() {
  const { t } = useTranslation('customBusiness');
  const [open, setOpen] = useState(false);
  return <section className="space-y-3 rounded-xl bg-bambu-dark-secondary p-4 text-white">
    <button className="w-full text-left font-semibold" type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
      {open ? '−' : '+'} {t('fdTitle')}
    </button>
    {open && <DealBoard />}
  </section>;
}
