// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import SalesPricing from '../pages/admin/SalesPricing';
import { getSalesProducts, setProductPrice } from '../api/salesApi';

vi.mock('../api/salesApi', () => ({ getSalesProducts: vi.fn(), setProductPrice: vi.fn() }));

const newProduct = { id: 1, name: 'New Perfume', brand: 'Maison', stock: 5, volumeMl: 100, originalPrice: 0, price: 0, discountRate: 0 };
const existingProduct = { ...newProduct, id: 2, name: 'Existing Perfume', originalPrice: 1000, price: 800, discountRate: 20 };
beforeEach(() => {
  vi.resetAllMocks();
  getSalesProducts.mockResolvedValue([newProduct, existingProduct]);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });


it('saves a new price and replaces the displayed values with the server response', async () => {
  setProductPrice.mockResolvedValue({ ...newProduct, originalPrice: 1250.5, price: 1250.5 });
  render(<SalesPricing />);
  const input = await screen.findByRole('spinbutton', { name: 'List price for New Perfume' });
  const row = input.closest('tr');
  fireEvent.change(input, { target: { value: '1250.50' } });
  fireEvent.click(within(row).getByRole('button', { name: 'Save price' }));
  await waitFor(() => expect(setProductPrice).toHaveBeenCalledWith(1, '1250.50'));
  expect((await screen.findByRole('status')).textContent).toContain('New Perfume');
  expect(within(row).queryByText('Awaiting price')).toBeNull();
  expect(input.value).toBe('');
});


it('prevents invalid prices and keeps the input when the server rejects a save', async () => {
  setProductPrice.mockRejectedValue(new Error('Price update rejected.'));
  render(<SalesPricing />);
  const input = await screen.findByRole('spinbutton', { name: 'List price for New Perfume' });
  const row = input.closest('tr');
  const button = within(row).getByRole('button', { name: 'Save price' });
  for (const price of ['0', '-1', '1.001', '100000000']) {
    fireEvent.change(input, { target: { value: price } });
    expect(button.disabled).toBe(true);
  }
  expect(setProductPrice).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: '100' } });
  fireEvent.click(button);
  expect((await screen.findByRole('alert')).textContent).toBe('Price update rejected.');
  expect(input.value).toBe('100');
  expect(within(row).getByText('Awaiting price')).toBeTruthy();
  expect(button.disabled).toBe(false);
});
