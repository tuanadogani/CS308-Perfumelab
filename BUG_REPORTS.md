# Bug Reports - CS308 Perfumelab Project

**Team:** Perfumelab
**Demo:** Week 11 Progress Demo
**Reported by:** Zeynep (QA Lead)

---

## Bug #1: Guests Can Add Items to Wishlist (Requirements Violation)

**Priority:** High
**Status:** Fixed
**Date Reported:** 2026-11-17
**Date Fixed:** 2026-11-17
**Fixed By:** Tuana

### Description
Unauthenticated users (guests) were able to add products to their wishlist using localStorage, which violates project requirements 11 and 14. The requirements explicitly state that only logged-in customers should be able to use the wishlist feature.

### Requirements Violated
- **Requirement 11** (Page 2): "notifies the users whose wish list includes the discounted product" - implies wishlist is tied to user accounts
- **Requirement 14** (Page 2): "The **customers** shall... include products in their wish lists" - "customers" means authenticated users

### Steps to Reproduce
1. Open the application without logging in (as a guest)
2. Navigate to any product page or shop page
3. Click the heart icon (wishlist button) on any product
4. **Actual Result:** Product is added to wishlist and stored in localStorage
5. **Expected Result:** Should show error message requiring login

### Expected Behavior
- Guests should NOT be able to add items to wishlist
- Clicking wishlist button should prompt user to log in
- Wishlist should require authentication to function

### Actual Behavior (Before Fix)
- Guests could add items to wishlist
- Wishlist data stored in browser localStorage
- No authentication check performed
- Wishlist functioned the same for guests and logged-in users

### Environment
- **Browser:** Chrome 120, Safari 17
- **OS:** macOS 14.6
- **Frontend:** React 18 + Vite
- **Backend:** Django 5.2 + PostgreSQL
- **Files Affected:**
  - `frontend/src/context/WishlistContext.jsx` (line 41-68)
  - `frontend/src/components/WishlistButton.jsx`

### Root Cause
The `WishlistContext` component allowed toggle operations for both authenticated users (via API) and guests (via localStorage). The code had a `remote` flag that switched between backend API and localStorage based on user authentication status, but did not block the operation for guests.

**Problematic Code (Line 17, 48, 54-55):**
```javascript
const remote = !!user && !USE_MOCK;
// ...
const saved = remote && !exists ? await api.addToWishlist(product.id) : product;
// ...
if (!remote) {
  localStorage.setItem(storageKey, JSON.stringify(next));
}
```

### Fix Applied
Added authentication check at the beginning of `toggle()` function in `WishlistContext.jsx`:

```javascript
const toggle = async (product) => {
  // Requirement 11, 14: Wishlist requires login
  if (!user) {
    throw new Error('Please log in to add items to your wishlist');
  }
  // ... rest of function
};
```

Also updated `WishlistButton.jsx` to display user-friendly toast notification with link to login page when guests attempt to use wishlist.

### Verification
1. ✅ Logged-out users cannot add items to wishlist
2. ✅ Clicking wishlist button shows "Log in to add items to your wishlist" message
3. ✅ Message includes clickable link to login page
4. ✅ Toast notification appears centered and auto-dismisses after 4 seconds
5. ✅ Logged-in users can still use wishlist normally
6. ✅ Backend API already had authentication requirement (uses `request.user`)

### Test Cases Added
- [ ] Manual test: Guest attempts to wishlist → should see error
- [ ] Manual test: Logged-in user wishlists → should succeed
- [ ] Manual test: Toast notification appears and disappears smoothly
- [ ] Manual test: "Log in" link in toast navigates to login page

### Impact
- **Security:** Medium - No security breach, but requirements violation
- **Functionality:** High - Core feature not following specification
- **User Experience:** Improved - Now enforces proper authentication flow

---

## Bug #2: Double-Clicking "Pay" Creates Two Orders and Charges the Customer Twice

**Priority:** Critical
**Status:** Fixed
**Date Reported:** 2026-11-20
**Date Fixed:** 2026-11-20
**Fixed By:** Arda
**Commit:** `2097154`

### Description
If the customer clicked "Pay" twice quickly, two checkout requests for the same cart were processed in parallel. Both created an order, so the customer got two orders, was charged twice, and stock was reduced twice.

### Requirements Violated
- **Requirement 3:** stock must be decreased correctly after shopping
- **Requirement 4:** payment and invoice for the order
- **Requirement 18:** the system must keep working correctly with concurrent requests

