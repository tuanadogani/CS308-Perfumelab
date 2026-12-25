// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ProductDialog } from '../pages/admin/ProductManagerDashboard';
import { createProduct, updateProduct } from '../api/productManagerApi';

vi.mock('../api/productManagerApi', () => ({ createProduct: vi.fn(), updateProduct: vi.fn() }));

const product = {
  id: 7, name: 'Test Perfume', brand: 'Maison', model: 'M1', serialNumber: 'SN7',
  description: 'Fresh scent', category: 'edp', gender: 'Unisex', volumeMl: 50, stock: 4,
  warrantyStatus: '2 years', distributor: 'Test supplier', families: [], notes: {}, cost: '600.00',
};
const categories = [{ id: 1, slug: 'edp', name: 'Eau de Parfum' }];
const dialogMethods = Object.fromEntries(['showModal', 'close'].map((name) =>
  [name, Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, name)]));
beforeAll(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true, value() { this.setAttribute('open', ''); },
  });
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true, value() { this.removeAttribute('open'); },
  });
});
afterAll(() => {
  for (const [name, descriptor] of Object.entries(dialogMethods)) {
    if (descriptor) Object.defineProperty(HTMLDialogElement.prototype, name, descriptor);
    else delete HTMLDialogElement.prototype[name];
  }
});
beforeEach(() => {
  vi.resetAllMocks();
  createProduct.mockResolvedValue({ id: 8 });
  updateProduct.mockResolvedValue(product);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

function edit(extra = {}) {
  render(<ProductDialog product={{ ...product, ...extra }} categories={categories} onClose={vi.fn()} onSaved={vi.fn()} />);
  return screen.getByRole('spinbutton', { name: 'Unit cost (TL, optional)' });
}

it('submits a custom cost or null on creation while leaving sale pricing to the sales manager', async () => {
  for (const [index, amount] of ['', '350.25'].entries()) {
    render(<ProductDialog product={null} categories={categories} onClose={vi.fn()} onSaved={vi.fn()} />);
    for (const [label, value] of Object.entries({
      Name: 'New perfume', Brand: 'Maison', Model: 'M2', 'Serial number': 'SN8',
      Description: 'Fresh perfume', Warranty: '2 years', Distributor: 'Supplier',
    })) fireEvent.change(screen.getByLabelText(label), { target: { value } });
    fireEvent.change(screen.getByRole('spinbutton', { name: 'Unit cost (TL, optional)' }), { target: { value: amount } });
    fireEvent.click(screen.getByRole('button', { name: 'Add product' }));
    await waitFor(() => expect(createProduct).toHaveBeenCalledTimes(index + 1));
    expect(createProduct.mock.calls[index][0].cost).toBe(amount || null);
    expect(createProduct.mock.calls[index][0]).not.toHaveProperty('price');
    cleanup();
  }
});

it('loads saved cost, updates it and clears it back to the automatic default', async () => {
  const cost = edit();
  expect(cost.value).toBe('600.00');
  fireEvent.change(cost, { target: { value: '700.25' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(updateProduct).toHaveBeenCalledWith(7, { cost: '700.25' }));
  cleanup();
  const next = edit();
  fireEvent.change(next, { target: { value: '' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(updateProduct).toHaveBeenCalledWith(7, { cost: null }));
});

it('rejects invalid amounts, accepts zero and omits unchanged cost from unrelated edits', async () => {
  const cost = edit();
  for (const value of ['-1', '1.001', '100000000']) {
    fireEvent.change(cost, { target: { value } });
    fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(cost.getAttribute('aria-invalid')).toBe('true');
    expect(updateProduct).not.toHaveBeenCalled();
  }
  fireEvent.change(cost, { target: { value: '0' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(updateProduct).toHaveBeenCalledWith(7, { cost: '0' }));
  cleanup();
  edit();
  fireEvent.change(screen.getByLabelText('Distributor'), { target: { value: 'New supplier' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(updateProduct).toHaveBeenCalledWith(7, { distributor: 'New supplier' }));
});
