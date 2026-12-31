import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { server } from '../mocks/server';
import { render } from '../utils';
import { OrderShipment } from '../../pages/OrderShipment';

const order = { id: 22, status: 'ready', customer: 'Shop', address: 'Ohio', revision: 3, adjusted_profit: 1020, freight: 700 };

describe('Order shipping', () => {
  it('saves external postage in cents without buying', async () => {
    server.use(http.get('/api/v1/business/products/shipping/templates', () =>
      HttpResponse.json({ configured: false, templates: [] })));
    const user = userEvent.setup();
    const send = vi.fn();
    render(<OrderShipment order={order} send={send} />);
    await user.click(screen.getByText('Shipping & labels'));
    await user.selectOptions(screen.getByLabelText(/Label source/), 'Pirate Ship');
    await user.type(screen.getByLabelText('Carrier'), 'USPS');
    await user.type(screen.getByLabelText('Tracking number'), 'TRACK');
    await user.type(screen.getByLabelText(/Actual postage/), '5.02');
    await user.click(screen.getByText('Save external shipment'));
    expect(send).toHaveBeenCalledWith({ method: 'PUT', path: 'orders/22/shipment',
      data: expect.objectContaining({ source: 'Pirate Ship', actual: 502, revision: 3 }) });
  });

  it('only offers a status check for an ambiguous purchase', async () => {
    const send = vi.fn();
    render(<OrderShipment order={{ ...order, pending: { sid: 'shp_1' } }} send={send} />);
    expect(screen.queryByText('Buy label')).toBeNull();
    await userEvent.setup().click(screen.getByText('Check EasyPost status'));
    expect(send).toHaveBeenCalledWith({ method: 'POST', path: 'orders/22/refresh', data: { revision: 3 } });
  });
});
