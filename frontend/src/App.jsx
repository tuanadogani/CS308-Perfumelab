import { Routes, Route } from 'react-router-dom';
import Layout from './components/Layout';
import ProtectedRoute from './routes/ProtectedRoute';
import { STAFF_ROLES, ROLES } from './constants/roles';

import HomePage from './pages/HomePage';
import StartPage from './pages/StartPage';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';
import ShopPage from './pages/ShopPage';
import ProductDetailPage from './pages/ProductDetailPage';
import CartPage from './pages/CartPage';
import WishlistPage from './pages/WishlistPage';
import ProfilePage from './pages/ProfilePage';
import CheckoutPage from './pages/CheckoutPage';
import InvoicePage from './pages/InvoicePage';
import OrdersPage from './pages/OrdersPage';
import NotificationsPage from './pages/NotificationsPage';
import AdminDashboard from './pages/admin/AdminDashboard';
import SalesDashboard from './pages/admin/SalesDashboard';
import ProductManagerDashboard from './pages/admin/ProductManagerDashboard';
import SupportDashboard from './pages/admin/SupportDashboard';
import { NotFoundPage, UnauthorizedPage } from './pages/StatusPages';

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        {/* Public (Requirement 4: guests can browse and add to cart) */}
        <Route path="/" element={<HomePage />} />
        <Route path="/start" element={<StartPage />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route path="/shop" element={<ShopPage />} />
        <Route path="/shop/:id" element={<ProductDetailPage />} />
        <Route path="/cart" element={<CartPage />} />
        <Route path="/wishlist" element={<WishlistPage />} />

        {/* Login required */}
        <Route element={<ProtectedRoute />}>
          <Route path="/profile" element={<ProfilePage />} />
        </Route>

        {/* Customers only (Requirement 3: order history; 4: checkout + on-screen invoice) */}
        <Route element={<ProtectedRoute roles={[ROLES.CUSTOMER]} />}>
          <Route path="/checkout" element={<CheckoutPage />} />
          <Route path="/orders" element={<OrdersPage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/orders/:id/invoice" element={<InvoicePage />} />
        </Route>

        {/* Staff roles only */}
        <Route element={<ProtectedRoute roles={STAFF_ROLES} />}>
          <Route path="/admin" element={<AdminDashboard />} />
        </Route>

        {/* Sales manager only */}
        <Route element={<ProtectedRoute roles={[ROLES.SALES_MANAGER]} />}>
          <Route path="/admin/sales" element={<SalesDashboard />} />
        </Route>

        {/* Product manager only */}
        <Route element={<ProtectedRoute roles={[ROLES.PRODUCT_MANAGER]} />}>
          <Route path="/admin/products" element={<ProductManagerDashboard />} />
        </Route>

        {/* Support agent only (Requirement 13: live chat queue) */}
        <Route element={<ProtectedRoute roles={[ROLES.SUPPORT_AGENT]} />}>
          <Route path="/admin/support" element={<SupportDashboard />} />
        </Route>

        <Route path="/unauthorized" element={<UnauthorizedPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
