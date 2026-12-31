import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { render } from '../utils';
import * as client from '../../api/client';
import { QrLabel } from '../../pages/QrLabel';
import { QrNavigator } from '../../pages/QrNavigator';

describe('business QR workflows', () => {
  it('renders an opaque product label and supports printing', async () => {
    vi.spyOn(client.qrApi, 'label').mockResolvedValue({
      kind: 'product', target_id: 4, token: 'opaque-token-value-123456',
      value: '/api/v1/business/qr/scan/opaque-token-value-123456',
      svg: '<svg aria-label="qr"></svg>', label: 'Widget',
    });
    render(<QrLabel kind="product" targetId={4} label="product" />);
    await userEvent.setup().click(screen.getByText('QR product'));
    expect(await screen.findByText('/api/v1/business/qr/scan/opaque-token-value-123456')).toBeTruthy();
    expect(screen.getByText('Print label')).toBeTruthy();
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
