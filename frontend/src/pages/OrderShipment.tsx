import { useTranslation } from 'react-i18next';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { getAuthToken, shippingApi } from '../api/client';
import { parsePriceCents } from '../utils/businessPrice';

interface Rate { id: string; cents: number; carrier: string; service: string }
interface Shipment {
  source: string; tracking: string; status: string; actual: number; carrier: string; service: string;
  url?: string; has_pdf?: boolean; rate?: Rate;
}
export interface ShippingInfo {
  offer?: {
    destination: Record<string,string>; parcel: Record<string,number>; rates: Rate[];
    enabled: boolean; mode: string; expires: number;
  };
  shipment?: Shipment;
  pending?: { sid: string };
  adjusted_profit: number;
}
type Props = {
  order: ShippingInfo & { id: number; revision: number; customer: string; address: string; freight: number; status: string };
  send: (request: { path: string; method: string; data: unknown }) => void;
};
const field = 'block w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark p-2 text-white';
const button = 'rounded-lg border border-bambu-green px-3 py-2 text-white disabled:opacity-40';
const grid = 'grid gap-3 sm:grid-cols-2 lg:grid-cols-3';
const usd = (n: number) => '$' + (n / 100).toFixed(2);

function download(id: number, error: string) {
  const token = getAuthToken();
  return fetch('/api/v1/business/products/sales/orders/' + id + '/label', {
    cache: 'no-store', headers: token ? { Authorization: 'Bearer ' + token } : {},
  }).then(async response => {
    if (!response.ok || !response.headers.get('Content-Type')?.startsWith('application/octet-stream')) throw Error();
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await response.blob());
    link.download = 'order-' + id + '.pdf';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  }).catch(() => window.alert(error));
}

function postageFile(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(',')[1]);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function Prepare({ order, send }: Props) {
  const { t } = useTranslation('customBusiness');
  const settings = useQuery({ queryKey: ['business-shipping-templates'], queryFn: shippingApi.settings });
  const [template, setTemplate] = useState('');
  const selected = settings.data?.templates.find(t => t.id === Number(template));
  if (!settings.data?.configured) return <p>{t('fulfillEasyPostRequiresAdministratorSigninAnd')}</p>;
  return <details>
    <summary className="cursor-pointer">{t('fulfillRequestNewEasyPostRates')}</summary>
    <p>{t('fulfillThisSendsTheUSRecipient')}</p>
    <form className={grid} onSubmit={e => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const destination = Object.fromEntries(['name','street1','street2','city','state','zip'].map(k => [k, f.get(k)]));
      const parcel = Object.fromEntries(['length','width','height','weight'].map(k => [k, Math.round(Number(f.get(k)) * 100)]));
      send({ method: 'POST', path: 'orders/' + order.id + '/rates', data: {
        revision: order.revision, destination: { ...destination, residential: f.has('residential') }, parcel,
      } });
    }}>
      {Object.entries({ name: t('fulfillRecipient'), street1: t('fulfillStreet'), street2: t('fulfillUnitOptional'), city: t('fulfillCity'), state: t('fulfillStateOH'), zip: t('fulfillZIP') }).map(([k,label]) =>
        <label key={k}>{label}<input name={k} className={field} required={k !== 'street2'} defaultValue={k === 'name' ? order.customer : ''}
          pattern={k === 'state' ? '[A-Z]{2}' : undefined} /></label>)}
      <label><input type="checkbox" name="residential" defaultChecked /> {t('fulfillResidential')}</label>
      <label>{t('fulfillParcelTemplate')}<select className={field} value={template} onChange={e => setTemplate(e.target.value)}>
        <option value="">{t('fulfillCustom')}</option>{settings.data.templates.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
      </select></label>
      {(['length','width','height','weight'] as const).map(k =>
        <label key={template + k}>{k} ({k === 'weight' ? 'oz' : 'in'})<input name={k} className={field} required type="number"
          min=".01" max={k === 'weight' ? 2400 : 200} step=".01" defaultValue={selected ? selected[k] / 100 : ''} /></label>)}
      <button className={button}>{t('fulfillGetShipmentRates')}</button>
    </form>
  </details>;
}

