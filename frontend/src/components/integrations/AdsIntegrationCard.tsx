import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../../api/client';
import {
  AdsAccountSummary,
  AdsConnectionStatus,
  AdsProvider,
} from '../../types';
import {
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  Megaphone,
  RefreshCw,
  Shield,
  Trash2,
} from 'lucide-react';

interface AdsIntegrationCardProps {
  provider: AdsProvider;
  title: string;
  description: string;
}

interface RawAdsAccount {
  customer_id?: string;
  ad_account_id?: string;
  descriptive_name?: string;
  name?: string;
  currency_code?: string;
  currency?: string;
  time_zone?: string | null;
  timezone_name?: string | null;
  is_manager?: boolean;
  login_customer_id?: string | null;
}

interface RawAdsAccountsResponse {
  accounts: RawAdsAccount[];
  warnings?: string[];
}

export const AdsIntegrationCard: React.FC<AdsIntegrationCardProps> = ({
  provider,
  title,
  description,
}) => {
  const [status, setStatus] = useState<AdsConnectionStatus | null>(null);
  const [accounts, setAccounts] = useState<AdsAccountSummary[]>([]);
  const [accountId, setAccountId] = useState('');
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [discoveryWarning, setDiscoveryWarning] = useState<string | null>(null);

  const basePath = `/integrations/${provider.replace('_', '-')}`;

  const fetchStatus = useCallback(async () => {
    setLoading(true);
    try {
      const current = await api.get<AdsConnectionStatus>(`${basePath}/status`);
      setStatus(current);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to load ${title} status.`);
    } finally {
      setLoading(false);
    }
  }, [basePath, title]);

  useEffect(() => {
    void fetchStatus();
  }, [fetchStatus]);

  const handleConnect = async () => {
    setConnecting(true);
    setError(null);
    try {
      const result = await api.get<{ auth_url: string }>(`${basePath}/connect`);
      window.location.href = result.auth_url;
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to connect ${title}.`);
      setConnecting(false);
    }
  };

  const handleLoadAccounts = async () => {
    setError(null);
    setDiscoveryWarning(null);
    setSelecting(true);
    try {
      const result = await api.get<RawAdsAccountsResponse>(`${basePath}/accounts`);
      const discovered = result.accounts.map((account) => ({
        account_id: String(account.customer_id ?? account.ad_account_id ?? ''),
        name: String(account.descriptive_name ?? account.name ?? 'Advertising account'),
        currency: String(account.currency_code ?? account.currency ?? 'USD'),
        timezone_name: account.time_zone ?? account.timezone_name ?? null,
        is_manager: account.is_manager ?? false,
        login_customer_id: account.login_customer_id ?? null,
      }));
      const firstSelectable = discovered.find((account) => !account.is_manager);
      setAccounts(discovered);
      setAccountId(firstSelectable?.account_id ?? '');
      if (result.warnings?.length) {
        setDiscoveryWarning(result.warnings.join(' '));
      } else if (discovered.length > 0 && !firstSelectable) {
        setDiscoveryWarning('Only manager accounts were found. Connect an account with direct client ad accounts to sync metrics.');
      }
      if (discovered.length === 0) {
        setDiscoveryWarning('No accessible advertising accounts were found.');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to load ${title} accounts.`);
    } finally {
      setSelecting(false);
    }
  };

  const selectedAccount = accounts.find((account) => account.account_id === accountId);

  const handleSelectAccount = async () => {
    if (!selectedAccount || selectedAccount.is_manager) return;
    setError(null);
    try {
      const payload =
        provider === 'google_ads'
          ? {
              customer_id: selectedAccount.account_id,
              descriptive_name: selectedAccount.name,
              currency_code: selectedAccount.currency,
              time_zone: selectedAccount.timezone_name,
              login_customer_id: selectedAccount.login_customer_id,
            }
          : {
              ad_account_id: selectedAccount.account_id,
              name: selectedAccount.name,
              currency: selectedAccount.currency,
              timezone_name: selectedAccount.timezone_name,
            };
      const updated = await api.post<AdsConnectionStatus>(`${basePath}/select-account`, payload);
      setStatus(updated);
      setAccounts([]);
      setMessage(`${selectedAccount.name} selected.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to select ${title} account.`);
    }
  };

  const handleSync = async () => {
    setSyncing(true);
    setError(null);
    setMessage(null);
    try {
      const result = await api.post<{ success: boolean; message: string; error?: string | null }>(
        `${basePath}/sync`,
        { days: 30, incremental: Boolean(status?.last_sync_at) }
      );
      if (result.success) setMessage(result.message);
      else setError(result.error || result.message);
      await fetchStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : `${title} synchronization failed.`);
    } finally {
      setSyncing(false);
    }
  };

  const handleDisconnect = async () => {
    if (!window.confirm(`Disconnect ${title}? Stored credentials will be cleared.`)) return;
    setDisconnecting(true);
    setError(null);
    setMessage(null);
    try {
      await api.post(`${basePath}/disconnect`);
      setAccounts([]);
      setMessage(`${title} disconnected and credentials cleared.`);
      await fetchStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Failed to disconnect ${title}.`);
    } finally {
      setDisconnecting(false);
    }
  };

  const isConnected = status?.is_connected ?? false;
  const needsReconnect = status?.token_expired ?? false;
  const hasAccount = Boolean(status?.provider_property_id);

  return (
    <section className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
      <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-xl border border-indigo-200">
            <Megaphone className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="text-base font-bold text-slate-900">{title}</h2>
              {loading ? (
                <span className="text-[11px] text-slate-400">Checking…</span>
              ) : isConnected ? (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-700 border border-emerald-200">
                  <CheckCircle2 className="w-3 h-3" /> Connected
                </span>
              ) : needsReconnect ? (
                <span className="text-[10px] font-bold uppercase bg-amber-100 text-amber-700 px-2 py-0.5 rounded-full border border-amber-200">
                  Reconnect required
                </span>
              ) : (
                <span className="text-[10px] font-bold uppercase bg-slate-100 text-slate-500 px-2 py-0.5 rounded-full border border-slate-200">
                  Optional · Not connected
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 mt-1">{description}</p>
            {isConnected && (
              <div className="text-xs text-slate-600 mt-2">
                <span className="font-semibold">{status?.provider_property_name || 'Account not selected'}</span>
                {status?.currency_code && <span> · {status.currency_code}</span>}
                {status?.last_sync_at && (
                  <span> · Last sync {new Date(status.last_sync_at).toLocaleString()}</span>
                )}
              </div>
            )}
          </div>
        </div>

        <div className="flex flex-wrap gap-2 shrink-0">
          {!isConnected ? (
            <button
              onClick={handleConnect}
              disabled={connecting || loading}
              className="inline-flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold px-3 py-2 rounded-lg disabled:opacity-50"
            >
              <ExternalLink className="w-3.5 h-3.5" />
              {connecting
                ? 'Redirecting…'
                : `${needsReconnect ? 'Reconnect' : 'Connect'} ${title}`}
            </button>
          ) : (
            <>
              {!hasAccount ? (
                <button
                  onClick={handleLoadAccounts}
                  disabled={selecting}
                  className="text-xs font-semibold px-3 py-2 rounded-lg bg-indigo-600 text-white disabled:opacity-50"
                >
                  {selecting ? 'Loading accounts…' : 'Select account'}
                </button>
              ) : (
                <>
                  <button
                    onClick={handleSync}
                    disabled={syncing}
                    className="inline-flex items-center gap-1.5 bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-3 py-2 rounded-lg disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
                    {syncing ? 'Syncing…' : 'Sync Now'}
                  </button>
                  <button
                    onClick={handleLoadAccounts}
                    disabled={selecting}
                    className="text-xs font-semibold px-3 py-2 rounded-lg border border-slate-200 text-slate-600 disabled:opacity-50"
                  >
                    Change account
                  </button>
                </>
              )}
              <button
                onClick={handleDisconnect}
                disabled={disconnecting}
                className="inline-flex items-center gap-1 border border-slate-200 text-slate-500 hover:bg-rose-50 hover:text-rose-600 text-xs font-semibold px-2.5 py-2 rounded-lg disabled:opacity-50"
              >
                <Trash2 className="w-3.5 h-3.5" />
                Disconnect
              </button>
            </>
          )}
        </div>
      </div>

      {accounts.length > 0 && (
        <div className="px-5 pb-5 flex flex-wrap items-center gap-2">
          <select
            value={accountId}
            onChange={(event) => setAccountId(event.target.value)}
            className="min-w-64 text-xs border border-slate-200 rounded-lg px-3 py-2 bg-white"
            aria-label={`Select ${title} account`}
          >
            {accountId === '' && (
              <option value="" disabled>
                Select an advertising account…
              </option>
            )}
            {accounts.map((account) => (
              <option key={account.account_id} value={account.account_id} disabled={account.is_manager}>
                {account.name} · {account.account_id} · {account.currency}
                {account.is_manager ? ' · Manager (cannot sync directly)' : ''}
              </option>
            ))}
          </select>
          <button
            onClick={handleSelectAccount}
            disabled={!selectedAccount || selectedAccount.is_manager}
            className="text-xs font-semibold px-3 py-2 rounded-lg bg-slate-800 text-white disabled:opacity-50"
          >
            Use account
          </button>
        </div>
      )}

      {(error || message || discoveryWarning || status?.last_sync_error) && (
        <div className="px-5 pb-4 space-y-2">
          {error && (
            <p role="alert" className="flex items-center gap-2 text-xs text-rose-700">
              <AlertCircle className="w-4 h-4 shrink-0" /> {error}
            </p>
          )}
          {message && <p className="text-xs text-emerald-700">{message}</p>}
          {discoveryWarning && (
            <p role="status" className="text-xs text-amber-700">{discoveryWarning}</p>
          )}
          {status?.last_sync_error && <p className="text-xs text-rose-700">{status.last_sync_error}</p>}
          <p className="flex items-center gap-1 text-[10px] text-slate-500">
            <Shield className="w-3 h-3" /> Read-only advertising access; campaign settings and budgets are never changed.
          </p>
        </div>
      )}
    </section>
  );
};
