import { useTranslation } from 'react-i18next';
import { useState, type FormEvent } from 'react';
import { qrApi, type BusinessQrScan } from '../api/client';

export function QrNavigator() {
  const { t } = useTranslation('customBusiness');
  const [token, setToken] = useState('');
  const [result, setResult] = useState<BusinessQrScan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function resolve(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setResult(null);
    setError(null);
    try {
      setResult(await qrApi.resolve(token.trim().replace(/^\/api\/v1\/business\/qr\/scan\//, '')));
    } catch (err) {
      setError(err instanceof Error ? err.message : t('qrUnknown'));
    } finally {
      setPending(false);
    }
  }

  return <form onSubmit={resolve} className="rounded-xl bg-bambu-dark-secondary p-4 space-y-2" aria-label={t('qrNavigation')}>
    <label className="block text-sm text-bambu-gray-light">{t('qrPrompt')}
      <input className="mt-1 w-full rounded-lg border border-bambu-dark-tertiary bg-bambu-dark px-3 py-2 text-white"
        value={token} maxLength={80} onChange={e => setToken(e.target.value)} placeholder={t('qrPlaceholder')} />
    </label>
    <button className="rounded-lg border border-bambu-green px-3 py-2 text-white disabled:opacity-40" disabled={pending || !token.trim()}>
      {pending ? t('qrResolving') : t('qrOpen')}
    </button>
    {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
    {result && <p role="status" className="text-sm text-white">{result.label} · {result.kind} #{result.target_id}
      {result.sku ? ' · ' + result.sku : ''}{result.status ? ' · ' + result.status : ''}{result.balance == null ? '' : ' · ' + t('qrStock', { units: result.balance })}</p>}
  </form>;
}
