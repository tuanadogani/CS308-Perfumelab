import { Link, NavLink, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useCart } from '../context/CartContext';
import { useNotifications } from '../context/NotificationsContext';
import '../styles/notifications.css';
import { STAFF_ROLES, ROLE_LABELS, ROLES } from '../constants/roles';

export default function Navbar() {
  const { user, isAuthenticated, hasRole, logout } = useAuth();
  const { count } = useCart();
  const { unreadCount } = useNotifications();
  const navigate = useNavigate();

  const handleLogout = async () => { await logout(); navigate('/'); };

  return (
    <header className="navbar">
      <p className="announce">Authentic fragrances from authorized distributors · Every bottle with warranty</p>
      <div className="container navbar__inner">
        <Link to="/" className="logo">Maison <em>Lumière</em></Link>
        <nav className="navbar__links">
          <NavLink to="/" end>Home</NavLink>
          <NavLink to="/shop">Collection</NavLink>
          {hasRole(ROLES.CUSTOMER) && <NavLink to="/orders">My Orders</NavLink>}
          {hasRole(ROLES.CUSTOMER) && (
            <NavLink to="/notifications" aria-label={`Notifications, ${unreadCount} unread`}>
              Notifications {unreadCount > 0 && <span className="notification-count">{unreadCount}</span>}
            </NavLink>
          )}
          {hasRole(...STAFF_ROLES) && <NavLink to="/admin">Admin</NavLink>}
        </nav>
        <div className="navbar__actions">
          {isAuthenticated ? (
            <>
              <NavLink to="/profile" className="navbar__user" title={ROLE_LABELS[user.role]}>
                {user.name.split(' ')[0]}
              </NavLink>
              <button className="link-btn" onClick={handleLogout}>Log out</button>
            </>
          ) : (
            <NavLink to="/login">Log in</NavLink>
          )}
          <NavLink to="/wishlist" aria-label="Wishlist">Wishlist</NavLink>
          <NavLink to="/cart" className="cart-link" aria-label="Cart">
            Cart <span className="cart-count">{count}</span>
          </NavLink>
        </div>
      </div>
    </header>
  );
}
