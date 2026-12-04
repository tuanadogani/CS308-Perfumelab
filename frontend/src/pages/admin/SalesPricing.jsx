import { useEffect, useState } from 'react';
import { getSalesProducts, setProductPrice } from '../../api/salesApi';
import { formatPrice } from '../../utils/format';

export default function SalesPricing() {
  const [products, setProducts] = useState(null);
  const [query, setQuery] = useState('');
  const [unpricedOnly, setUnpricedOnly] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const load = () => {
    setError('');
    return getSalesProducts().then(setProducts).catch((e) => setError(e.message));
  };
  useEffect(() => { load(); }, []);

  const term = query.trim().toLowerCase();
  const shown = (products ?? []).filter((p) =>
    (!unpricedOnly || p.originalPrice === 0) &&
    (!term || `${p.name} ${p.brand}`.toLowerCase().includes(term)));

  const saved = (product) => {
    setProducts((list) => list.map((p) => p.id === product.id ? product : p));
    setNotice(`${product.name}: list price saved as ${formatPrice(product.originalPrice)}. Current price: ${formatPrice(product.price)}.`);
  };

  return (
    <section aria-label="Product pricing">
      <h3>Set product prices</h3>
      <p className="muted small">Set a list price for new products or update existing prices. Any active discount stays applied.</p>
      <div className="toolbar">
        <input className="search" type="search" aria-label="Search products to price"
          placeholder="Search products or brands" value={query} onChange={(e) => setQuery(e.target.value)} />
        <label className="check">
          <input type="checkbox" checked={unpricedOnly} onChange={(e) => setUnpricedOnly(e.target.checked)} />
          Only awaiting a price
        </label>
        <button className="link-btn" onClick={load}>Refresh products</button>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {notice && <p className="form-success" role="status">{notice}</p>}
      {!products && !error && <p className="muted">Loading products…</p>}
      {products && shown.length === 0 && <div className="empty">No products match.</div>}
      {shown.length > 0 && (
        <div className="table-wrap">
          <table className="data-table products-table">
            <thead><tr><th>Product</th><th className="num">Stock</th><th className="num">List price</th><th className="num">Discount</th><th className="num">Current price</th><th>New list price</th></tr></thead>
            <tbody>{shown.map((product) => <PriceRow key={product.id} product={product} onSaved={saved} />)}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function PriceRow({ product, onSaved }) {
  const [price, setPrice] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Match the API's positive decimal with at most eight integer and two fractional digits.
  const valid = /^\d{1,8}(\.\d{1,2})?$/.test(price) && Number(price) > 0;
  const preview = Number(price) * (1 - product.discountRate / 100);

  const submit = async (e) => {
    e.preventDefault();
    if (busy) return;
    if (!valid) {
      setError('Enter a price greater than zero with at most two decimal places.');
      return;
    }
    setBusy(true); setError('');
    try {
      const updated = await setProductPrice(product.id, price);
      onSaved(updated);
      setPrice('');
    } catch (err) {
      setError(err.message || 'Could not save the price.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <tr>
      <td><strong>{product.name}</strong><div className="muted small">{product.brand} · {product.volumeMl} ml</div></td>
      <td className="num">{product.stock}</td>
      <td className="num">{product.originalPrice > 0 ? formatPrice(product.originalPrice) : <span className="badge badge-low">Awaiting price</span>}</td>
      <td className="num">{product.discountRate}%</td>
      <td className="num">{formatPrice(product.price)}</td>
      <td>
        <form onSubmit={submit} noValidate>
          <label className="small">
            List price (TL)
            <input type="number" min="0.01" max="99999999.99" step="0.01" inputMode="decimal"
              aria-label={`List price for ${product.name}`} aria-invalid={error ? 'true' : undefined}
              value={price} disabled={busy} placeholder="e.g. 1250.00"
              onChange={(e) => { setPrice(e.target.value); setError(''); }} />
          </label>
          {valid && <p className="muted small">After discount: {formatPrice(preview)}</p>}
          <button className="btn btn-dark" disabled={busy || !valid}>{busy ? 'Saving…' : 'Save price'}</button>
          {error && <p className="form-error" role="alert">{error}</p>}
        </form>
      </td>
    </tr>
  );
}
