import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertCircle, CheckCircle2 } from 'lucide-react';
import { api } from '../api/client';
import { AuthShell, authInputClass } from '../components/auth/AuthShell';

export const ResetPassword: React.FC = () => {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError('The two passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      await api.post('/auth/reset-password', { token, password });
      setDone(true);
    } catch (err: any) {
      setError(err.message || 'Could not reset the password.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell title="Choose a new password">
      {!token ? (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          This link is missing its token. Open the link from your email again, or{' '}
          <Link to="/forgot-password" className="font-semibold underline">request a new one</Link>.
        </div>
      ) : done ? (
        <div role="status" className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Password updated. <Link to="/login" className="font-semibold underline">Sign in</Link> with the new one.</span>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          {error && (
            <div role="alert" className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>
                {error}{' '}
                {/expired|invalid/i.test(error) && (
                  <Link to="/forgot-password" className="font-semibold underline">Request a new link</Link>
                )}
              </span>
            </div>
          )}
          <div>
            <label htmlFor="password" className="mb-1.5 block text-[13px] font-medium text-slate-700">New password</label>
            <input id="password" type="password" required minLength={8} autoComplete="new-password" value={password}
              onChange={(e) => setPassword(e.target.value)} placeholder="At least 8 characters" className={authInputClass} />
          </div>
          <div>
            <label htmlFor="confirm" className="mb-1.5 block text-[13px] font-medium text-slate-700">Repeat new password</label>
            <input id="confirm" type="password" required minLength={8} autoComplete="new-password" value={confirm}
              onChange={(e) => setConfirm(e.target.value)} className={authInputClass} />
          </div>
          <button type="submit" disabled={loading}
            className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:opacity-60">
            {loading ? 'Saving…' : 'Update password'}
          </button>
        </form>
      )}
    </AuthShell>
  );
};
