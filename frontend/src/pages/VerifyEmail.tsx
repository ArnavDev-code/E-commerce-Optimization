import React, { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertCircle, CheckCircle2 } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { Merchant } from '../types';
import { AuthShell } from '../components/auth/AuthShell';

export const VerifyEmail: React.FC = () => {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const { isAuthenticated, setMerchantProfile } = useAuth();
  const [state, setState] = useState<'working' | 'done' | 'failed'>(token ? 'working' : 'failed');
  const [message, setMessage] = useState(token ? '' : 'This link is missing its token.');

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    api
      .post('/auth/verify-email', { token })
      .then(async () => {
        if (cancelled) return;
        setState('done');
        if (isAuthenticated) {
          try {
            setMerchantProfile(await api.get<Merchant>('/auth/me'));
          } catch {
            /* the banner will refresh on next load */
          }
        }
      })
      .catch((err: any) => {
        if (cancelled) return;
        setState('failed');
        setMessage(err.message || 'This confirmation link is invalid or has expired.');
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  return (
    <AuthShell title="Confirm your email">
      {state === 'working' && <p role="status" className="text-sm text-slate-500">Confirming…</p>}
      {state === 'done' && (
        <div role="status" className="flex items-start gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-800">
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Your email is confirmed. <Link to="/" className="font-semibold underline">Continue to FunnelLeak AI</Link></span>
        </div>
      )}
      {state === 'failed' && (
        <div role="alert" className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{message} Sign in and use “Resend” from the banner to get a new link.</span>
        </div>
      )}
    </AuthShell>
  );
};
