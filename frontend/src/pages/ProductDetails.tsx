import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, productDetailsApi as details, type BusinessProduct } from '../api/client';
import { Button } from '../components/Button';

const field = 'block w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark p-2 text-white';
const panel = 'min-w-0 space-y-3 rounded-lg bg-bambu-dark-tertiary/40 p-4';

function Components({ id }: { id: number }) {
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
      <h3 className="font-semibold text-white">Components per product</h3>
      {links.isLoading && <p>Loading links…</p>}
      {links.isError && <p role="alert">Unable to read linked files. Check library access.</p>}
      {links.data?.length === 0 && <p>No files linked yet.</p>}
      {links.data?.map(link => (
        <div key={link.id} className="flex flex-wrap items-center justify-between gap-2">
          <span className="break-all">{link.quantity} × {link.filename} · {link.plate_index === null ? 'Whole file' : 'Plate ' + link.plate_index}</span>
          <Button size="sm" variant="secondary" disabled={change.isPending} onClick={() => change.mutate(link.id)}>Unlink</Button>
        </div>
      ))}
      <form className="space-y-2" onSubmit={event => {
        event.preventDefault();
        if (file && !change.isPending) change.mutate(null);
      }}>
        <fieldset className="min-w-0 space-y-2" disabled={change.isPending}>
          <label className="block">Search library
            <input className={field} type="search" maxLength={255} value={search}
              onChange={e => { setSearch(e.target.value); setOffset(0); selectFile(0); }} />
          </label>
          {choices.isError && <p role="alert">Could not load library files.</p>}
          <label className="block">Library file
            <select required className={field} value={file?.id ?? ''} onChange={e => selectFile(Number(e.target.value))}>
              <option value="">{choices.isLoading ? 'Loading…' : files.length ? 'Choose a file' : 'No matches'}</option>
              {files.map(item => <option key={item.id} value={item.id}>{item.filename} (#{item.id})</option>)}
            </select>
          </label>
          {offset > 0 && <Button type="button" size="sm" variant="secondary" onClick={() => { setOffset(offset - 50); selectFile(0); }}>Previous files</Button>}
          {choices.data?.length === 51 && <Button type="button" size="sm" variant="secondary" onClick={() => { setOffset(offset + 50); selectFile(0); }}>More files</Button>}
          {file?.filename.toLowerCase().endsWith('.3mf') && (
            <label className="block">Plate
              <select className={field} value={plate} onChange={e => setPlate(e.target.value)}>
                <option value="">Whole file</option>
                {plates.data?.plates.map(p => <option key={p.index} value={p.index}>Plate {p.index} {p.name}</option>)}
              </select>
            </label>
          )}
          {plates.isFetching && <p>Reading plates…</p>}
          {plates.isError && <p role="alert">Cannot read plates. You can still link the whole file.</p>}
          <label className="block">Quantity per product
            <input className={field} type="number" min={1} max={2147483647} required value={quantity} onChange={e => setQuantity(e.target.value)} />
          </label>
          <Button type="submit" size="sm" disabled={!file || plates.isFetching}>Link file</Button>
        </fieldset>
      </form>
      {change.isError && <p role="alert">{change.error instanceof Error ? change.error.message : 'Could not update links.'}</p>}
      <p>Unlink and link again to change a quantity. Linking never starts a print.</p>
    </section>
  );
}

function FinishedStock({ product }: { product: BusinessProduct }) {
  const { id } = product;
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
        <h3 className="font-semibold text-white">Finished stock</h3>
        <Button size="sm" variant="secondary" disabled={stock.isFetching || adjust.isPending}
          onClick={() => { adjust.reset(); void stock.refetch(); }}>Refresh stock</Button>
      </div>
      {stock.isLoading && <p>Loading stock…</p>}
      {stock.isError && <p role="alert">Cannot load stock. Refresh to try again.</p>}
      {stock.data && <>
        <p aria-live="polite" className="text-lg text-white">{stock.data.balance} on hand</p>
        {product.active ? (
          <form className="space-y-2" onSubmit={event => {
            event.preventDefault();
            if (stock.data && !adjust.isPending && !adjust.isError && !stock.isFetching && !stock.isError) {
              adjust.mutate(stock.data.revision);
            }
          }}>
            <label className="block">Units to add (+) or remove (−)
              <input className={field} type="number" required min={-stock.data.balance} max={2147483647 - stock.data.balance}
                value={delta} disabled={adjust.isPending} onChange={e => setDelta(e.target.value)} />
            </label>
            <label className="block">Reason
              <input className={field} required maxLength={255} value={reason} disabled={adjust.isPending} onChange={e => setReason(e.target.value)} />
            </label>
            <Button size="sm" type="submit" disabled={!Number(delta) || !reason.trim() || adjust.isPending || adjust.isError || stock.isFetching || stock.isError}>
              Adjust stock
            </Button>
            {adjust.isError && <p role="alert">{adjust.error instanceof Error ? adjust.error.message : 'Could not confirm adjustment.'} Refresh stock and check history before retrying.</p>}
          </form>
        ) : <p>Reactivate this product to adjust stock.</p>}
        <h4 className="font-semibold text-white">Movement history</h4>
        {!last && <p>No movements recorded.</p>}
        <ol className="space-y-2">
          {stock.data.movements.map(m => (
            <li key={m.revision} className="break-words border-t border-bambu-dark-tertiary pt-2">
              <strong>{m.delta > 0 ? '+' : ''}{m.delta} → {m.balance}</strong> · {m.reason}
              <div className="text-xs">#{m.revision} · {m.created_at.replace('T', ' ')} UTC · {m.actor_id === null ? 'Auth disabled' : 'User #' + m.actor_id}</div>
            </li>
          ))}
        </ol>
        {before && <Button size="sm" variant="secondary" onClick={() => setBefore(undefined)}>Latest movements</Button>}
        {last && last.revision > 1 && <Button size="sm" variant="secondary" onClick={() => setBefore(last.revision)}>Older movements</Button>}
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
