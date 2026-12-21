import React, { useState, useEffect, useCallback } from 'react';
import { api } from '../../api/client';
import { MixpanelConnectionStatus, MixpanelSyncResponse } from '../../types';
import {
  AlertCircle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  KeyRound,
  RefreshCw,
  Shield,
  Trash2,
  X,
} from 'lucide-react';

const REGIONS = [
  { label: 'United States (mixpanel.com)', value: 'us' },
  { label: 'European Union (eu.mixpanel.com)', value: 'eu' },
  { label: 'India (in.mixpanel.com)', value: 'in' },
];

const STAGE_LABELS: Record<string, string> = {
  page_views: 'page views',
  product_views: 'product views',
  add_to_carts: 'add to cart',
  checkouts: 'checkout',
  purchases: 'purchases',
};

export const MixpanelIntegrationCard: React.FC = () => {
  const [status, setStatus] = useState<MixpanelConnectionStatus | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(true);

  const [showModal, setShowModal] = useState(false);
  const [username, setUsername] = useState('');
  const [secret, setSecret] = useState('');
  const [projectId, setProjectId] = useState('');
  const [projectName, setProjectName] = useState('');
  const [region, setRegion] = useState('us');
  const [connecting, setConnecting] = useState(false);

  const [syncing, setSyncing] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    setLoadingStatus(true);
    try {
      setStatus(await api.get<MixpanelConnectionStatus>('/integrations/mixpanel/status'));
    } catch {
      setStatus(null);
    } finally {
      setLoadingStatus(false);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
  }, [fetchStatus]);

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    setConnecting(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await api.post<MixpanelConnectionStatus>('/integrations/mixpanel/connect', {
        service_account_username: username.trim(),
        service_account_secret: secret.trim(),
        project_id: projectId.trim(),
        project_name: projectName.trim() || undefined,
        region,
      });
      setStatus(res);
      setSecret('');
      setShowModal(false);
      setSuccessMsg('Mixpanel credentials validated and encrypted. Run a sync to import funnel events.');
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to validate Mixpanel credentials.');
    } finally {
      setConnecting(false);
    }
  };

  const handleSync = async () => {
    setSyncing(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await api.post<MixpanelSyncResponse>('/integrations/mixpanel/sync', {
        days: 30,
        incremental: Boolean(status?.last_sync_at),
      });
      if (res.success) setSuccessMsg(res.message);
      else setErrorMsg(res.error || res.message);
      await fetchStatus();
    } catch (err: any) {
      setErrorMsg(err.message || 'Mixpanel synchronization failed.');
    } finally {
      setSyncing(false);
    }
  };

  const handleDisconnect = async () => {
    setDisconnecting(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      await api.post('/integrations/mixpanel/disconnect');
      setStatus(null);
      setSuccessMsg('Mixpanel disconnected and credentials cleared.');
      await fetchStatus();
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to disconnect Mixpanel.');
    } finally {
      setDisconnecting(false);
    }
  };

  const isConnected = status?.is_connected ?? false;
  const tracked = (status?.tracked_stages ?? []).map((s) => STAGE_LABELS[s] ?? s);
  const inputClass =
    'w-full text-xs p-2.5 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500';

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
      <div className="p-5 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2.5 bg-violet-50 text-violet-600 rounded-xl border border-violet-200">
            <BarChart3 className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-slate-900">Mixpanel Analytics</h2>
              {loadingStatus ? (
                <span className="text-[11px] text-slate-400">Checking…</span>
              ) : isConnected ? (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-700 border border-emerald-200">
                  <CheckCircle2 className="w-3 h-3" /> Connected
                </span>
              ) : (
                <span className="text-[10px] font-bold uppercase bg-slate-100 text-slate-500 px-2 py-0.5 rounded-full border border-slate-200">
                  Optional · Not Connected
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Import product views, add-to-cart and checkout events from Mixpanel with a read-only Service Account.
              Shopify remains authoritative for revenue.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {isConnected ? (
            <>
              <button
                onClick={handleSync}
                disabled={syncing}
                className="inline-flex items-center gap-1.5 bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-3 py-2 rounded-lg shadow-sm transition disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
                {syncing ? 'Syncing…' : 'Sync Now'}
              </button>
              <button
                onClick={handleDisconnect}
                disabled={disconnecting}
                title="Disconnect Mixpanel"
                className="inline-flex items-center gap-1 border border-slate-200 text-slate-500 hover:bg-rose-50 hover:text-rose-600 text-xs font-semibold px-2.5 py-2 rounded-lg transition disabled:opacity-50"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </>
          ) : (
            <button
              onClick={() => setShowModal(true)}
              className="inline-flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold px-3 py-2 rounded-lg shadow-sm transition"
            >
              <KeyRound className="w-3.5 h-3.5" />
              Connect Mixpanel
            </button>
          )}
        </div>
      </div>

      {successMsg && (
        <div className="mx-5 mt-4 p-3 bg-emerald-50 border border-emerald-200 rounded-lg flex items-center gap-2 text-xs text-emerald-800 font-medium">
          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          {successMsg}
        </div>
      )}
      {errorMsg && (
        <div className="mx-5 mt-4 p-3 bg-rose-50 border border-rose-200 rounded-lg flex items-center gap-2 text-xs text-rose-800 font-medium">
          <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
          {errorMsg}
        </div>
      )}

      {isConnected && (
        <div className="p-5 grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
            <span className="text-[10px] uppercase font-bold text-slate-500 block">Project</span>
            <span className="text-xs font-bold text-slate-800 mt-0.5 block truncate">
              {status?.provider_property_name ?? '—'}
            </span>
            <span className="text-[10px] text-slate-400 font-mono block mt-0.5 truncate">
              #{status?.provider_property_id} · {(status?.region ?? 'us').toUpperCase()}
            </span>
          </div>

          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
            <span className="text-[10px] uppercase font-bold text-slate-500 block">Last Synced</span>
            <span className="text-xs font-bold text-slate-800 mt-0.5 block">
              {status?.last_sync_at ? new Date(status.last_sync_at).toLocaleString() : 'Never synced'}
            </span>
            {status?.last_sync_error ? (
              <span className="text-[10px] text-rose-500 mt-0.5 block">{status.last_sync_error}</span>
            ) : (
              status?.last_sync_at && (
                <span className="text-[10px] text-slate-400 mt-0.5 block">
                  {tracked.length > 0 ? `Tracking: ${tracked.join(', ')}` : 'No funnel events found'}
                </span>
              )
            )}
          </div>

          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
            <span className="text-[10px] uppercase font-bold text-slate-500 block">Credential Security</span>
            <span className="text-xs font-bold text-emerald-700 mt-0.5 flex items-center gap-1.5">
              <Shield className="w-3.5 h-3.5" /> Encrypted at Rest
            </span>
            <span className="text-[10px] text-slate-400 mt-0.5 block truncate">
              Service Account · {status?.service_account_username}
            </span>
          </div>
        </div>
      )}

      {!isConnected && !loadingStatus && (
        <div className="p-6 text-center space-y-2">
          <BarChart3 className="w-8 h-8 text-slate-300 mx-auto" />
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Already tracking your storefront in Mixpanel? Connect a read-only Service Account to compare
            product views, add-to-carts and checkouts with your Shopify orders.
          </p>
        </div>
      )}

      {showModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden max-h-[90vh] overflow-y-auto">
            <div className="p-6 border-b border-slate-100 flex items-start justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900">Connect Mixpanel</h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Credentials are checked against your project and encrypted before storage.
                </p>
              </div>
              <button onClick={() => setShowModal(false)} aria-label="Close" className="text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleConnect} className="p-6 space-y-4">
              <details className="text-[11px] text-slate-500 bg-slate-50 border border-slate-200 rounded-lg p-3">
                <summary className="cursor-pointer font-semibold text-slate-700">Where do I find these?</summary>
                <ol className="list-decimal ml-4 mt-2 space-y-1">
                  <li>In Mixpanel, open Organization Settings → Service Accounts and add one with the <b>Analyst</b> role on your project.</li>
                  <li>Copy the username and the secret (the secret is shown only once).</li>
                  <li>The project ID is under Project Settings → Overview.</li>
                  <li>Pick the region your project lives in (shown in your Mixpanel URL).</li>
                </ol>
              </details>

              <div>
                <label htmlFor="mp-username" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Service Account Username
                </label>
                <input
                  id="mp-username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  required
                  autoComplete="off"
                  className={`${inputClass} font-mono`}
                />
              </div>

              <div>
                <label htmlFor="mp-secret" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Service Account Secret
                </label>
                <input
                  id="mp-secret"
                  type="password"
                  value={secret}
                  onChange={(e) => setSecret(e.target.value)}
                  required
                  minLength={8}
                  autoComplete="off"
                  className={`${inputClass} font-mono`}
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="mp-project" className="block text-xs font-semibold text-slate-700 mb-1.5">
                    Project ID
                  </label>
                  <input
                    id="mp-project"
                    value={projectId}
                    onChange={(e) => setProjectId(e.target.value)}
                    required
                    inputMode="numeric"
                    pattern="[0-9]+"
                    placeholder="3456789"
                    className={`${inputClass} font-mono`}
                  />
                </div>
                <div>
                  <label htmlFor="mp-name" className="block text-xs font-semibold text-slate-700 mb-1.5">
                    Label (optional)
                  </label>
                  <input
                    id="mp-name"
                    value={projectName}
                    onChange={(e) => setProjectName(e.target.value)}
                    placeholder="My store"
                    className={inputClass}
                  />
                </div>
              </div>

              <div>
                <label htmlFor="mp-region" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Data region
                </label>
                <select
                  id="mp-region"
                  value={region}
                  onChange={(e) => setRegion(e.target.value)}
                  className={`${inputClass} bg-white`}
                >
                  {REGIONS.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowModal(false)}
                  className="px-4 py-2 border border-slate-200 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={connecting || !username.trim() || !secret.trim() || !projectId.trim()}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-semibold shadow-sm transition disabled:opacity-50 flex items-center gap-1.5"
                >
                  {connecting ? 'Validating…' : 'Validate & Connect'}
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
