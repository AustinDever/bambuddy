import { expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { render } from '../utils';
import { server } from '../mocks/server';
import { ShippingQuotes } from '../../pages/ShippingQuotes';

const path = '/api/v1/business/products/shipping';

it('only copies explicitly selected production quotes and clears stale results', async () => {
  const user = userEvent.setup();
  const apply = vi.fn();
  const parcel = { length: 1200, width: 800, height: 400, weight: 1650 };
  const rate = { carrier: 'USPS', service: 'Ground', days: 3 };
  let sent: unknown;
  server.use(
    http.get(path + '/templates', () => HttpResponse.json({
      configured: true, templates: [{ id: 1, name: 'Small box', ...parcel }],
    })),
    http.post(path + '/quotes', async ({ request }) => {
      sent = await request.json();
      return HttpResponse.json([
        { ...rate, cents: 402, mode: 'test' }, { ...rate, cents: 509, mode: 'production' },
      ]);
    }),
  );
  render(<ShippingQuotes disabled={false} apply={apply} />);
  await user.click(await screen.findByRole('button', { name: 'Small box' }));
  await user.type(screen.getByLabelText('Destination street'), '1 Example St');
  await user.type(screen.getByLabelText('City'), 'Cleveland');
  await user.type(screen.getByLabelText(/State \(two/), 'oh');
  await user.type(screen.getByLabelText('ZIP code'), '44101');
  expect(sent).toBeUndefined();
  await user.click(screen.getByRole('button', { name: 'Get EasyPost rates' }));
  await screen.findByText('Test only');
  expect(sent).toMatchObject({ parcel, destination: { state: 'OH' } });
  expect(apply).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Use for freight' }));
  expect(apply).toHaveBeenCalledWith(509);
  await user.clear(screen.getByLabelText(/Packed weight/));
  expect(screen.queryByText('Test only')).toBeNull();
  expect(screen.queryByText('Use for freight')).toBeNull();
});
