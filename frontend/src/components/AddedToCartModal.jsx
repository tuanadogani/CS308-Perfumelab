import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { getProducts } from '../api/productApi';
import { recommendProducts } from '../utils/recommendations';
import PerfumeBottle from './PerfumeBottle';
import PriceTag from './PriceTag';

const RECOMMENDATION_WAIT_MS = 400;

export default function AddedToCartModal({ product, quantity, items, onAddItem, onClose }) {
  const dialog = useRef(null);
  const closeButton = useRef(null);
  const [catalog, setCatalog] = useState(null);

  useEffect(() => {
    let active = true;
    // Open once with the complete content, even if the catalog is slow or unavailable.
    const finish = (products) => {
      if (!active) return;
      active = false;
      clearTimeout(timer);
      setCatalog(products);
    };
    const timer = setTimeout(() => finish([]), RECOMMENDATION_WAIT_MS);
    getProducts().then(finish, () => finish([]));
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, []);

  const ready = catalog !== null;
  useLayoutEffect(() => {
    if (!ready) return;
    const element = dialog.current;
    const previousOverflow = document.body.style.overflow;
    element.showModal();
    document.body.style.overflow = 'hidden';
    return () => {
      element.close();
      document.body.style.overflow = previousOverflow;
    };
  }, [ready]);

  if (!ready) return null;
  const recommendations = recommendProducts(product, catalog, items.map((item) => item.productId));

  return (
    <dialog ref={dialog} className="added-modal added-modal--cart" aria-labelledby="added-modal-title" onCancel={onClose}
      onClick={(event) => { if (event.target === dialog.current) onClose(); }}>
      <div className="added-modal__content">
        <header className="added-modal__header">
          <h2 id="added-modal-title"><span className="added-modal__check" aria-hidden="true">✓</span> Added to your cart</h2>
          <button ref={closeButton} type="button" className="cart-notice__close" aria-label="Close" onClick={onClose} autoFocus>×</button>
        </header>
        <div className="added-modal__product">
          <PerfumeBottle color={product.color} variant={product.id} size={100} alt={product.name} imageUrl={product.imageUrl} />
          <div><p className="eyebrow">{product.brand}</p><h3>{product.name}</h3><p className="muted small">{product.volumeMl} ml · Quantity: {quantity}</p></div>
          <PriceTag product={product} />
        </div>
        <div className="added-modal__actions">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Continue shopping</button>
          <Link className="btn btn-dark" to="/cart" onClick={onClose}>View cart →</Link>
        </div>
        {recommendations.length > 0 && <section className="added-modal__related" aria-labelledby="recommendations-title">
          <h2 id="recommendations-title">You may also like</h2>
          <div className="added-modal__recommendations">
            {recommendations.map((candidate) => (
              <article key={candidate.id} className="added-modal__recommendation">
                <Link to={`/shop/${candidate.id}`} onClick={onClose}>
                  <div className="added-modal__media"><PerfumeBottle color={candidate.color} variant={candidate.id} size={150} alt="" imageUrl={candidate.imageUrl} /></div>
                  <p className="eyebrow">{candidate.brand}</p><h3>{candidate.name}</h3>
                  <p className="muted small">{candidate.volumeMl} ml</p><PriceTag product={candidate} />
                </Link>
                <button type="button" className="btn btn-ghost added-modal__add"
                  aria-label={`Add to Cart: ${candidate.name}`}
                  onClick={() => {
                    closeButton.current.focus();
                    onAddItem(candidate);
                  }}>
                  Add to Cart
                </button>
              </article>
            ))}
          </div>
        </section>}
      </div>
    </dialog>
  );
}
