# PerfumeLab Backend

Django and PostgreSQL backend. Registration, email login, JWT refresh/logout, profiles, and the public product catalog are available.

## Setup

> **Team database:** we share one Supabase database that is already migrated and seeded.
> To use it, follow [SUPABASE.md](SUPABASE.md) instead of creating a local database, and do
> not run the seed commands below against it.

Requires Python 3.13 and PostgreSQL 17. Run these commands from the `backend` folder.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.lock.txt
```

For a new local database on macOS with Homebrew:

```bash
brew services start postgresql@17
python scripts/setup_local_db.py
```

The script creates the database, application user, and `.env` file. To use an existing database, copy `.env.example` to `.env` and fill in the database credentials and `DJANGO_SECRET_KEY`. Keep `.env` out of Git.

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

For catalog data and one demo account per role (local development only):

```bash
python manage.py seed_products
python manage.py seed_demo_users
```

Demo emails: `customer@demo.com`, `sales@demo.com`, `product@demo.com`, `support@demo.com`; password: `Demo1234`.
New registrations always receive the `customer` role.

## Endpoints

Base URL: `http://127.0.0.1:8000`

- `GET /api/health/` — check the database connection.
- `POST /api/auth/register/` — register with `{name, email, password, taxId, homeAddress}`; returns `{user, access, refresh}`.
- `POST /api/auth/logout/` — blacklist `{refresh}`; requires an access token.
- `GET /api/products/` — public catalog; supports `q, category, brand, family, sort`. Repeat `family` to require several scent families (AND).
- `GET /api/products/<id>/` — public product detail.
- `GET /api/categories/` — public categories.
- `POST /api/auth/login/` — log in and get access and refresh tokens.
- `POST /api/auth/refresh/` — get new tokens using a refresh token.
- `GET /api/auth/me/` — get the current user's profile.

Login request (JSON):

```json
{
  "email": "user@example.com",
  "password": "your-password"
}
```

Send `Authorization: Bearer ACCESS_TOKEN` with requests to `me`. To refresh tokens, send `{"refresh": "REFRESH_TOKEN"}` and save the new refresh token from the response. Access tokens last 15 minutes; refresh tokens last one day.

Set frontend origins through `CORS_ALLOWED_ORIGINS` in `.env`. Defaults are `http://localhost:3000` and `http://localhost:5173`.

## Tests

Tests use a separate `test_perfume` database. Create it with a PostgreSQL admin account and set the application user as its owner, then run:

```bash
python manage.py test accounts --keepdb
```

## Frontend connection

In a second terminal, from `frontend`:

```bash
npm ci
cp .env.example .env
npm run dev
```

The default is `VITE_USE_MOCK=false`. Vite proxies `/api` to `http://localhost:8000`.
Keep the trailing slash on API routes, particularly POST requests. Login returns `{access, refresh}`;
the frontend then loads `/api/auth/me/` for `{id, name, email, role, taxId, homeAddress}`.
Tokens are stored in tab-scoped `sessionStorage`; refresh rotation updates both tokens and logout
blacklists the refresh token. An already-issued access token remains valid until its expiry.
For local integration, verify `/api/health/`, product browsing, registration, login, profile, and logout.

## Remaining integration work

Customer cart/checkout, payments and review submission still need HTTP API
and frontend integration. Customer order history, cancellation and refund request APIs
are available along with sales-manager return review APIs (see below); their frontend
integration is pending. The frontend cart uses localStorage and checkout shows a placeholder.
Product manager backend APIs are available (see below). Payments currently use a mock bank.

## Wishlist

- `GET /api/wishlist/` — current user's saved products (catalog product schema).
- `PUT /api/wishlist/<product_id>/` — save an active product, including sold-out products; repeated requests are safe.
- `DELETE /api/wishlist/<product_id>/` — remove the current user's favorite; repeated requests are safe.

All wishlist endpoints require Bearer authentication and only access the current user's entries.
The frontend shares wishlist state between product cards, product details and `/wishlist`.
Signed-in users save to PostgreSQL; guests and mock accounts save locally in separate browser storage keys.
Guest favorites remain separate from account favorites; automatic merging is not implemented.

## Product manager

The product manager implementation is backend only; frontend integration is handled separately.
All routes below require a `product_manager` account Bearer token and reject other roles.

Base path: `/api/product-manager/`

- `GET, POST products/` — list all products (including inactive) or create a product.
- `GET, PATCH, DELETE products/<id>/` — edit, update stock, or remove from the public catalog. DELETE soft deletes; PATCH `{ "active": true }` restores the product.
- `GET, POST categories/` and `GET, PATCH, DELETE categories/<id>/` — manage categories. A category referenced by any product cannot be deleted.
- `GET deliveries/` — delivery ID, order/customer/product IDs, quantity, line total, address, status and completion flag. Cancelled/refunded orders are excluded.
- `PATCH orders/<id>/status/` with `{ "status": "in_transit" }` or `{ "status": "delivered" }` — advance exactly one step. The entire order advances together; delivery completion and delivered timestamp update on delivery.
- `GET comments/` — pending and previously moderated comments.
- `PATCH comments/<id>/` with `{ "approve": true }` or `{ "approve": false }` — approve/reject and record reviewer/time. Ratings are unaffected.