export function OrderShipment({ order, send }: Props) {
  const { t } = useTranslation('customBusiness');
  const { id, revision, shipment: s, offer, pending } = order;
  const [open, setOpen] = useState(false);
  const path = 'orders/' + id + '/';
  const refresh = <button className={button} onClick={() => send({ path: path + 'refresh', method: 'POST', data: { revision } })}>{t('fulfillCheckEasyPostStatus')}</button>;
  if (pending) return <div role="alert">{t('fulfillPurchaseUnconfirmed')} {pending.sid}{t('fulfillCheckBeforeBuyingElsewhere')} {refresh}</div>;
  if (!['ready','shipped','completed'].includes(order.status)) return null;
  const address = offer && ['name','street1','street2','city','state','zip'].map(k => offer.destination[k]).filter(Boolean).join(', ');
  return <div className="space-y-3">
    {s && <>
      <p>{s.source} · {s.carrier} {s.service} · {s.tracking} · {s.status}</p>
      <p>{t('fulfillEstimatedPostage')} {usd(order.freight)} {t('fulfillActual')} {usd(s.actual)} {t('fulfillDifference')} {usd(s.actual - order.freight)} {t('fulfillProfitWithPostage')} {usd(order.adjusted_profit)}</p>
      <div className="flex flex-wrap gap-2">
        {s.has_pdf && <button className={button} onClick={() => void download(id, t('fulfillCouldNotDownloadTheLabel'))}>{t('fulfillDownloadLabelPDF')}</button>}
        {s.url && <a className={button} href={s.url} target="_blank" rel="noreferrer">{t('fulfillOpenEasyPostLabel')}</a>}
        {s.source === 'EasyPost' && refresh}
      </div>
    </>}
    {s?.source !== 'EasyPost' && <>
      <button className={button} aria-expanded={open} onClick={() => setOpen(!open)}>{s ? t('fulfillEditTrackingOrLabel') : t('fulfillShippingLabels')}</button>
      {open && <div className="space-y-3">
        <p className="whitespace-pre-line">{order.customer} · {order.address || t('fulfillNoSavedShippingAddress')}</p>
        <form key={revision} className={grid} onSubmit={async e => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          const file = form.get('pdf');
          form.delete('pdf');
          const actual = parsePriceCents(String(form.get('actual')));
          if (actual == null) return window.alert(t('fulfillCheckThePostageAmount'));
          if (file instanceof File && file.size > 2097152) return window.alert(t('fulfillPDFLimitIsMiB'));
          try {
            const pdf = file instanceof File && file.size ? await postageFile(file) : null;
            send({ path: path + 'shipment', method: 'PUT', data: { ...Object.fromEntries(form), revision, actual, pdf } });
          } catch { window.alert(t('fulfillCouldNotReadPDF')); }
        }}>
          <label>{t('fulfillLabelSource')}<select name="source" className={field} defaultValue={s?.source}>
            {['Etsy','eBay','Pirate Ship','Other'].map(v => <option key={v}>{v}</option>)}</select></label>
          <label>{t('fulfillCarrier')}<input name="carrier" required className={field} defaultValue={s?.carrier} maxLength={80} /></label>
          <label>{t('fulfillService')}<input name="service" className={field} defaultValue={s?.service} maxLength={100} /></label>
          <label>{t('fulfillTrackingNumber')}<input name="tracking" className={field} required defaultValue={s?.tracking} maxLength={100} /></label>
          <label>{t('fulfillDeliveryStatus')}<select name="status" className={field} defaultValue={s?.status}>
            {['Label created','In transit','Delivered','Exception','Returned'].map(v => <option key={v}>{v}</option>)}</select></label>
          <label>{t('fulfillActualPostage')}<input name="actual" required className={field} type="number" step=".01" min="0" defaultValue={s ? s.actual / 100 : ''} /></label>
          <label>{t('fulfillOptionalLabelPDFMiB')}<input className={field} type="file" name="pdf" accept="application/pdf" /></label>
          <button className={button}>{t('fulfillSaveExternalShipment')}</button>
        </form>
        {!s && order.status === 'ready' && <>
          <Prepare order={order} send={send} />
          {offer && <div className="space-y-2">
            <p>{t('fulfillSaved')} {offer.mode} {t('fulfillQuote')} {address} · {offer.parcel.length / 100} × {offer.parcel.width / 100} × {offer.parcel.height / 100} {t('fulfillIn')} {offer.parcel.weight / 100} {t('fulfillOz')}</p>
            <p>{t('fulfillExpires')} {new Date(offer.expires * 1000).toLocaleTimeString()}{t('fulfillPurchasesRequireProductionRatesAnd')}</p>
            {offer.rates.map(r => <div key={r.id}>{r.carrier} {r.service} · {usd(r.cents)}{' '}
              {offer.mode === 'production' && offer.enabled && <button className={button} onClick={() => {
                if (window.confirm(t('fulfillConfirmation', { price: usd(r.cents), carrier: r.carrier, service: r.service, address }))) {
                  send({ path: path + 'buy', method: 'POST', data: { revision, rate_id: r.id, confirmed_cents: r.cents, confirmation: 'BUY POSTAGE' } });
                }
              }}>{t('fulfillBuyLabel')}</button>}</div>)}
          </div>}
        </>}
      </div>}
    </>}
  </div>;
}
