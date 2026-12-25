import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useCart } from '../context/CartContext';
import { validateRegister } from '../utils/validation';

export default function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const { count } = useCart();
  const [form, setForm] = useState({ name: '', email: '', taxId: '', homeAddress: '', password: '', confirm: '' });
  const [errors, setErrors] = useState({});
  const [serverError, setServerError] = useState('');
  const [loading, setLoading] = useState(false);

  // Tax ID: digits only, at most 11, so the limit is clear while typing instead of after submit.
  const onChange = (e) => {
    const { name, value } = e.target;
    setForm({ ...form, [name]: name === 'taxId' ? value.replace(/\D/g, '').slice(0, 11) : value });
  };

  const onSubmit = async (e) => {
    e.preventDefault();
    const v = validateRegister(form);
    setErrors(v);
    if (Object.keys(v).length) return;
    setLoading(true); setServerError('');
    try {
      const { confirm, ...payload } = form; // "confirm" is not sent to the backend
      await register(payload);
      // Back to where the customer came from (usually the cart before checkout); otherwise the cart if it has items.
      navigate(location.state?.from || (count > 0 ? '/cart' : '/shop'), { replace: true });
    } catch (err) {
      setServerError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const field = (name, label, type = 'text', autoComplete, extra = {}) => (
    <label>{label}
      <input name={name} type={type} autoComplete={autoComplete} value={form[name]} onChange={onChange} {...extra}
        aria-invalid={!!errors[name]} />
      {errors[name] && <span className="field-error">{errors[name]}</span>}
    </label>
  );

  return (
    <section className="auth-page">
      <form className="auth-card" onSubmit={onSubmit} noValidate>
        <p className="eyebrow">Join Maison Lumière</p>
        <h1>Sign Up</h1>
        {field('name', 'Full Name', 'text', 'name')}
        {field('email', 'Email', 'email', 'email')}
        {field('taxId', 'Tax ID (10–11 digits)', 'text', 'off', { inputMode: 'numeric', maxLength: 11 })}
        <label>Home Address
          <textarea name="homeAddress" rows="2" value={form.homeAddress} onChange={onChange} aria-invalid={!!errors.homeAddress} />
          {errors.homeAddress && <span className="field-error">{errors.homeAddress}</span>}
        </label>
        {field('password', 'Password', 'password', 'new-password')}
        {field('confirm', 'Confirm Password', 'password', 'new-password')}

        {serverError && <p className="form-error" role="alert">{serverError}</p>}
        <button className="btn btn-dark btn-block" disabled={loading}>
          {loading ? 'Creating account…' : 'Create Account'}
        </button>
        <p className="muted small center">Already have an account? <Link to="/login" state={location.state}>Log in</Link></p>
      </form>
    </section>
  );
}
