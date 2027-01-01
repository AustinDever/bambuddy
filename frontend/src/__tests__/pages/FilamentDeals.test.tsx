import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import customBusiness from '../../i18n/customBusiness';
import { filamentDealsApi } from '../../api/client';
import { FilamentDeals } from '../../pages/FilamentDeals';

const entry = {
  id: 1, store: 'Example', link: 'https://example.invalid/item', brand: 'Sample',
  material: 'PLA', color: 'Black', refill: false, count: 2, grams: 500, price: 2000,
  shipping: null, per_spool: 1000, per_kg: 2000, manual: true, available: true,
  averages: {}, history: [], checked: '2026-12-31T12:00:00Z',
};

async function openBoard(automatic = false, stale = true) {
  const instance = createInstance();
  await instance.init({ lng: 'en', resources: { en: { customBusiness } } });
  const user = userEvent.setup();
  vi.spyOn(filamentDealsApi, 'list').mockResolvedValue({
    items: [entry, { ...entry, id: 2, color: 'Red', count: null, per_kg: null, stale }],
    internal: true, usd: true, configured: automatic, searchable: automatic, provider: automatic ? 'Polymaker US' : null, hours: 12,
  });
  const save = vi.spyOn(filamentDealsApi, 'save').mockResolvedValue({});
  render(<QueryClientProvider client={new QueryClient()}>
    <I18nextProvider i18n={instance}><FilamentDeals /></I18nextProvider>
  </QueryClientProvider>);
  await user.click(screen.getByRole('button', { name: /Filament Deals/ }));
  await screen.findByText(/Sample · PLA · Black/);
  return { user, save };
}

describe('Filament Deals', () => {
  afterEach(() => { cleanup(); vi.restoreAllMocks(); });

  it('offers external site searches without sending keystrokes to a provider', async () => {
    const { user, save } = await openBoard();
    await user.type(screen.getByRole('searchbox'), 'PETG black');
    const link = screen.getByRole('link', { name: /us.store.bambulab.com/ }) as HTMLAnchorElement;
    expect(new URL(link.href).searchParams.get('q')).toBe('site:us.store.bambulab.com PETG black');
    expect(save).not.toHaveBeenCalled();
  });

  it('shows live results independently of tracked offers', async () => {
    const { user, save } = await openBoard(true);
    save.mockResolvedValueOnce([{ ...entry, color: 'Gold' }]);
    await user.type(screen.getByRole('searchbox'), 'PLA');
    await user.click(screen.getByRole('button', { name: 'Search Polymaker US' }));
    expect(await screen.findByText(/Sample · PLA · Gold/)).toBeTruthy();
    expect(save).toHaveBeenCalledWith('/search', 'POST', { term: 'PLA' });
    expect(screen.getByText(/Sample · PLA · Black/)).toBeTruthy();
  });

  it('labels the verified weight in the Business namespace and preserves known grams', async () => {
    const { user } = await openBoard(true, false);
    const row = within(screen.getAllByRole('article').find(el => el.textContent?.includes('Red'))!);
    await user.click(row.getByText('Confirm verified pack details', { selector: 'summary' }));
    const weight = row.getByRole('spinbutton', { name: 'Net grams per spool' }) as HTMLInputElement;
    expect(weight.value).toBe('500');
    expect(weight.readOnly).toBe(true);
  });

  it('requests a provider refresh without submitting prices or store URLs', async () => {
    const { user, save } = await openBoard(true);
    expect(screen.getByText(/Automatic source · Polymaker US/)).toBeTruthy();
    await user.click(screen.getByRole('checkbox', { name: 'Needs pack review' }));
    expect(screen.queryByText(/Sample · PLA · Black/)).toBeNull();
    expect(screen.getByText(/Sample · PLA · Red/)).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Refresh feed' }));
    expect(save).toHaveBeenCalledWith('/refresh', 'POST', {});
  });

  it('flags incomplete offers, filters and previews savings without writes', async () => {
    const { user, save } = await openBoard();
    expect(screen.getByText(/Unverified pack size/)).toBeTruthy();
    await user.selectOptions(screen.getByRole('combobox', { name: /Color/ }), 'Black');
    const row = within(screen.getByRole('article'));
    expect(row.getByText(/Shipping unknown/)).toBeTruthy();
    await user.click(row.getByText('Estimate material savings'));
    await user.type(row.getByLabelText('Current USD/kg'), '25');
    await user.type(row.getByLabelText('Grams per print'), '100');
    await user.clear(row.getByLabelText(/Prints/));
    await user.type(row.getByLabelText(/Prints/), '3');
    expect(row.getByText(/\$0.50 per print · \$1.50 per batch/)).toBeTruthy();
    expect(save).not.toHaveBeenCalled();
  });

  it('requires confirmation and sends actual landed cents and individual units', async () => {
    const { user, save } = await openBoard();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    await user.click(screen.getByText('Record filament already received'));
    await user.type(screen.getByLabelText('Units received'), '2');
    await user.type(screen.getByLabelText('Actual landed total (USD)'), '25.79');
    await user.click(screen.getByText('Review addition'));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(save).not.toHaveBeenCalled();
    await user.click(screen.getByText('Review addition'));
    expect(save).toHaveBeenCalledWith('/1/receive', 'POST', {
      key: expect.any(String), quantity: 2, total_cents: 2579, confirmed: true,
    });
  });
});
