import React, { useEffect, useState } from 'react';
import { MailWarning } from 'lucide-react';
import { api } from '../../api/client';
import { useAuth } from '../../context/AuthContext';
import { AuthOptions } from '../../types';

/** Asks real (non-demo) merchants to confirm their email, but only if this server can send mail. */
export const EmailVerifyBanner: React.FC = () => {
  const { merchant } = useAuth();
  const [emailEnabled, setEmailEnabled] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  const needsCheck = Boolean(merchant && !merchant.is_demo && !merchant.email_verified_at);

  useEffect(() => {
    if (!needsCheck) return;
    api
      .get<AuthOptions>('/auth/options')
      .then((options) => setEmailEnabled(options.email_enabled))
      .catch(() => setEmailEnabled(false));
  }, [needsCheck]);

  if (!needsCheck || !emailEnabled) return null;

  const resend = async () => {
    setSending(true);
    try {
      const res = await api.post<{ message: string }>('/auth/resend-verification');
      setNote(res.message);
    } catch (err: any) {
      setNote(err.message || 'Could not send the email.');
    } finally {
      setSending(false);
    }
  };

  return (
    <div role="status" className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-900 md:px-8">
      <span className="flex items-center gap-2">
        <MailWarning className="h-4 w-4 shrink-0" />
        {note ?? `Confirm your email address (${merchant?.email}) so you can reset your password later.`}
      </span>
      {!note && (
        <button type="button" onClick={resend} disabled={sending}
          className="rounded-md bg-amber-900 px-3 py-1 font-semibold text-white hover:bg-amber-800 disabled:opacity-60">
          {sending ? 'Sending…' : 'Resend email'}
        </button>
      )}
    </div>
  );
};
