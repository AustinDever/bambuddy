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

describe('Business settings', () => {
  it('rejects fractional cents, saves zero and clears an estimate', async () => {
    const user = userEvent.setup();
    mockCatalog([]);
    let costs: Record<string, number | null> = {
      labor_hour_cents: 2050, wear_hour_cents: null, packaging_order_cents: null,
    };
    server.use(
      http.get(`${path}/defaults`, () => HttpResponse.json(costs)),
      http.put(`${path}/defaults`, async ({ request }) => {
        costs = await request.json() as typeof costs;
        return HttpResponse.json(costs);
      }),
    );
    render(<BusinessProductsPage />);
    const toggle = screen.getByRole('button', { name: 'Business settings' });
    await user.click(toggle);
    const labor = await screen.findByLabelText('Labor per hour (USD)');
    expect(labor).toHaveValue('20.50');
    await user.clear(labor);
    await user.type(screen.getByLabelText('Machine wear per print hour (USD)'), '0');
    const packaging = screen.getByLabelText('Packaging per order (USD)');
    await user.type(packaging, '1.005');
    const save = screen.getByRole('button', { name: 'Save' });
    await user.click(save);
    expect(screen.getByRole('alert')).toHaveTextContent('two decimal places');
    expect(costs.labor_hour_cents).toBe(2050);
    await user.clear(packaging);
    await user.type(packaging, '1.05');
    await user.click(save);
    await waitFor(() => expect(toggle).toHaveAttribute('aria-expanded', 'false'));
    expect(costs).toEqual({ labor_hour_cents: null, wear_hour_cents: 0, packaging_order_cents: 105 });
    await user.click(toggle);
    expect(await screen.findByLabelText('Packaging per order (USD)')).toHaveValue('1.05');
  });
});

describe('Product components and stock', () => {
  it('links a plate by its real index, unlinks it and records finished stock', async () => {
    const user = userEvent.setup();
    mockCatalog([sample]);
    const base = path + '/1';
    const link = { id: 12, file_id: 7, filename: 'holder.3mf', quantity: 2, plate_index: 4 };
    let linked = false;
    let saved = false;
    let linkBody: unknown;
    let stockBody: unknown;
    const movement = { revision: 1, balance: 5, delta: 5, reason: 'Opening count', actor_id: 3, created_at: '2026-01-01T00:00:00' };
    server.use(
      http.get(base + '/choices', () => HttpResponse.json([{ id: 7, filename: link.filename }])),
      http.get('/api/v1/library/files/7/plates', () => HttpResponse.json({ plates: [{ index: 4, name: 'Base' }] })),
      http.get(base + '/files', () => HttpResponse.json(linked ? [link] : [])),
      http.post(base + '/files', async ({ request }) => {
        linkBody = await request.json();
        linked = true;
        return HttpResponse.json(link, { status: 201 });
      }),
      http.delete(base + '/files/12', () => {
        linked = false;
        return new HttpResponse(null, { status: 204 });
      }),
      http.get(base + '/stock', () => HttpResponse.json(saved
        ? { balance: 5, revision: 1, movements: [movement] }
        : { balance: 0, revision: 0, movements: [] })),
      http.post(base + '/stock', async ({ request }) => {
        stockBody = await request.json();
        saved = true;
        return HttpResponse.json(movement, { status: 201 });
      }),
    );
    render(<BusinessProductsPage />);
    await user.click(await screen.findByRole('button', { name: 'Files & stock' }));
    await user.selectOptions(screen.getByRole('combobox', { name: /Library file/ }), await screen.findByRole('option', { name: /holder.3mf/ }));
    await user.selectOptions(screen.getByRole('combobox', { name: /^Plate/ }), await screen.findByRole('option', { name: /Plate 4/ }));
    const quantity = screen.getByLabelText('Quantity per product');
    await user.clear(quantity);
    await user.type(quantity, '2');
    await user.click(screen.getByRole('button', { name: 'Link file' }));
    const unlink = await screen.findByRole('button', { name: 'Unlink' });
    expect(linkBody).toEqual({ file_id: 7, plate_index: 4, quantity: 2 });
    await user.click(unlink);
    await waitFor(() => expect(unlink).not.toBeInTheDocument());
    await user.type(screen.getByLabelText(/Units to add/), '5');
    await user.type(screen.getByLabelText('Reason'), 'Opening count');
    await user.click(screen.getByRole('button', { name: 'Adjust stock' }));
    expect(await screen.findByText('5 on hand')).toBeInTheDocument();
    expect(stockBody).toEqual({ delta: 5, expected_revision: 0, reason: 'Opening count' });
    expect(screen.getByText(/User #3/)).toBeInTheDocument();
  });
});

it('previews and saves product costs without changing the listing price', async () => {
  const user = userEvent.setup();
  const items = mockCatalog([sample]);
  let saved: unknown = null;
  server.use(
    http.get(path + '/defaults', () => HttpResponse.json({
      wear_hour_cents: 50, labor_hour_cents: 1800, packaging_order_cents: 100,
    })),
    http.get(path + '/1/estimate', () => HttpResponse.json(null)),
    http.put(path + '/1/estimate', async ({ request }) => {
      const body = await request.json() as { inputs: Record<string, unknown> };
      saved = body.inputs;
      return HttpResponse.json({ revision: 1, inputs: body.inputs });
    }),
  );
  render(<BusinessProductsPage />);
  await user.click(await screen.findByRole('button', { name: 'Profitability' }));
  await user.type(await screen.findByLabelText(/Material including waste/), '100');
  await user.type(screen.getByLabelText(/Blended filament/), '20');
  await user.type(screen.getByLabelText(/Printer time/), '120');
  await user.type(screen.getByLabelText(/Average power/), '100');
  await user.type(screen.getByLabelText(/Electricity per/), '0.15');
  await user.type(screen.getByLabelText(/Hands-on time/), '10');
  await user.type(screen.getByLabelText(/Trial item price/), '22');
  expect(screen.getByText('$14.97')).toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: 'Save product costs' }));
  await screen.findByText(/Product costs saved/);
  expect(saved).toMatchObject({ kg_cents: 2000, kwh_mills: 150, wear_hour_cents: null });
  expect(items()[0].price_cents).toBe(2499);
});
