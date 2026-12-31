import { useState } from 'react';
import { qrApi, type BusinessQrLabel } from '../api/client';
import { Button } from '../components/Button';

export function QrLabel({ kind, targetId, label }: { kind: 'product' | 'order' | 'stock'; targetId: number; label: string }) {
  const [data, setData] = useState<BusinessQrLabel | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function open() {
    setPending(true);
    setError(null);
    try {
      setData(await qrApi.label(kind, targetId));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not create QR label');
    } finally {
      setPending(false);
    }
  }

  return <span className="inline-flex flex-col gap-2 align-top">
    <Button size="sm" variant="secondary" onClick={() => void open()} disabled={pending}>
      {pending ? 'Loading QR...' : 'QR ' + label}
    </Button>
    {error && <span role="alert" className="text-xs text-red-400">{error}</span>}
    {data && <div className="fixed inset-0 z-50 overflow-auto bg-black/70 p-4" role="dialog" aria-label={label + ' QR label'}>
      <div className="mx-auto max-w-sm space-y-3 rounded-xl bg-bambu-dark-secondary p-4 text-center text-white print:bg-white print:text-black">
        <h3 className="font-semibold">{data.label}</h3>
        <div className="mx-auto w-64 bg-white p-3" dangerouslySetInnerHTML={{ __html: data.svg }} />
        <p className="break-all font-mono text-xs">{data.value}</p>
        <div className="flex justify-center gap-2 print:hidden">
          <Button size="sm" onClick={() => window.print()}>Print label</Button>
          <Button size="sm" variant="secondary" onClick={() => setData(null)}>Close</Button>
        </div>
      </div>
    </div>}
  </span>;
}
