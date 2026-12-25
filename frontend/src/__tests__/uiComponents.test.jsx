// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { formatPrice } from '../utils/format';
import StockBadge, { LOW_STOCK_LIMIT } from '../components/StockBadge';
import PriceTag, { SaleBadge, isDiscounted } from '../components/PriceTag';
import StarRating from '../components/StarRating';
import { WishlistProvider, useWishlist } from '../context/WishlistContext';

// Unit tests for small shared UI pieces that had no tests yet:
// price formatting, stock badge (Req 3/7), discount price tag (Req 11),
// star rating (Req 5) and the login check of the wishlist (Req 14, Bug #1).

const auth = vi.hoisted(() => ({ user: null }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: auth.user }) }));

afterEach(() => {
  cleanup();
  localStorage.clear();
  auth.user = null;
});

describe('formatPrice', () => {
  it('formats a price in Turkish lira, rounded to whole lira', () => {
    expect(formatPrice(1250)).toBe('₺1,250');
    expect(formatPrice(99.6)).toBe('₺100');
    expect(formatPrice(0)).toBe('₺0');
  });
});

describe('StockBadge (Requirement 3)', () => {
  it('shows "Sold out" when the product has no stock', () => {
    render(<StockBadge stock={0} />);
    expect(screen.getByText('Sold out')).toBeTruthy();
  });

  it('shows how many are left when stock is low, including exactly at the limit', () => {
    render(<StockBadge stock={LOW_STOCK_LIMIT} />);
    expect(screen.getByText(`Only ${LOW_STOCK_LIMIT} left`)).toBeTruthy();
  });

  it('shows nothing when there is plenty of stock', () => {
    const { container } = render(<StockBadge stock={LOW_STOCK_LIMIT + 1} />);
    expect(container.textContent).toBe('');
  });
});

describe('PriceTag and SaleBadge (Requirement 11)', () => {
  const discounted = { price: 800, originalPrice: 1000, discountRate: 20 };
  const regular = { price: 1000, originalPrice: 1000, discountRate: 0 };

  it('isDiscounted is true only when there is a rate and the price really went down', () => {
    expect(isDiscounted(discounted)).toBe(true);
    expect(isDiscounted(regular)).toBe(false);
    expect(isDiscounted({ price: 1000, originalPrice: 1000, discountRate: 20 })).toBe(false);
    expect(isDiscounted(undefined)).toBe(false);
  });

  it('strikes through the old price next to the sale price for a discounted product', () => {
    const { container } = render(<PriceTag product={discounted} />);
    expect(container.querySelector('s.price-tag__old').textContent).toContain('₺1,000');
    expect(container.querySelector('.price').textContent).toContain('₺800');
  });

  it('shows the discount rate badge, and no badge without a discount', () => {
    render(<SaleBadge product={{ ...discounted, discountRate: 12.5, price: 875 }} />);
    expect(screen.getByText('12.5% off')).toBeTruthy();
    cleanup();
    const { container } = render(<SaleBadge product={regular} />);
    expect(container.textContent).toBe('');
  });
});

describe('StarRating (Requirement 5)', () => {
  it('fills as many stars as the rating and is not clickable in read-only mode', () => {
    const onRate = vi.fn();
    const { container } = render(<StarRating rating={3} readonly onRate={onRate} />);
    expect(container.querySelectorAll('.star--filled')).toHaveLength(3);
    expect(container.querySelectorAll('.star--empty')).toHaveLength(2);
    expect(screen.queryAllByRole('button')).toHaveLength(0);
    fireEvent.click(screen.getByLabelText('5 stars'));
    expect(onRate).not.toHaveBeenCalled();
  });

  it('sends the chosen score on click and with the keyboard', () => {
    const onRate = vi.fn();
    render(<StarRating rating={0} onRate={onRate} />);
    fireEvent.click(screen.getByRole('button', { name: '4 stars' }));
    fireEvent.keyDown(screen.getByRole('button', { name: '2 stars' }), { key: 'Enter' });
    expect(onRate.mock.calls).toEqual([[4], [2]]);
  });
});

describe('Wishlist login check (Requirement 14, Bug #1)', () => {
  it('rejects a guest and does not save anything in the browser', async () => {
    const { result } = renderHook(() => useWishlist(), { wrapper: WishlistProvider });
    await waitFor(() => expect(result.current.loading).toBe(false));

    let error;
    await act(async () => {
      try { await result.current.toggle({ id: 7, name: 'Sauvage', notes: {} }); } catch (e) { error = e; }
    });

    expect(error?.message).toBe('Please log in to add items to your wishlist');
    expect(result.current.items).toEqual([]);
    expect(result.current.isWishlisted(7)).toBe(false);
    expect(localStorage.length).toBe(0);
  });
});
