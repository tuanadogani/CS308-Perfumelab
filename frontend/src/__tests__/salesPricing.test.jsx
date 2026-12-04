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

it('includes unpriced products and filters those awaiting a price', async () => {
  render(<SalesPricing />);
  expect(await screen.findByText('New Perfume')).toBeTruthy();
  expect(screen.getByText('Existing Perfume')).toBeTruthy();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Only awaiting a price' }));
  expect(screen.queryByText('Existing Perfume')).toBeNull();
  expect(screen.getByText('Awaiting price')).toBeTruthy();
});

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

it('previews an existing discount and displays the saved discounted price', async () => {
  setProductPrice.mockResolvedValue({ ...existingProduct, originalPrice: 2000, price: 1600 });
  render(<SalesPricing />);
  const input = await screen.findByRole('spinbutton', { name: 'List price for Existing Perfume' });
  const row = input.closest('tr');
  fireEvent.change(input, { target: { value: '2000' } });
  expect(within(row).getByText(/After discount:/).textContent).toMatch(/1[,.]600/);
  fireEvent.click(within(row).getByRole('button', { name: 'Save price' }));
  expect((await screen.findByRole('status')).textContent).toMatch(/1[,.]600/);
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

it('loads all sales products and sends the price to the protected pricing endpoint', async () => {
  const actual = await vi.importActual('../api/salesApi');
  const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) });
  vi.stubGlobal('fetch', fetch);
  await actual.getSalesProducts();
  await actual.setProductPrice(7, '1250.50');
  expect(fetch.mock.calls[0][0]).toBe('/api/sales/products/');
  expect(fetch.mock.calls[1][0]).toBe('/api/sales/products/7/price/');
  expect(fetch.mock.calls[1][1].method).toBe('PATCH');
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ price: '1250.50' });
});