### Steps to Reproduce
1. Log in as a customer and add a product to the cart
2. Go to checkout and enter valid card details
3. Double-click "Pay" (or send `POST /api/checkout/` twice at the same time)
4. **Actual Result:** two orders and two invoices are created, the card is charged twice
5. **Expected Result:** exactly one order; the second request is rejected

### Expected Behavior
Only one order is placed per cart. The second request finds the cart empty and returns 400.

### Actual Behavior (Before Fix)
Both requests read the cart lines before either of them deleted them, so both placed an order.

### Environment
- **Backend:** Django 5.2 + PostgreSQL
- **Files Affected:** `backend/orders/services.py` (`place_order`)

### Root Cause
Race condition: `place_order` did not lock the cart. Two transactions could read the same cart lines at the same time.

### Fix Applied
`place_order` now locks the cart row first with `Cart.objects.select_for_update().get(pk=cart.pk)`. The second request waits until the first one finishes, then sees an empty cart and fails with 400. The frontend also disables the "Pay" button while a payment is in progress.

### Verification
1. ✅ Double-clicking "Pay" creates one order and one charge
2. ✅ Stock is reduced only once

### Test Cases Added (`backend/payments/test_concurrency.py`, real threads)
- `test_double_click_on_pay_creates_one_order`
- `test_two_customers_race_for_the_last_bottle`
- `test_stock_is_split_correctly_between_parallel_buyers`
- `test_parallel_orders_get_unique_gapless_invoice_numbers`

### Impact
- **Security / Money:** Critical: customers were charged twice
- **Functionality:** High: duplicate orders and wrong stock

---

## Bug #3: Products Without a Price Could Be Bought for Free (0 TL)

**Priority:** Critical
**Status:** Fixed
**Date Reported:** 2026-11-27
**Date Fixed:** 2026-11-27
**Fixed By:** Ezgi
**Commit:** `8deb29a`

### Description
When a product manager adds a new product, its price starts at 0 TL until the sales manager sets a price (Requirement 11). These unpriced products were shown in the shop and could be added to the cart and ordered for 0 TL.

### Requirements Violated
- **Requirement 1:** only purchasable products should be presented for purchase
- **Requirement 11:** sales managers are responsible for setting prices

### Steps to Reproduce
1. Log in as a product manager and add a new product with stock (do not set a price)
2. Log in as a customer and open the shop
3. **Actual Result:** the product is listed with price 0, can be added to the cart, and the order is placed for 0 TL
4. **Expected Result:** the product is not visible to customers until it has a price

### Expected Behavior
Unpriced products are hidden from the shop, product detail returns 404, and the cart/checkout rejects them with "This product is not on sale yet."

### Actual Behavior (Before Fix)
Unpriced products were listed, counted in the filters, and could be bought for free.

### Environment
- **Backend:** Django 5.2 + PostgreSQL
- **Files Affected:** `backend/catalog/models.py`, `backend/catalog/views.py`, `backend/catalog/selectors.py`, `backend/cart/services.py`, `backend/orders/services.py`

### Root Cause
The shop, the cart and the order code only checked that a product was `active`, not that it had a price.

### Fix Applied
- Added a `Product.is_priced` property (`base_price > 0`)
- The product list, detail page and filter counts only include priced products
- `add_to_cart`, `set_quantity` and `place_order` reject unpriced products

### Verification
1. ✅ A new product without a price is not shown in the shop
2. ✅ It appears as soon as the sales manager sets a price
3. ✅ Adding or ordering it through the API returns 400

### Test Cases Added
- `test_unpriced_product_not_listed`, `test_unpriced_product_detail_returns_404`, `test_unpriced_product_not_counted_in_filters`, `test_product_appears_once_priced` (`backend/catalog/tests.py`)
- `test_unpriced_product_cannot_be_added`, `test_unpriced_product_quantity_cannot_be_set`, `test_add_to_cart_api_rejects_unpriced_product` (`backend/cart/tests.py`)
- `test_unpriced_product_cannot_be_ordered_for_free` (`backend/orders/tests.py`)

### Impact
- **Money:** Critical: products could be sold for 0 TL
- **Functionality:** High: shop showed products that are not on sale

---

## Bug #4: Adding the Same Product to the Cart Twice at Once Returns a 500 Error

**Priority:** High
**Status:** Fixed
**Date Reported:** 2026-11-27
**Date Fixed:** 2026-11-27
**Fixed By:** Ezgi
**Commit:** `93fdea8`

