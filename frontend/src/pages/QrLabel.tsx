import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useState } from 'react';
import { qrApi, type BusinessQrLabel } from '../api/client';
import { Button } from '../components/Button';

export function QrLabel({ kind, targetId, label }: { kind: 'product' | 'order' | 'stock'; targetId: number; label: string }) {
  const { t } = useTranslation('customBusiness');
  const [data, setData] = useState<BusinessQrLabel | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function open() {
    setPending(true);
    setError(null);
    try {
      setData(await qrApi.label(kind, targetId));
    } catch (err) {
      setError(err instanceof Error ? err.message : t('qrFailed'));
    } finally {
      setPending(false);
    }
  }

  return <span className="inline-flex flex-col gap-2 align-top">
    <Button size="sm" variant="secondary" onClick={() => void open()} disabled={pending}>
      {pending ? t('qrLoading') : t('qrButton', { label })}
    </Button>
    {error && <span role="alert" className="text-xs text-red-400">{error}</span>}
    {data && createPortal(<div data-qr-label="" className="fixed inset-0 z-50 overflow-auto bg-black/70 p-4" role="dialog" aria-label={t('qrDialog', { label })}>
      <style>{`@media print {
          body > :not([data-qr-label]) { display: none !important; }
          body > [data-qr-label] { position: static; overflow: visible; background: white; }
          [data-qr-label] svg { width: 100%; height: auto; }
        }`}</style>
      <div className="mx-auto max-w-sm space-y-3 rounded-xl bg-bambu-dark-secondary p-4 text-center text-white print:bg-white print:text-black">
        <h3 className="font-semibold">{data.label}</h3>
        <div className="mx-auto w-64 bg-white p-3" dangerouslySetInnerHTML={{ __html: data.svg }} />
        <p className="break-all font-mono text-xs">{data.value}</p>
        <div className="flex justify-center gap-2 print:hidden">
          <Button size="sm" onClick={() => window.print()}>{t('qrPrint')}</Button>
          <Button size="sm" variant="secondary" onClick={() => setData(null)}>{t('qrClose')}</Button>
        </div>
      </div>
    </div>, document.body)}
  </span>;
}
