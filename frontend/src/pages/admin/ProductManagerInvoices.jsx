import { Fragment, useEffect, useState } from 'react';
import { getManagedInvoices, getManagedInvoicePdf } from '../../api/productManagerApi';
import { formatPrice } from '../../utils/format';

const statusLabel = {
  processing: 'Processing', in_transit: 'In transit', delivered: 'Delivered',
  cancelled: 'Cancelled', refunded: 'Refunded',
};

export default function ProductManagerInvoices() {
  const [invoices, setInvoices] = useState(null);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(null);

  const load = () => {
    setError('');
    return getManagedInvoices().then(setInvoices).catch((e) => setError(e.message));
  };
  useEffect(() => { load(); }, []);

  const pdf = async (invoice, download) => {
    const win = download ? null : window.open('', '_blank');
    if (win) win.opener = null;
    setBusy(invoice.id);
    setError('');
    try {
      const blob = await getManagedInvoicePdf(invoice.id, download);
      const url = URL.createObjectURL(blob);
      if (download) {
        const link = document.createElement('a');
        link.href = url;
        link.download = `${invoice.number}.pdf`;
        link.click();
      } else if (win) {
        win.location.href = url;
      } else {
        window.location.href = url;
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      win?.close();
      setError(e.message || 'Could not open the invoice PDF.');
    } finally {
      setBusy(null);
    }
  };

  const term = query.trim().toLowerCase();
  const shown = (invoices ?? []).filter((inv) => [
    inv.number, String(inv.orderId), inv.customer?.name, inv.customer?.email,
  ].some((value) => value?.toLowerCase().includes(term)));

  return (
    <section aria-label="Product manager invoices">
      <div className="toolbar">
        <input className="search" type="search" aria-label="Search invoices"
          placeholder="Search invoice, order or customer" value={query} onChange={(e) => setQuery(e.target.value)} />
        <button className="link-btn" onClick={load}>Refresh invoices</button>
      </div>
      {error && <p className="form-error" role="alert">{error}</p>}
      {!invoices && !error && <p className="muted">Loading invoices…</p>}
      {invoices && shown.length === 0 && <div className="empty">No invoices found.</div>}
      {shown.length > 0 && (
        <div className="table-wrap">
          <table className="data-table invoices">
            <thead>
              <tr><th>Invoice</th><th>Date</th><th>Customer</th><th>Status</th><th className="num">Total</th><th>PDF</th></tr>
            </thead>
            <tbody>
              {shown.map((inv) => (
                <Fragment key={inv.id}>
                  <tr>
                    <td>
                      <button className="link-btn" aria-expanded={open === inv.id}
                        aria-label={`Details for ${inv.number}`} onClick={() => setOpen(open === inv.id ? null : inv.id)}>
                        {open === inv.id ? '−' : '+'} {inv.number}
                      </button>
                      <div className="muted small">Order #{inv.orderId}</div>
                    </td>
                    <td>{new Date(inv.issuedAt).toLocaleString('en-GB')}</td>
                    <td>{inv.customer?.name}<div className="muted small">{inv.customer?.email}</div></td>
                    <td><span className={`status status--${inv.status}`}>{statusLabel[inv.status] ?? inv.status}</span></td>
                    <td className="num">{formatPrice(inv.total)}</td>
                    <td className="nowrap">
                      <button className="link-btn" disabled={busy !== null} onClick={() => pdf(inv, false)}>View PDF</button>
                      <span className="sep">·</span>
                      <button className="link-btn" disabled={busy !== null} onClick={() => pdf(inv, true)}>Download</button>
                    </td>
                  </tr>
                  {open === inv.id && (
                    <tr className="invoices__detail">
                      <td colSpan={6}>
                        <div className="invoice-detail">
                          <p><strong>Delivery address:</strong> {inv.shippingAddress || '—'}</p>
                          <table className="data-table data-table--compact">
                            <thead><tr><th>Product</th><th className="num">Qty</th><th className="num">Unit price</th><th className="num">Total</th></tr></thead>
                            <tbody>{inv.items.map((item) => (
                              <tr key={item.id}>
                                <td>{item.brand} {item.productName}</td>
                                <td className="num">{item.quantity}</td>
                                <td className="num">{formatPrice(item.unitPrice)}</td>
                                <td className="num">{formatPrice(item.lineTotal)}</td>
                              </tr>
                            ))}</tbody>
                          </table>
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
