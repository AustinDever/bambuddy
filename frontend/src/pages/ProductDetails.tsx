import { useTranslation } from 'react-i18next';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, productDetailsApi as details, type BusinessProduct } from '../api/client';
import { Button } from '../components/Button';

const field = 'block w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark p-2 text-white';
const panel = 'min-w-0 space-y-3 rounded-lg bg-bambu-dark-tertiary/40 p-4';

function Components({ id }: { id: number }) {
  const { t } = useTranslation('customBusiness');
  const client = useQueryClient();
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [fileId, setFileId] = useState(0);
  const [plate, setPlate] = useState('');
  const [quantity, setQuantity] = useState('1');
  const key = ['product-links', id];
  const links = useQuery({ queryKey: key, queryFn: () => details.links(id) });
  const choices = useQuery({
    queryKey: ['product-choices', id, search, offset],
    queryFn: () => details.choices(id, search, offset),
  });
  const files = choices.data?.slice(0, 50) ?? [];
  const file = files.find(item => item.id === fileId);
  const plates = useQuery({
    queryKey: ['product-plates', id, fileId],
    queryFn: () => api.getLibraryFilePlates(fileId),
    enabled: !!file?.filename.toLowerCase().endsWith('.3mf'),
    retry: false,
  });
  function selectFile(value: number) {
    setFileId(value);
    setPlate('');
  }
  const change = useMutation({
    mutationFn: async (remove: number | null) => {
      if (remove !== null) await details.unlink(id, remove);
      else await details.link(id, { file_id: fileId, plate_index: plate === '' ? null : Number(plate), quantity: Number(quantity) });
    },
    onSuccess: async (_, remove) => {
      if (remove === null) {
        selectFile(0);
        setQuantity('1');
      }
      await client.invalidateQueries({ queryKey: key });
    },
  });
  return (
    <section className={panel}>
      <h3 className="font-semibold text-white">{t('components')}</h3>
      {links.isLoading && <p>{t('loadingLinks')}</p>}
      {links.isError && <p role="alert">{t('linksDenied')}</p>}
      {links.data?.length === 0 && <p>{t('noLinks')}</p>}
      {links.data?.map(link => (
        <div key={link.id} className="flex flex-wrap items-center justify-between gap-2">
          <span className="break-all">{link.quantity} × {link.filename} · {link.plate_index === null ? t('wholeFile') : t('plateNumber', { index: link.plate_index })}</span>
          <Button size="sm" variant="secondary" disabled={change.isPending} onClick={() => change.mutate(link.id)}>{t('unlink')}</Button>
        </div>
      ))}
      <form className="space-y-2" onSubmit={event => {
        event.preventDefault();
        if (file && !change.isPending) change.mutate(null);
      }}>
        <fieldset className="min-w-0 space-y-2" disabled={change.isPending}>
          <label className="block">{t('searchLibrary')}
            <input className={field} type="search" maxLength={255} value={search}
              onChange={e => { setSearch(e.target.value); setOffset(0); selectFile(0); }} />
          </label>
          {choices.isError && <p role="alert">{t('choicesFailed')}</p>}
          <label className="block">{t('libraryFile')}
            <select required className={field} value={file?.id ?? ''} onChange={e => selectFile(Number(e.target.value))}>
              <option value="">{choices.isLoading ? t('loading') : files.length ? t('chooseFile') : t('noMatches')}</option>
              {files.map(item => <option key={item.id} value={item.id}>{item.filename} (#{item.id})</option>)}
            </select>
          </label>
          {offset > 0 && <Button type="button" size="sm" variant="secondary" onClick={() => { setOffset(offset - 50); selectFile(0); }}>{t('previousFiles')}</Button>}
          {choices.data?.length === 51 && <Button type="button" size="sm" variant="secondary" onClick={() => { setOffset(offset + 50); selectFile(0); }}>{t('moreFiles')}</Button>}
          {file?.filename.toLowerCase().endsWith('.3mf') && (
            <label className="block">{t('plateLabel')}
              <select className={field} value={plate} onChange={e => setPlate(e.target.value)}>
                <option value="">{t('wholeFile')}</option>
                {plates.data?.plates.map(p => <option key={p.index} value={p.index}>{t('plateNumber', { index: p.index })} {p.name}</option>)}
              </select>
            </label>
          )}
          {plates.isFetching && <p>{t('readingPlates')}</p>}
          {plates.isError && <p role="alert">{t('platesFailed')}</p>}
          <label className="block">{t('quantity')}
            <input className={field} type="number" min={1} max={2147483647} required value={quantity} onChange={e => setQuantity(e.target.value)} />
          </label>
          <Button type="submit" size="sm" disabled={!file || plates.isFetching}>{t('linkFile')}</Button>
        </fieldset>
      </form>
      {change.isError && <p role="alert">{change.error instanceof Error ? change.error.message : t('linkFailed')}</p>}
      <p>{t('unlink')} and link again to change a quantity. Linking never starts a print.</p>
    </section>
  );
}

function FinishedStock({ product }: { product: BusinessProduct }) {
  const { id } = product;
  const { t } = useTranslation('customBusiness');
  const client = useQueryClient();
  const [before, setBefore] = useState<number>();
  const [delta, setDelta] = useState('');
  const [reason, setReason] = useState('');
  const key = ['finished-stock', id];
  const stock = useQuery({
    queryKey: [...key, before ?? null],
    queryFn: () => details.stock(id, before),
    refetchOnWindowFocus: false,
  });
  const adjust = useMutation({
    mutationFn: (revision: number) => details.adjust(id, { expected_revision: revision, delta: Number(delta), reason: reason.trim() }),
    retry: false,
    onSuccess: async () => {
      setDelta('');
      setReason('');
      setBefore(undefined);
      await client.invalidateQueries({ queryKey: key });
    },
  });
  const last = stock.data?.movements.at(-1);
  return (
    <section className={panel}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold text-white">{t('finishedStock')}</h3>
        <Button size="sm" variant="secondary" disabled={stock.isFetching || adjust.isPending}
          onClick={() => { adjust.reset(); void stock.refetch(); }}>{t('refreshStock')}</Button>
      </div>
      {stock.isLoading && <p>{t('loadingStock')}</p>}
      {stock.isError && <p role="alert">{t('stockFailed')}</p>}
      {stock.data && <>
        <p aria-live="polite" className="text-lg text-white">{t('onHand', { units: stock.data.balance })}</p>
        {product.active ? (
          <form className="space-y-2" onSubmit={event => {
            event.preventDefault();
            if (stock.data && !adjust.isPending && !adjust.isError && !stock.isFetching && !stock.isError) {
              adjust.mutate(stock.data.revision);
            }
          }}>
            <label className="block">{t('units')}
              <input className={field} type="number" required min={-stock.data.balance} max={2147483647 - stock.data.balance}
                value={delta} disabled={adjust.isPending} onChange={e => setDelta(e.target.value)} />
            </label>
            <label className="block">{t('reason')}
              <input className={field} required maxLength={255} value={reason} disabled={adjust.isPending} onChange={e => setReason(e.target.value)} />
            </label>
            <Button size="sm" type="submit" disabled={!Number(delta) || !reason.trim() || adjust.isPending || adjust.isError || stock.isFetching || stock.isError}>
              Adjust stock
            </Button>
            {adjust.isError && <p role="alert">{adjust.error instanceof Error ? adjust.error.message : t('adjustFailed')} {t('retryStock')}</p>}
          </form>
        ) : <p>{t('archivedStock')}</p>}
        <h4 className="font-semibold text-white">{t('history')}</h4>
        {!last && <p>{t('noMovements')}</p>}
        <ol className="space-y-2">
          {stock.data.movements.map(m => (
            <li key={m.revision} className="break-words border-t border-bambu-dark-tertiary pt-2">
              <strong>{m.delta > 0 ? '+' : ''}{m.delta} → {m.balance}</strong> · {m.reason}
              <div className="text-xs">#{m.revision} · {t('timestamp', { date: m.created_at.replace('T', ' ') })} · {m.actor_id === null ? t('authDisabled') : t('userNumber', { id: m.actor_id })}</div>
            </li>
          ))}
        </ol>
        {before && <Button size="sm" variant="secondary" onClick={() => setBefore(undefined)}>{t('latest')}</Button>}
        {last && last.revision > 1 && <Button size="sm" variant="secondary" onClick={() => setBefore(last.revision)}>{t('older')}</Button>}
      </>}
    </section>
  );
}

export function ProductDetails({ product }: { product: BusinessProduct }) {
  return (
    <div className="grid min-w-0 gap-4 text-sm text-bambu-gray-light sm:col-span-3 lg:grid-cols-2">
      <Components id={product.id} />
      <FinishedStock product={product} />
    </div>
  );
}
