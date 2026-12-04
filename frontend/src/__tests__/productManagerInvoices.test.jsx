// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import ProductManagerInvoices from '../pages/admin/ProductManagerInvoices';
import { getManagedInvoices, getManagedInvoicePdf } from '../api/productManagerApi';

vi.mock('../api/productManagerApi', () => ({
  getManagedInvoices: vi.fn(), getManagedInvoicePdf: vi.fn(),
}));

const invoice = {
  id: 7, number: 'INV-0000007', orderId: 12, issuedAt: '2026-12-04T10:00:00Z',
  status: 'processing', total: 2500, shippingAddress: 'Moda, Istanbul',
  customer: { name: 'Ada Customer', email: 'ada@example.com' },
  items: [{ id: 1, brand: 'Test Brand', productName: 'Test Perfume', quantity: 2, unitPrice: 1250, lineTotal: 2500 }],
};

beforeEach(() => { vi.resetAllMocks(); getManagedInvoices.mockResolvedValue([invoice]); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it('shows invoices, expands delivery details and filters by customer', async () => {
  render(<ProductManagerInvoices />);
  fireEvent.click(await screen.findByRole('button', { name: 'Details for INV-0000007' }));
  expect(screen.getByText('Moda, Istanbul')).toBeTruthy();
  expect(screen.getByText('Test Brand Test Perfume')).toBeTruthy();
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'nobody' } });
  expect(screen.getByText('No invoices found.')).toBeTruthy();
  fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'ada@example.com' } });
  expect(screen.getByRole('button', { name: 'Details for INV-0000007' })).toBeTruthy();
});

it('recovers from a failed invoice request when refreshed', async () => {
  getManagedInvoices.mockRejectedValueOnce(new Error('Could not load invoices.'));
  render(<ProductManagerInvoices />);
  expect((await screen.findByRole('alert')).textContent).toBe('Could not load invoices.');
  fireEvent.click(screen.getByRole('button', { name: 'Refresh invoices' }));
  expect(await screen.findByRole('button', { name: 'Details for INV-0000007' })).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('opens the authenticated PDF response in the reserved tab', async () => {
  const win = { location: {}, close: vi.fn() };
  vi.spyOn(window, 'open').mockReturnValue(win);
  const createObjectURL = vi.fn(() => 'blob:invoice');
  vi.stubGlobal('URL', { createObjectURL, revokeObjectURL: vi.fn() });
  const blob = new Blob(['%PDF'], { type: 'application/pdf' });
  getManagedInvoicePdf.mockResolvedValue(blob);
  render(<ProductManagerInvoices />);
  fireEvent.click(await screen.findByRole('button', { name: 'View PDF' }));
  await waitFor(() => expect(win.location.href).toBe('blob:invoice'));
  expect(getManagedInvoicePdf).toHaveBeenCalledWith(7, false);
  expect(createObjectURL).toHaveBeenCalledWith(blob);
});

it('closes the reserved tab and reports a PDF download failure', async () => {
  const win = { close: vi.fn() };
  vi.spyOn(window, 'open').mockReturnValue(win);
  getManagedInvoicePdf.mockRejectedValue(new Error('Could not download the file'));
  render(<ProductManagerInvoices />);
  fireEvent.click(await screen.findByRole('button', { name: 'View PDF' }));
  expect((await screen.findByRole('alert')).textContent).toBe('Could not download the file');
  expect(win.close).toHaveBeenCalled();
  expect(screen.getByRole('button', { name: 'View PDF' }).disabled).toBe(false);
});
