import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Archive, Package, Pencil, Plus, RotateCcw, Search } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { businessDefaultsApi, businessProductsApi, type BusinessCostDefaults, type BusinessProduct, type BusinessProductInput } from '../api/client';
import { ProductDetails } from './ProductDetails';
import { Profitability } from './Profitability';
import { SalesPanel } from './SalesPanel';
import { QrLabel } from './QrLabel';
import { QrNavigator } from './QrNavigator';
import { FilamentDeals } from './FilamentDeals';
import { Button } from '../components/Button';
import { Card, CardContent } from '../components/Card';
import { useToast } from '../contexts/ToastContext';
import { parsePriceCents } from '../utils/businessPrice';

const PAGE_SIZE = 25;
const fieldClass = 'w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark px-3 py-2 text-white focus:outline-none focus:ring-2 focus:ring-bambu-green';
const queryPrefix = ['business-products'];

function editableFields(product: BusinessProduct): BusinessProductInput {
  return {
    sku: product.sku,
    name: product.name,
    description: product.description,
    price_cents: product.price_cents,
    active: product.active,
  };
}

function ProductEditor({
  product, pending, error, onSave, onCancel,
}: {
  product: BusinessProduct | null;
  pending: boolean;
  error: string | null;
  onSave: (data: BusinessProductInput) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation('customBusiness');
  const [sku, setSku] = useState(product?.sku ?? '');
  const [name, setName] = useState(product?.name ?? '');
  const [description, setDescription] = useState(product?.description ?? '');
  const [price, setPrice] = useState(product?.price_cents == null ? '' : (product.price_cents / 100).toFixed(2));
  const [validationError, setValidationError] = useState<string | null>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanSku = sku.trim();
    const cleanName = name.trim();
    const priceCents = parsePriceCents(price);
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(cleanSku)) {
      setValidationError(t('invalidSku'));
    } else if (!cleanName) {
      setValidationError(t('invalidName'));
    } else if (priceCents === undefined) {
      setValidationError(t('invalidPrice'));
    } else {
      setValidationError(null);
      onSave({
        sku: cleanSku, name: cleanName, description: description.trim() || null,
        price_cents: priceCents, active: product?.active ?? true,
      });
    }
  }

  return (
    <Card>
      <CardContent>
        <form onSubmit={submit} className="space-y-4" aria-labelledby="product-editor-heading">
          <h2 className="text-lg font-semibold text-white" id="product-editor-heading">
            {t(product ? 'editProduct' : 'addProduct')}
          </h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="space-y-1 text-sm text-bambu-gray-light">
              <span>{t('sku')}</span>
              <input className={fieldClass} required maxLength={64} value={sku} onChange={e => setSku(e.target.value)} />
            </label>
            <label className="space-y-1 text-sm text-bambu-gray-light">
              <span>{t('translation:common.name')}</span>
              <input className={fieldClass} required maxLength={255} value={name} onChange={e => setName(e.target.value)} />
            </label>
            <label className="space-y-1 text-sm text-bambu-gray-light">
              <span>{t('price')}</span>
              <input className={fieldClass} inputMode="decimal" maxLength={16} value={price} onChange={e => setPrice(e.target.value)} />
            </label>
            <label className="space-y-1 text-sm text-bambu-gray-light sm:col-span-2">
              <span>{t('translation:common.description')}</span>
              <textarea className={fieldClass} rows={3} maxLength={10000} value={description} onChange={e => setDescription(e.target.value)} />
            </label>
          </div>
          {(validationError || error) && <p role="alert" className="text-sm text-red-400">{validationError || error}</p>}
          <div className="flex flex-wrap gap-2 justify-end">
            <Button type="button" variant="secondary" onClick={onCancel} disabled={pending}>{t('translation:common.cancel')}</Button>
            <Button type="submit" disabled={pending}>{t(pending ? 'translation:common.saving' : 'translation:common.save')}</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

const defaultsKey = ['business-cost-defaults'];
const costFields = ['labor_hour_cents', 'wear_hour_cents', 'packaging_order_cents'] as const;

function CostSettings() {
  const { t } = useTranslation('customBusiness');
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  const [open, setOpen] = useState(false);
  const [invalid, setInvalid] = useState(false);
  const defaults = useQuery({
    queryKey: defaultsKey, queryFn: businessDefaultsApi.get, enabled: open,
    refetchOnWindowFocus: false, refetchOnReconnect: false,
  });
  const save = useMutation({
    mutationFn: businessDefaultsApi.replace,
    onSuccess: data => {
      queryClient.setQueryData(defaultsKey, data);
      setOpen(false);
      showToast(t('defaultsSaved'), 'success');
    },
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const data: BusinessCostDefaults = {
      labor_hour_cents: null, wear_hour_cents: null, packaging_order_cents: null,
    };
    for (const field of costFields) {
      const value = parsePriceCents(String(fields.get(field) ?? ''));
      if (value === undefined) {
        setInvalid(true);
        return;
      }
      data[field] = value;
    }
    setInvalid(false);
    save.mutate(data);
  }

  return (
    <div className="space-y-3">
      <Button type="button" variant="secondary" aria-expanded={open} disabled={save.isPending}
        onClick={() => { setOpen(!open); setInvalid(false); save.reset(); }}>
        {t('defaults')}
      </Button>
      {open && (
        <Card>
          <CardContent>
            {defaults.isFetching ? <p role="status">{t('translation:common.loading')}</p>
              : defaults.isError ? <p role="alert">{t('defaultsLoadFailed')}</p>
              : defaults.data && (
                <form onSubmit={submit} aria-label={t('defaults')} className="space-y-3">
                  <p className="text-sm text-bambu-gray-light">{t('defaultsHelp')}</p>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {costFields.map(field => {
                      const cents = defaults.data?.[field];
                      return (
                        <label key={field} className="space-y-1 text-sm text-bambu-gray-light">
                          <span>{t(field)}</span>
                          <input name={field} className={fieldClass} inputMode="decimal" maxLength={16}
                            defaultValue={cents == null ? '' : (cents / 100).toFixed(2)} disabled={save.isPending} />
                        </label>
                      );
                    })}
                  </div>
                  {(invalid || save.isError) && (
                    <p role="alert" className="text-red-400">{t(invalid ? 'invalidCost' : 'defaultsSaveFailed')}</p>
                  )}
                  <Button type="submit" disabled={save.isPending}>
                    {t(save.isPending ? 'translation:common.saving' : 'translation:common.save')}
                  </Button>
                </form>
              )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

export function BusinessProductsPage() {
  const { t, i18n } = useTranslation('customBusiness');
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [includeArchived, setIncludeArchived] = useState(false);
  const [page, setPage] = useState(0);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [pricing, setPricing] = useState<number | null>(null);
  const [editor, setEditor] = useState<BusinessProduct | 'new' | null>(null);
  const products = useQuery({
    queryKey: [...queryPrefix, search.trim(), includeArchived, page],
    queryFn: () => businessProductsApi.list({ search: search.trim(), includeArchived, offset: page * PAGE_SIZE, limit: PAGE_SIZE + 1 }),
  });
  const save = useMutation({
    mutationFn: ({ id, data }: { id?: number; data: BusinessProductInput }) =>
      id === undefined ? businessProductsApi.create(data) : businessProductsApi.replace(id, data),
    onSuccess: async () => {
      setEditor(null);
      showToast(t('saved'), 'success');
      await queryClient.invalidateQueries({ queryKey: queryPrefix });
    },
  });

  const items = products.data?.slice(0, PAGE_SIZE) ?? [];
  const hasNext = (products.data?.length ?? 0) > PAGE_SIZE;
  const error = save.error instanceof Error ? save.error.message : save.error ? t('saveFailed') : null;
  const money = new Intl.NumberFormat(i18n.language || 'en-US', { style: 'currency', currency: 'USD' });

  function openEditor(value: BusinessProduct | 'new' | null) {
    save.reset();
    setEditor(value);
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-sm text-bambu-gray-light">{t('business')}</p>
          <h1 className="text-2xl font-bold text-white flex items-center gap-2">
            <Package className="w-6 h-6" aria-hidden="true" />{t('catalog')}
          </h1>
        </div>
        <Button onClick={() => openEditor('new')} disabled={editor !== null || save.isPending}>
          <Plus className="w-4 h-4" aria-hidden="true" />{t('addProduct')}
        </Button>
      </div>

      <FilamentDeals />
      <QrNavigator />
      <CostSettings />
      <SalesPanel />

      {editor !== null && (
        <ProductEditor
          key={editor === 'new' ? 'new' : editor.id}
          product={editor === 'new' ? null : editor}
          pending={save.isPending}
          error={error}
          onCancel={() => openEditor(null)}
          onSave={data => save.mutate({ id: editor === 'new' ? undefined : editor.id, data })}
        />
      )}
      {editor === null && error && <p role="alert" className="text-sm text-red-400">{error}</p>}

      <Card>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap items-center gap-3">
            <label className="flex items-center gap-2 min-w-0 flex-1">
              <Search className="w-5 h-5 shrink-0 text-bambu-gray-light" aria-hidden="true" />
              <input
                className={fieldClass}
                aria-label={t('searchProducts')}
                placeholder={t('searchProducts')}
                maxLength={255}
                value={search}
                onChange={e => { setSearch(e.target.value); setPage(0); }}
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-bambu-gray-light">
              <input type="checkbox" checked={includeArchived} onChange={e => { setIncludeArchived(e.target.checked); setPage(0); }} />
              {t('includeArchived')}
            </label>
          </div>

          {products.isPending ? (
            <p role="status" className="py-8 text-center text-bambu-gray-light">{t('translation:common.loading')}</p>
          ) : products.isError ? (
            <div role="alert" className="text-center py-8 space-y-3">
              <p className="text-red-400">{t('translation:common.errorLoading')}</p>
              <Button variant="secondary" onClick={() => void products.refetch()}>{t('translation:common.retry')}</Button>
            </div>
          ) : items.length === 0 ? (
            <div className="py-10 text-center text-bambu-gray-light space-y-2">
              <Package className="mx-auto w-10 h-10 opacity-60" aria-hidden="true" />
              <p>{t('empty')}</p>
              {!search.trim() && !includeArchived && page === 0 && <p className="text-sm">{t('firstProduct')}</p>}
            </div>
          ) : (
            <ul className="divide-y divide-bambu-dark-tertiary">
              {items.map(product => (
                <li key={product.id} className="grid gap-3 py-4 sm:grid-cols-[minmax(0,1fr)_minmax(7rem,auto)_auto] sm:items-center">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="font-semibold text-white break-words">{product.name}</h2>
                      <span className={`rounded-full px-2 py-0.5 text-xs ${product.active ? 'bg-bambu-green/15 text-bambu-green' : 'bg-bambu-dark-tertiary text-bambu-gray-light'}`}>
                        {t(product.active ? 'active' : 'archived')}
                      </span>
                    </div>
                    <p className="font-mono text-xs text-bambu-gray-light break-all">{product.sku}</p>
                    {product.description && <p className="text-sm text-bambu-gray-light whitespace-pre-wrap break-words">{product.description}</p>}
                  </div>
                  <div>
                    <p className="text-xs text-bambu-gray-light">{t('price')}</p>
                    <p className="font-medium text-white tabular-nums">{product.price_cents === null ? t('priceNotSet') : money.format(product.price_cents / 100)}</p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" variant="secondary" aria-expanded={pricing === product.id}
                      onClick={() => setPricing(pricing === product.id ? null : product.id)}>
                      {t("profitability")}
                    </Button>
                    <QrLabel kind="product" targetId={product.id} label="product" />
                    <QrLabel kind="stock" targetId={product.id} label="inventory" />
                    <Button size="sm" variant="secondary" aria-expanded={expanded === product.id}
                      onClick={() => setExpanded(expanded === product.id ? null : product.id)}>
                      {t('filesStock')}
                    </Button>
                    <Button size="sm" variant="secondary" disabled={editor !== null || save.isPending} onClick={() => openEditor(product)}>
                      <Pencil className="w-4 h-4" aria-hidden="true" />{t('translation:common.edit')}
                    </Button>
                    <Button size="sm" variant="ghost" disabled={editor !== null || save.isPending} onClick={() => {
                      save.reset();
                      save.mutate({ id: product.id, data: { ...editableFields(product), active: !product.active } });
                    }}>
                      {product.active ? <Archive className="w-4 h-4" aria-hidden="true" /> : <RotateCcw className="w-4 h-4" aria-hidden="true" />}
                      {t(product.active ? 'archive' : 'reactivate')}
                    </Button>
                  </div>
                  {pricing === product.id && <Profitability product={product} />}
                  {expanded === product.id && <ProductDetails product={product} />}
                </li>
              ))}
            </ul>
          )}

          {(page > 0 || hasNext) && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-bambu-dark-tertiary pt-3">
              <Button variant="secondary" onClick={() => setPage(p => Math.max(0, p - 1))} disabled={page === 0}>{t('translation:common.previous')}</Button>
              <span className="text-sm text-bambu-gray-light">{t('page', { page: page + 1 })}</span>
              <Button variant="secondary" onClick={() => setPage(p => p + 1)} disabled={!hasNext}>{t('translation:common.next')}</Button>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
