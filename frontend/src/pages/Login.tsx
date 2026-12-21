import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { AuthOptions } from '../types';
import { ArrowRight, AlertCircle } from 'lucide-react';
import { BrandMark } from '../components/common/BrandMark';

const POINTS = [
  { figure: '3 sources', text: 'Shopify orders, storefront events and your analytics tools, read together.' },
  { figure: 'Ranked', text: 'Every leak is priced in revenue, so the biggest one is always first.' },
  { figure: 'Specific', text: 'Recommendations name the product, the step and the change to try.' },
];

const inputClass =
  'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 transition focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/30';

export const Login: React.FC = () => {
  const { login, loginDemo, register } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  // Only follow links that stay inside the app.
  const requested = searchParams.get('next') ?? '';
  const destination = requested.startsWith('/') && !requested.startsWith('//') ? requested : '/';
  const [emailEnabled, setEmailEnabled] = useState(false);

  useEffect(() => {
    api
      .get<AuthOptions>('/auth/options')
      .then((options) => setEmailEnabled(options.email_enabled))
      .catch(() => setEmailEnabled(false));
  }, []);

  const [isRegistering, setIsRegistering] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);

    try {
      if (isRegistering) {
        await register(email, password, name);
      } else {
        await login(email, password);
      }
      navigate(destination);
    } catch (err: any) {
      setError(err.message || 'Authentication failed. Please check credentials.');
    } finally {
      setLoading(false);
    }
  };

  const handleDemoClick = async () => {
    setError(null);
    setLoading(true);
    try {
      await loginDemo();
      navigate('/');
    } catch (err: any) {
      setError(err.message || 'Failed to start demo session.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 lg:grid lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      <section className="relative hidden overflow-hidden bg-slate-900 p-12 text-slate-200 lg:flex lg:flex-col lg:justify-between">
        <div className="flex items-center gap-3">
          <BrandMark className="h-10 w-10" />
          <span className="font-display text-xl font-semibold tracking-tight text-white">FunnelLeak AI</span>
        </div>

        <div className="max-w-lg">
          <h1 className="font-display text-[44px] font-semibold leading-[1.05] text-white">
            Find the revenue your store is losing, and the fix for each leak.
          </h1>
          <ul className="mt-10 space-y-6">
            {POINTS.map((point) => (
              <li key={point.figure} className="flex gap-5">
                <span className="w-24 shrink-0 font-display text-lg font-semibold text-blue-300">{point.figure}</span>
                <span className="text-sm leading-relaxed text-slate-300">{point.text}</span>
              </li>
            ))}
          </ul>
        </div>

        <svg
          viewBox="0 0 400 120"
          className="pointer-events-none absolute -bottom-2 -right-10 w-[420px] opacity-60"
          fill="none"
          aria-hidden
        >
          <path d="M0 20h400L330 70v30l-60 14V70L200 20" stroke="#6f7bfb" strokeOpacity=".35" strokeWidth="2" />
          <circle cx="300" cy="104" r="5" fill="#6f7bfb" />
        </svg>
        <p className="text-xs text-slate-500">Built for Shopify merchants.</p>
      </section>

      <main className="flex min-h-screen items-center justify-center px-5 py-10 lg:min-h-0">
        <div className="w-full max-w-[400px]">
          <div className="mb-8 flex items-center gap-3 lg:hidden">
            <BrandMark className="h-9 w-9" />
            <span className="font-display text-lg font-semibold tracking-tight text-slate-900">FunnelLeak AI</span>
          </div>

          <h2 className="font-display text-[28px] font-semibold text-slate-900">
            {isRegistering ? 'Create your account' : 'Welcome back'}
          </h2>
          <p className="mt-1.5 text-sm text-slate-500">
            {isRegistering ? 'Connect your Shopify store after you sign up.' : 'Sign in to see where your store is leaking revenue.'}
          </p>

          {error && (
            <div role="alert" className="mt-6 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-6 space-y-4">
            {isRegistering && (
              <div>
                <label htmlFor="name" className="mb-1.5 block text-[13px] font-medium text-slate-700">
                  Store or brand name
                </label>
                <input id="name" type="text" required value={name} onChange={(e) => setName(e.target.value)}
                  placeholder="Lumina Botanicals" className={inputClass} />
              </div>
            )}
            <div>
              <label htmlFor="email" className="mb-1.5 block text-[13px] font-medium text-slate-700">
                Email
              </label>
              <input id="email" type="email" required autoComplete="email" value={email}
                onChange={(e) => setEmail(e.target.value)} placeholder="you@yourstore.com" className={inputClass} />
            </div>
            <div>
              <label htmlFor="password" className="mb-1.5 block text-[13px] font-medium text-slate-700">
                Password
              </label>
              <input id="password" type="password" required value={password}
                autoComplete={isRegistering ? 'new-password' : 'current-password'}
                onChange={(e) => setPassword(e.target.value)} minLength={isRegistering ? 8 : undefined}
                placeholder="At least 8 characters" className={inputClass} />
              {!isRegistering && emailEnabled && (
                <Link to="/forgot-password" className="mt-1.5 inline-block text-xs font-medium text-blue-600 hover:underline">
                  Forgot your password?
                </Link>
              )}
            </div>

            <button
              type="submit"
              disabled={loading}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:opacity-60"
            >
              {loading ? 'Signing in…' : isRegistering ? 'Create account' : 'Sign in'}
            </button>
          </form>

          {isRegistering && (
            <p className="mt-3 text-xs text-slate-500">
              By creating an account you agree to the{' '}
              <Link to="/terms" className="font-medium text-blue-600 hover:underline">Terms</Link> and{' '}
              <Link to="/privacy" className="font-medium text-blue-600 hover:underline">Privacy Policy</Link>.
            </p>
          )}

          <div className="my-6 flex items-center gap-3 text-xs text-slate-400">
            <span className="h-px flex-1 bg-slate-200" />
            or
            <span className="h-px flex-1 bg-slate-200" />
          </div>

          <button
            type="button"
            onClick={handleDemoClick}
            disabled={loading}
            className="group flex w-full items-center justify-between rounded-lg border border-slate-300 bg-white px-4 py-3 text-left transition hover:border-blue-400 hover:shadow-sm disabled:opacity-60"
          >
            <span>
              <span className="block text-sm font-semibold text-slate-900">Explore the demo store</span>
              <span className="block text-xs text-slate-500">24 products and 4 conversion leaks. No Shopify needed.</span>
            </span>
            <ArrowRight className="h-4 w-4 shrink-0 text-slate-400 transition group-hover:translate-x-0.5 group-hover:text-blue-600" />
          </button>

          <p className="mt-8 text-center text-sm text-slate-500">
            {isRegistering ? 'Already have an account? ' : 'New to FunnelLeak AI? '}
            <button
              type="button"
              onClick={() => setIsRegistering(!isRegistering)}
              className="font-semibold text-blue-600 hover:underline"
            >
              {isRegistering ? 'Sign in' : 'Create an account'}
            </button>
          </p>
        </div>
      </main>
    </div>
  );
};
