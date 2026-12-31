import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { render } from '../utils';
import * as client from '../../api/client';
import { QrLabel } from '../../pages/QrLabel';
import { QrNavigator } from '../../pages/QrNavigator';

describe('business QR workflows', () => {
  afterEach(() => { vi.restoreAllMocks(); });

  it('renders an opaque product label and supports printing', async () => {
    vi.spyOn(client.qrApi, 'label').mockResolvedValue({
      kind: 'product', target_id: 4, token: 'opaque-token-value-123456',
      value: '/api/v1/business/qr/scan/opaque-token-value-123456',
      svg: '<svg aria-label="qr"></svg>', label: 'Widget',
    });
    render(<QrLabel kind="product" targetId={4} label="product" />);
    await userEvent.setup().click(screen.getByText('QR product'));
    expect(await screen.findByText('/api/v1/business/qr/scan/opaque-token-value-123456')).toBeTruthy();
    const dialog = screen.getByRole('dialog');
    expect(dialog.parentElement).toBe(document.body);
    expect(dialog).toHaveAttribute('data-qr-label');
    const print = vi.spyOn(window, 'print').mockImplementation(() => {});
    await userEvent.setup().click(screen.getByText('Print label'));
    expect(print).toHaveBeenCalledTimes(1);
  });

  it('accepts the printed scanner path and the same token entered by hand', async () => {
    const token = 'opaque-token-value-123456';
    const resolve = vi.spyOn(client.qrApi, 'resolve').mockResolvedValue({
      kind: 'stock', target_id: 4, label: 'Widget inventory', sku: 'W4', status: null, balance: 0,
    });
    render(<QrNavigator />);
    const user = userEvent.setup();
    const input = screen.getByLabelText('Scan or enter an internal QR token');
    for (const value of ['/api/v1/business/qr/scan/' + token, token]) {
      await user.clear(input);
      await user.type(input, value + '{Enter}');
      expect(await screen.findByRole('status')).toHaveTextContent('0 on hand');
      expect(resolve).toHaveBeenLastCalledWith(token);
    }
    expect(resolve).toHaveBeenCalledTimes(2);
  });

  it('reports an unknown manually entered token', async () => {
    vi.spyOn(client.qrApi, 'resolve').mockRejectedValue(new Error('Unknown QR code'));
    render(<QrNavigator />);
    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText('Opaque token'), 'not-a-real-token');
    await user.click(screen.getByText('Open QR record'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Unknown QR code');
  });
});
