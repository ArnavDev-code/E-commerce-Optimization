import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, CheckCircle2, Download, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { Merchant } from '../types';

const inputClass =
  'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 transition focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/30 disabled:bg-slate-50 disabled:text-slate-500';
const primaryButton =
  'rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-slate-800 disabled:opacity-60';

type Notice = { kind: 'ok' | 'error'; text: string } | null;

const NoticeLine: React.FC<{ notice: Notice }> = ({ notice }) =>
  notice ? (
    <p
      role={notice.kind === 'error' ? 'alert' : 'status'}
      className={`mt-3 flex items-start gap-2 text-sm ${notice.kind === 'error' ? 'text-rose-700' : 'text-emerald-700'}`}
    >
      {notice.kind === 'error' ? <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> : <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />}
      <span>{notice.text}</span>
    </p>
  ) : null;

const Section: React.FC<{ title: string; description?: string; danger?: boolean; children: React.ReactNode }> = ({
  title,
  description,
  danger,
  children,
}) => (
  <section className={`rounded-xl border bg-white p-6 shadow-sm ${danger ? 'border-rose-200' : 'border-slate-200'}`}>
    <h2 className={`text-base font-semibold ${danger ? 'text-rose-700' : 'text-slate-900'}`}>{title}</h2>
    {description && <p className="mt-1 text-sm text-slate-500">{description}</p>}
    <div className="mt-4">{children}</div>
  </section>
);