Product writes use model field names: `name`, `model`, `serial_number`, `description`,
`stock`, `warranty_status`, `distributor`, `brand` (name), `category` (slug),
`gender`, `volume_ml`, optional `families` (name array), `notes`
(`{ "top": [], "heart": [], "base": [] }`), and `active`.
Responses use the public catalog's camelCase schema plus `active`.
New products start at price/base price 0; pricing and discounts belong to the sales manager.
Existing prices are preserved during product manager updates. No database migration is needed.

Run regression tests with `python manage.py test catalog orders reviews`.

## Customer orders and refund requests

These routes require a customer account Bearer token. Other roles receive 403;
orders and items belonging to another customer receive 404.

- `GET /api/orders/` — current customer's orders, newest first, with purchased items and their refund status.
- `GET /api/orders/<id>/` — one owned order, its delivery status and purchase-time prices.
- `POST /api/orders/<id>/cancel/` — cancel only a `processing` order and restore its stock once.
- `POST /api/orders/<id>/items/<item_id>/refund/` — request a return for one purchased order line; optional JSON `{ "reason": "Not my scent" }` (maximum 2000 characters).

Refund requests require a `delivered` order and must be made within 30 days of
`createdAt` (purchase time, not delivery time). Exactly 30 days is accepted.
Each order line can have one request; all units on that line are returned together.
The amount is calculated from the stored `unit_price × quantity`, including any
purchase-time discount. Client-supplied amounts/statuses cannot override it.
Creating a request does not refund money, restock products or cancel the order.
Invalid lifecycle actions and duplicate requests return 400.

Order responses use camelCase keys (`shippingAddress`, `createdAt`, `deliveredAt`,
`productId`, `productName`, `unitPrice`, `lineTotal`). Monetary values in these
customer routes are decimal strings. Each item has `refund: null` or a refund
object containing `id`, `orderItemId`, `reason`, `status`, `amount`, `requestedAt`,
`receivedAt`, `decidedAt` and `paymentRefund`. Internal product cost is excluded.

These APIs operate on existing orders. Customer cart/checkout HTTP integration is
still pending. Refund processing uses the mock bank described below.

Run `python manage.py test orders refunds payments --keepdb` for regression coverage.

## Sales manager return review

Apply the receipt migration with `python manage.py migrate` before using these APIs.
All routes require a `sales_manager` Bearer token (401 when unauthenticated, 403 for
other roles, 404 for an unknown refund ID).

- `GET /api/sales/refunds/` — all requests, newest first; optional `?status=requested`, `approved` or `rejected`. Invalid status filters return 400.
- `GET /api/sales/refunds/<id>/` — one request, customer/order/product details, purchased quantity and price, receipt and decision records.
- `POST /api/sales/refunds/<id>/receive/` — record that the physical return arrived at the store. No body is required. Repeating receipt while the request is pending preserves the original receiver and timestamp.
- `POST /api/sales/refunds/<id>/decision/` — JSON `{ "approve": true }` or `{ "approve": false }`. Approval requires a receipt record and a currently delivered order. Rejection does not require receipt.

Responses include the customer refund fields plus `orderId`, `customerId`,
`customerName`, `customerEmail`, `productId`, `productName`, `quantity`, `unitPrice`,
`receivedBy` and `decidedBy`. Monetary values are decimal strings. Receipt and
decision timestamps and manager IDs are assigned by the server.

Receipt does not change stock, payment or order status. Approval restores only the
selected line's quantity; the order becomes `refunded` once all its lines are
approved. Rejected requests keep stock and order status unchanged. Decided requests
cannot be received or decided again (400). The 30-day eligibility window applies
when the customer requests the return, so a timely request can be decided later.

## Refund payments (mock bank)

Apply `payments/0003_payment_refund` with `python manage.py migrate`.
Approval now requires a `Payment` for the order (created by `payments.services.checkout`).
Orders created directly with `place_order` have no payment and cannot be approved
for a refund (400); they can still be rejected. No payment records are invented
for legacy orders or earlier approvals.

The bank refund references the original payment transaction, so the saved card
may be deleted without preventing a refund. No card number is needed. The amount
comes from the request's frozen purchase-time price, and cumulative refunds cannot
exceed the original payment. A zero-price purchase produces a zero-amount confirmation.
Each request has one protected `PaymentRefund` with its original payment, amount,
unique bank reference and timestamp. Repeated decisions are rejected before a
second bank call; concurrent approvals are serialized.

The existing decision endpoint returns 502 when the mock bank raises `RefundDeclined`.
The request stays pending with no stock, order status or refund-record change, and
the manager can retry. A stable key based on the refund request ID is used on each
bank attempt. The mock deterministically returns the same confirmation on retry,
including after a local database rollback. This simulates an idempotent provider;
it does not transfer money or maintain a real banking ledger. A real provider must
implement durable idempotency and reconciliation across bank/database failures.

