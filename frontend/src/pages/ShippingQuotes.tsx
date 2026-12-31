import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { shippingApi, type Parcel } from '../api/client';
import { Button } from '../components/Button';

const field = 'block w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark p-2 text-white';
const dimensions = ['length', 'width', 'height', 'weight'] as const;
const address = ['street1', 'city', 'state', 'zip'] as const;
const queryKey = ['business-shipping-templates'];

export function ShippingQuotes({ disabled, apply }: { disabled: boolean; apply: (cents: number) => void }) {
  const { t } = useTranslation('customBusiness');
  const client = useQueryClient();
  const [name, setName] = useState('');
  const [size, setSize] = useState({ length: '', width: '', height: '', weight: '' });
  const [destination, setDestination] = useState({ street1: '', city: '', state: '', zip: '', residential: true });
  const [confirm, setConfirm] = useState<number>();
  const [applied, setApplied] = useState(false);
  const settings = useQuery({ queryKey, queryFn: shippingApi.settings });
  const edit = useMutation({
    mutationFn: async (value: number | (Parcel & { name: string })) => {
      if (typeof value === 'number') await shippingApi.remove(value);
      else await shippingApi.create(value);
    },
    onSuccess: async () => {
      setName('');
      setConfirm(undefined);
      await client.invalidateQueries({ queryKey });
    },
    retry: false,
  });
  const rates = useMutation({
    mutationFn: (parcel: Parcel) => shippingApi.quote(parcel, destination),
    retry: false,
    gcTime: 0,
  });
  function clearRates() {
    rates.reset();
    setApplied(false);
  }
  const parcel = {} as Parcel;
  for (const key of dimensions) parcel[key] = Math.round(Number(size[key]) * 100);
  const valid = dimensions.every(k => /^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(size[k]) &&
    parcel[k] > 0 && parcel[k] <= (k === 'weight' ? 240000 : 20000));
  const ready = destination.street1.trim() && destination.city.trim() &&
    /^[A-Z]{2}$/.test(destination.state) && /^\d{5}(-\d{4})?$/.test(destination.zip);

  return (
    <fieldset className="min-w-0 space-y-3 rounded-lg bg-bambu-dark p-4" disabled={disabled || edit.isPending || rates.isPending}>
      <legend className="font-semibold text-white">{t('parcelTitle')}</legend>
      {settings.isError && <p role="alert">{t('templatesFailed')}</p>}
      {settings.data?.templates.map(item => (
        <div className="flex flex-wrap items-center gap-2" key={item.id}>
          <Button size="sm" variant="secondary" onClick={() => {
            clearRates();
            setConfirm(undefined);
            setSize({ length: String(item.length / 100), width: String(item.width / 100),
              height: String(item.height / 100), weight: String(item.weight / 100) });
          }}>{item.name}</Button>
          <span>{t('packedSize', { l: item.length / 100, w: item.width / 100, h: item.height / 100, oz: item.weight / 100 })}</span>
          <Button size="sm" variant="ghost" onClick={() => {
            if (confirm === item.id) edit.mutate(item.id);
            else setConfirm(item.id);
          }}>{t(confirm === item.id ? 'confirmRemove' : 'removeParcel')}</Button>
          {confirm === item.id && <Button size="sm" variant="ghost" onClick={() => setConfirm(undefined)}>{t('keepParcel')}</Button>}
        </div>
      ))}
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {dimensions.map(k => <label key={k}>{t(k)}
          <input className={field} inputMode="decimal" maxLength={8} value={size[k]} onChange={e => {
            clearRates();
            setSize({ ...size, [k]: e.target.value });
          }} />
        </label>)}
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label>{t('parcelName')}
          <input className={field} maxLength={80} value={name} onChange={e => setName(e.target.value)} />
        </label>
        <Button size="sm" variant="secondary" disabled={!valid || !name.trim()}
          onClick={() => edit.mutate({ ...parcel, name: name.trim() })}>{t('saveParcel')}</Button>
      </div>
      {edit.isError && <p role="alert">{t('parcelFailed')}</p>}
      {settings.data && !settings.data.configured && <p>{t('shippingSetup')}</p>}
      {settings.data?.configured && <>
        <p>{t('quoteHelp')}</p>
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {address.map(k => <label key={k}>{t(k)}
            <input className={field} autoComplete="off" maxLength={{ street1: 100, city: 80, state: 2, zip: 10 }[k]}
              value={destination[k]} onChange={e => {
                clearRates();
                setDestination({ ...destination, [k]: k === 'state' ? e.target.value.toUpperCase() : e.target.value });
              }} />
          </label>)}
        </div>
        <label className="block"><input type="checkbox" checked={destination.residential} onChange={e => {
          clearRates();
          setDestination({ ...destination, residential: e.target.checked });
        }} /> {t('residential')}</label>
        <Button size="sm" disabled={!ready || !valid || rates.isPending} onClick={() => {
          setApplied(false);
          rates.mutate(parcel);
        }}>{t(rates.isPending ? 'quoting' : 'quoteNow')}</Button>
        {rates.isError && <p role="alert">{t('quoteFailed')}</p>}
        {rates.data?.length === 0 && <p>{t('noQuotes')}</p>}
        {rates.data?.map((rate, i) => (
          <div key={i} className="flex flex-wrap items-center justify-between gap-2">
            <span>{rate.carrier} · {rate.service} · {t('quoteAmount', { amount: (rate.cents / 100).toFixed(2) })}
              {' '}{rate.days !== null && t('quoteDays', { days: rate.days })}</span>
            {rate.mode === 'test' ? <strong>{t('testQuote')}</strong> :
              <Button size="sm" variant="secondary" onClick={() => {
                apply(rate.cents);
                setApplied(true);
              }}>{t('applyQuote')}</Button>}
          </div>
        ))}
        {applied && <p role="status">{t('appliedQuote')}</p>}
      </>}
    </fieldset>
  );
}