export const Settings: React.FC = () => {
  const { merchant, isDemo, setMerchantProfile, logout } = useAuth();

  const [name, setName] = useState(merchant?.name ?? '');
  const [profileNotice, setProfileNotice] = useState<Notice>(null);
  const [savingProfile, setSavingProfile] = useState(false);

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [passwordNotice, setPasswordNotice] = useState<Notice>(null);
  const [savingPassword, setSavingPassword] = useState(false);

  const [exportNotice, setExportNotice] = useState<Notice>(null);
  const [exporting, setExporting] = useState(false);

  const [confirmEmail, setConfirmEmail] = useState('');
  const [deletePassword, setDeletePassword] = useState('');
  const [deleteNotice, setDeleteNotice] = useState<Notice>(null);
  const [deleting, setDeleting] = useState(false);

  if (!merchant) return null;

  const saveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingProfile(true);
    setProfileNotice(null);
    try {
      setMerchantProfile(await api.patch<Merchant>('/account/profile', { name }));
      setProfileNotice({ kind: 'ok', text: 'Saved.' });
    } catch (err: any) {
      setProfileNotice({ kind: 'error', text: err.message || 'Could not save.' });
    } finally {
      setSavingProfile(false);
    }
  };

  const changePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingPassword(true);
    setPasswordNotice(null);
    try {
      await api.post('/account/change-password', {
        current_password: currentPassword,
        new_password: newPassword,
      });
      setCurrentPassword('');
      setNewPassword('');
      setPasswordNotice({ kind: 'ok', text: 'Password updated.' });
    } catch (err: any) {
      setPasswordNotice({ kind: 'error', text: err.message || 'Could not update the password.' });
    } finally {
      setSavingPassword(false);
    }
  };

  const exportData = async () => {
    setExporting(true);
    setExportNotice(null);
    try {
      const data = await api.get<unknown>('/account/export');
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'funnelleak-export.json';
      link.click();
      URL.revokeObjectURL(url);
      setExportNotice({ kind: 'ok', text: 'Download started.' });
    } catch (err: any) {
      setExportNotice({ kind: 'error', text: err.message || 'Could not export your data.' });
    } finally {
      setExporting(false);
    }
  };

  const deleteAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    setDeleting(true);
    setDeleteNotice(null);
    try {
      await api.post('/account/delete', { password: deletePassword, confirm_email: confirmEmail });
      logout();
      window.location.assign('/login');
    } catch (err: any) {
      setDeleteNotice({ kind: 'error', text: err.message || 'Could not delete the account.' });
      setDeleting(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-semibold text-slate-900">Settings</h1>
        <p className="mt-1 text-sm text-slate-500">Your account, password and data.</p>
      </div>

      {isDemo && (
        <div role="status" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
          You are in the shared demo, so account settings are read-only. Create your own account to change them.
        </div>
      )}

      <Section title="Profile">
        <form onSubmit={saveProfile} className="space-y-4">
          <div>
            <label htmlFor="settings-name" className="mb-1.5 block text-[13px] font-medium text-slate-700">Store or brand name</label>
            <input id="settings-name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={255}
              disabled={isDemo} className={inputClass} />
          </div>
          <div>
            <label htmlFor="settings-email" className="mb-1.5 block text-[13px] font-medium text-slate-700">Email</label>
            <input id="settings-email" value={merchant.email} disabled className={inputClass} />
            <p className="mt-1 text-xs text-slate-500">
              {merchant.email_verified_at ? 'Confirmed.' : isDemo ? '' : 'Not confirmed yet.'}
            </p>
          </div>
          <button type="submit" disabled={isDemo || savingProfile || !name.trim()} className={primaryButton}>
            {savingProfile ? 'Saving…' : 'Save profile'}
          </button>
          <NoticeLine notice={profileNotice} />
        </form>
      </Section>

      <Section title="Password">
        <form onSubmit={changePassword} className="space-y-4">
          <div>
            <label htmlFor="current-password" className="mb-1.5 block text-[13px] font-medium text-slate-700">Current password</label>
            <input id="current-password" type="password" value={currentPassword} autoComplete="current-password"
              onChange={(e) => setCurrentPassword(e.target.value)} required disabled={isDemo} className={inputClass} />
          </div>
          <div>
            <label htmlFor="new-password" className="mb-1.5 block text-[13px] font-medium text-slate-700">New password</label>
            <input id="new-password" type="password" value={newPassword} autoComplete="new-password" minLength={8}
              onChange={(e) => setNewPassword(e.target.value)} required disabled={isDemo}
              placeholder="At least 8 characters" className={inputClass} />
          </div>
          <button type="submit" disabled={isDemo || savingPassword} className={primaryButton}>
            {savingPassword ? 'Updating…' : 'Update password'}
          </button>
          <NoticeLine notice={passwordNotice} />
        </form>
      </Section>

      <Section
        title="Your data"
        description="Download a copy of your account and what was imported for your stores. Passwords and access tokens are never included."
      >
        <button type="button" onClick={exportData} disabled={exporting}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-800 transition hover:bg-slate-50 disabled:opacity-60">
          <Download className="h-4 w-4" />
          {exporting ? 'Preparing…' : 'Download my data'}
        </button>
        <NoticeLine notice={exportNotice} />
        <p className="mt-4 text-xs text-slate-500">
          See the <Link to="/privacy" className="font-semibold text-blue-600 hover:underline">Privacy Policy</Link> and{' '}
          <Link to="/terms" className="font-semibold text-blue-600 hover:underline">Terms</Link>.
        </p>
      </Section>

      <Section
        danger
        title="Delete account"
        description="Permanently erases your account, connected stores, imported data, recommendations and experiments. This cannot be undone."
      >
        <form onSubmit={deleteAccount} className="space-y-4">
          <div>
            <label htmlFor="confirm-email" className="mb-1.5 block text-[13px] font-medium text-slate-700">
              Type your email ({merchant.email}) to confirm
            </label>
            <input id="confirm-email" value={confirmEmail} onChange={(e) => setConfirmEmail(e.target.value)}
              required disabled={isDemo} autoComplete="off" className={inputClass} />
          </div>
          <div>
            <label htmlFor="delete-password" className="mb-1.5 block text-[13px] font-medium text-slate-700">Password</label>
            <input id="delete-password" type="password" value={deletePassword} autoComplete="current-password"
              onChange={(e) => setDeletePassword(e.target.value)} required disabled={isDemo} className={inputClass} />
          </div>
          <button type="submit"
            disabled={isDemo || deleting || confirmEmail.trim().toLowerCase() !== merchant.email.toLowerCase()}
            className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-rose-700 disabled:opacity-50">
            <Trash2 className="h-4 w-4" />
            {deleting ? 'Deleting…' : 'Delete my account'}
          </button>
          <NoticeLine notice={deleteNotice} />
        </form>
      </Section>
    </div>
  );
};