Customer and manager refund responses include `paymentRefund: null` before payment
or an object such as:

```json
{
  "amount": "700.00",
  "transactionId": "RFND-EXAMPLE",
  "refundedAt": "2026-11-12T22:00:00+03:00"
}
```

## Refund approval notifications

Every successful approval creates one unread notification for the customer in the
existing `wishlist.Notification` table, in the same transaction as the refund and
stock change. The message includes the order, product and refunded amount based on
the purchase-time discount. No new migration is needed for these notifications.
The existing endpoints expose the alert:

- `GET /api/notifications/` — only the signed-in user's notifications.
- `POST /api/notifications/<id>/read/` — mark an owned alert as read (404 for another user's alert).
- `POST /api/notifications/read-all/` — mark all of the user's alerts as read.

Approval email is sent only after the outer database transaction commits. It includes
the order and refund request IDs, full product name, quantity, refunded amount and
bank refund reference. Receipt alone, rejection, failed payment and rolled-back
approval do not send approval notifications. Repeated or concurrent decisions cannot
create another alert or schedule another approval email.

Email exceptions and zero-message delivery are logged by `refunds.notifications`.
They do not undo the completed refund or its in-app alert. Delivery is best effort:
there is no background queue or automatic retry, and a process exit before the
post-commit callback can prevent the email. The in-app alert remains persisted.

Email settings can be supplied through `.env`; see `.env.example`. For local inspection,
set `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend` to print email in
the backend terminal (this does not deliver it to an inbox). For SMTP, select
`django.core.mail.backends.smtp.EmailBackend` and set `EMAIL_HOST`, `EMAIL_PORT`,
`EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` and either
`EMAIL_USE_TLS=true` or `EMAIL_USE_SSL=true` as required by the provider. The default
backend remains SMTP; no SMTP service or credentials are provisioned by the app.

## Deleting accounts

```bash
python manage.py delete_user ada@example.com           # asks for confirmation first
python manage.py delete_user test@example.com --purge  # test accounts: removes the orders too
```

Do not call `user.delete()`: orders, invoices and payments are protected, so it fails for customers
who have ordered. The command (`accounts/deletion.py`) removes accounts without orders completely.
For the others it erases the personal data (name, email, tax ID, address, cards, cart, wishlist,
reviews, chats and their files) and keeps the orders under "Deleted user", so revenue and invoices
stay correct. The delivery address stays on the order. Open chats of a deleted support agent go
back to the queue. Use `--purge` only for test accounts, because it changes the revenue.

## Live support chat (requirement 13)

After pulling, run `pip install -r requirements.lock.txt` and `python manage.py migrate`.
`python manage.py runserver` now starts Daphne (ASGI), which serves both HTTP and WebSockets.
A WSGI server would serve the API but not the live chat.

Guests send the secret `guestToken` they got when starting the chat in the `X-Chat-Token` header;
customers and agents use their Bearer token. Anyone without access gets 404.

### Starting a chat (SCRUM-65, SCRUM-68)

`POST /api/chat/conversations/` starts a waiting conversation and returns HTTP 201.
An optional `text` is the first message. A customer who already has an open chat gets that one back.
Limited to 60 starts per hour per user or IP address.

- Guests can send `{}` or `{"guestLabel":"Mia"}` (up to 80 characters).
  Keep the returned `guestToken` private. Only its SHA-256 digest is stored.
  The label and conversation ID alone do not prove ownership.
- Customers send `{}` with `Authorization: Bearer <access_token>`.
  The server derives the customer from the JWT and ignores client-supplied identity,
  agent, status and context. Invalid tokens return 401 and non-customer roles return 403.

The response includes id, status, createdAt, updatedAt, customer, guestLabel,
agent, context and messages. Only guests receive guestToken.

### Endpoints

Base path: `/api/chat/conversations/`

- `GET /` — agents: waiting chats (oldest first), then the agent's own active and closed chats.
- `GET <id>/` — the chat with its messages, for its owner and the agent who claimed it.
- `POST <id>/claim/` — agents; 409 when another agent already took it.
- `POST <id>/close/` — either side; the history stays readable.
- `GET <id>/context/` — the claimed agent sees the customer's profile, orders, cart and wishlist.
- `POST <id>/attachments/` — multipart `{file, text?}`; PDF, PNG, JPEG, GIF, WebP, MP4, MOV or WebM up to 10 MB. The type is checked from the file content.
- `GET <id>/attachments/<attachment_id>/` — download, for the two people in the chat.

WebSockets: `/ws/chat/conversations/<id>/` (messages) and `/ws/chat/queue/` (tells agents to
reload the queue). The first message must be the login; the protocol is described in `chat/consumers.py`.

Files are saved in `backend/private_media/` (not in Git, not in the database), so they are only
available on the computer running that backend. Live events stay inside one server process: for a
demo on several computers, point every browser at the same backend, or set `REDIS_URL` in `.env`.

Run `python manage.py test chat --keepdb` for the chat tests.