### Description
When the "Add to cart" button was double-clicked for a product that was not yet in the cart, the server sometimes returned 500 Internal Server Error, and parallel adds could lose quantities.

### Requirements Violated
- **Requirement 1:** adding products to the shopping cart
- **Requirement 18:** no unexpected behavior; concurrent requests must be handled

### Steps to Reproduce
1. Log in as a customer
2. Open a product that is not in the cart
3. Double-click "Add to cart" (or send two `POST /api/cart/items/` requests at the same time)
4. **Actual Result:** one request fails with 500
5. **Expected Result:** both succeed, the cart has one line with quantity 2

### Expected Behavior
Both requests succeed and the quantities are added together, still limited by stock.

### Actual Behavior (Before Fix)
Both requests saw that the product was not in the cart and both tried to insert a new cart line. The second insert broke the unique (cart, product) constraint and returned 500.

### Environment
- **Backend:** Django 5.2 + PostgreSQL
- **Files Affected:** `backend/cart/services.py` (`add_to_cart`)

### Root Cause
"Check, then insert" race condition: `filter(...).first()` followed by `create(...)` is not atomic.

### Fix Applied
`add_to_cart` now runs in a transaction and uses `get_or_create`, which handles the unique-constraint error. If the line already exists, it is locked with `select_for_update()` before the quantity is increased, so parallel adds are counted one after the other.

### Verification
1. ✅ Double-click returns 200 for both requests
2. ✅ Many parallel adds keep a single cart line and never exceed stock

### Test Cases Added (`backend/cart/test_concurrency.py`)
- `test_double_click_adds_both_without_error`
- `test_many_parallel_adds_keep_one_line_and_respect_stock`

### Impact
- **Functionality:** High: core shopping action failed with a server error
- **User Experience:** customer saw an error and a wrong cart quantity

---

## Bug #5: Turkish Characters Appear as Black Boxes in the Invoice PDF

**Priority:** Medium
**Status:** Fixed
**Date Reported:** 2026-11-06
**Date Fixed:** 2026-11-06
**Fixed By:** Ezgi
**Commit:** `a58d127`

### Description
In the invoice PDF that is shown and emailed after payment, Turkish letters (ş, ğ, ı, İ) in customer names and addresses were printed as black boxes.

### Requirements Violated
- **Requirement 4:** the invoice PDF emailed to the user must be correct and readable

### Steps to Reproduce
1. Register a customer with a Turkish name/address (e.g. "Ayşe Yılmaz, Kadıköy, İstanbul")
2. Add a product to the cart and complete the payment
3. Open or download the invoice PDF
4. **Actual Result:** "Ay■e Y■lmaz, Kad■köy, ■stanbul"
5. **Expected Result:** the name and address are printed correctly

### Expected Behavior
All Turkish characters are shown correctly in the PDF.

### Actual Behavior (Before Fix)
ş, ğ, ı and İ were replaced by black boxes.

### Environment
- **Backend:** Django 5.2, ReportLab
- **Files Affected:** `backend/orders/invoices.py`

### Root Cause
The invoice used ReportLab's built-in Helvetica font, which does not contain the Turkish letters ş, ğ, ı and İ.

### Fix Applied
The DejaVuSans and DejaVuSans-Bold TrueType fonts were added to `backend/orders/fonts/` and registered with ReportLab. The invoice now uses them instead of Helvetica.

### Verification
1. ✅ An invoice for a customer with a Turkish name and address shows all characters correctly

### Impact
- **Functionality:** Medium: invoices for Turkish customers were unreadable
- **Professionalism:** invoices are sent to customers by email

---

## Bug Template for Future Reports

**Priority:** Critical / High / Medium / Low
**Status:** Open / In Progress / Fixed / Verified
**Date Reported:** YYYY-MM-DD
**Date Fixed:** YYYY-MM-DD
**Fixed By:** Team Member Name

### Description
Brief description of the bug.

### Steps to Reproduce
1. Step one
2. Step two
3. ...

### Expected Behavior
What should happen.

### Actual Behavior
What actually happens.

### Environment
- Browser:
- OS:
- Files affected:

### Screenshots
[Attach if applicable]

### Root Cause
Technical explanation.

### Fix Applied
How it was fixed.

### Verification
How to verify the fix works.

---

**Total Bug Reports:** 5 / 5 (minimum required for demo)
