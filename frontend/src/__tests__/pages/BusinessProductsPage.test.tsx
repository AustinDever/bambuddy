import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { render } from '../utils';
import { server } from '../mocks/server';
import { BusinessProductsPage } from '../../pages/BusinessProductsPage';
import { parsePriceCents } from '../../utils/businessPrice';
import type { BusinessProduct, BusinessProductInput } from '../../api/client';

const path = '/api/v1/business/products';
const sample: BusinessProduct = {
  id: 1, sku: 'SOCKET-001', name: 'Socket holder', description: 'Packout insert',
  price_cents: 2499, active: true, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
};

function mockCatalog(initial: BusinessProduct[]) {
  let items = [...initial];
  server.use(
    http.get(path, ({ request }) => {
      const params = new URL(request.url).searchParams;
      const search = (params.get('search') ?? '').toLowerCase();
      const filtered = items.filter(item =>
        (item.active || params.get('include_archived') === 'true') &&
        [item.name, item.sku, item.description ?? ''].some(value => value.toLowerCase().includes(search))
      );
      const offset = Number(params.get('offset') ?? 0);
      const limit = Number(params.get('limit') ?? 25);
      return HttpResponse.json(filtered.slice(offset, offset + limit));
    }),
    http.post(path, async ({ request }) => {
      const data = await request.json() as BusinessProductInput;
      const product = { ...sample, ...data, id: items.length + 1, sku: data.sku.toUpperCase() };
      items = [...items, product];
      return HttpResponse.json(product, { status: 201 });
    }),
    http.put(`${path}/:id`, async ({ request, params }) => {
      const data = await request.json() as BusinessProductInput;
      const id = Number(params.id);
      items = items.map(item => item.id === id ? { ...item, ...data } : item);
      return HttpResponse.json(items.find(item => item.id === id));
    }),
  );
  return () => items;
}

describe('Product catalog', () => {
  it('preserves blank prices, zero, and exact cents', () => {
    expect(parsePriceCents('')).toBeNull();
    expect(parsePriceCents('0')).toBe(0);
    expect(parsePriceCents('24.99')).toBe(2499);
    expect(parsePriceCents('.05')).toBe(5);
    expect(parsePriceCents('-1')).toBeUndefined();
    expect(parsePriceCents('1.001')).toBeUndefined();
    expect(parsePriceCents('21474836.48')).toBeUndefined();
  });

  it('creates a product and searches by SKU', async () => {
    const user = userEvent.setup();
    const getItems = mockCatalog([sample]);
    render(<BusinessProductsPage />);
    expect(await screen.findByText('Socket holder')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Add product' }));
    const form = screen.getByRole('form', { name: 'Add product' });
    await user.type(within(form).getByLabelText('SKU'), 'WRENCH-001');
    await user.type(within(form).getByLabelText('Name'), 'Wrench holder');
    await user.type(within(form).getByLabelText('Selling price (USD)'), '19.95');
    await user.click(within(form).getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Wrench holder')).toBeInTheDocument();
    expect(getItems()[1].price_cents).toBe(1995);
    await user.type(screen.getByRole('textbox', { name: 'Search by product name, SKU or description' }), 'WRENCH');
    await waitFor(() => expect(screen.queryByText('Socket holder')).not.toBeInTheDocument());
    expect(await screen.findByText('Wrench holder')).toBeInTheDocument();
  });

  it('edits and archives products, then reactivates them', async () => {
    const user = userEvent.setup();
    const getItems = mockCatalog([sample]);
    render(<BusinessProductsPage />);
    await screen.findByText('Socket holder');
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    const form = screen.getByRole('form', { name: 'Edit product' });
    await user.clear(within(form).getByLabelText('Name'));
    await user.type(within(form).getByLabelText('Name'), 'Metric socket holder');
    await user.click(within(form).getByRole('button', { name: 'Save' }));
    await screen.findByText('Metric socket holder');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Archive' })).toBeEnabled());
    await user.click(screen.getByRole('button', { name: 'Archive' }));
    await screen.findByText('No products found.');
    expect(getItems()[0].active).toBe(false);
    await user.click(screen.getByLabelText('Include archived'));
    await screen.findByText('Metric socket holder');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Reactivate' })).toBeEnabled());
    await user.click(screen.getByRole('button', { name: 'Reactivate' }));
    await waitFor(() => expect(getItems()[0].active).toBe(true));
    await screen.findByRole('button', { name: 'Archive' });
  });
});
