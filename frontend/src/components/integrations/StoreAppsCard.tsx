import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../../api/client';
import { loadError } from './loadError';

interface StoreApp {
  provider: string;
  name: string;
  is_connected: boolean;
  last_sync_at: string | null;
  last_sync_error: string | null;
  findings: string[];
}

const HELP: Record<string, { about: string; key: string }> = {
  klaviyo: {
    about: 'Checks which email automations are live, such as abandoned cart and welcome.',
    key: 'Klaviyo → Settings → API keys → Create a private key with read-only access to Flows.',
  },
  judgeme: {
    about: 'Reads review counts and ratings for each product. Connect Shopify first.',
    key: 'Judge.me app → Settings → Integrations → Judge.me API → private token.',
  },
  clarity: {
    about: 'Reads rage clicks, dead clicks and scroll depth on product pages (last 3 days).',
    key: 'Clarity → Settings → Data Export → Generate new API token.',
  },
};

const StoreAppRow: React.FC<{ app: StoreApp; onChange: (app: StoreApp) => void }> = ({ app, onChange }) => {
  const [apiKey, setApiKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const run = async (action: string, body?: object) => {
    setBusy(true);
    setError('');
    try {
      onChange(await api.post<StoreApp>(`/integrations/apps/${app.provider}/${action}`, body));
      setApiKey('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed.');
    } finally {
      setBusy(false);
    }
  };

  const help = HELP[app.provider];
  const button = 'text-xs font-semibold px-3 py-2 rounded-lg disabled:opacity-50';

  return (
    <div className="border-t border-slate-100 pt-4 space-y-2">
      <div className="flex items-center justify-between">
        <h4 className="text-sm font-bold text-slate-900">{app.name}</h4>
        <span className={`text-xs font-semibold ${app.is_connected ? 'text-emerald-600' : 'text-slate-400'}`}>
          {app.is_connected ? 'Connected' : 'Not connected'}
        </span>
      </div>
      <p className="text-xs text-slate-500">{help?.about}</p>

      {app.is_connected ? (
        <>
          {app.findings.length > 0 && (
            <ul className="text-xs text-slate-700 list-disc pl-4 space-y-1">
              {app.findings.map((finding) => (
                <li key={finding}>{finding}</li>
              ))}
            </ul>
          )}
          {app.last_sync_at && (
            <p className="text-[11px] text-slate-400">Last synced {new Date(app.last_sync_at).toLocaleString()}</p>
          )}
          <div className="flex gap-2">
            <button type="button" disabled={busy} onClick={() => run('sync')} className={`${button} bg-slate-900 text-white`}>
              {busy ? 'Working…' : 'Sync now'}
            </button>
            <button type="button" disabled={busy} onClick={() => run('disconnect')} className={`${button} border border-slate-200`}>
              Disconnect
            </button>
          </div>
        </>
      ) : (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            run('connect', { api_key: apiKey });
          }}
        >
          <p className="text-[11px] text-slate-400">{help?.key}</p>
          <div className="flex gap-2">
            <input
              type="password"
              autoComplete="off"
              aria-label={`${app.name} API key`}
              placeholder="API key"
              value={apiKey}
              onChange={(event) => setApiKey(event.target.value)}
              className="flex-1 text-xs border border-slate-200 rounded-lg px-3 py-2"
            />
            <button type="submit" disabled={busy || apiKey.trim().length < 4} className={`${button} bg-slate-900 text-white`}>
              {busy ? 'Checking…' : 'Connect'}
            </button>
          </div>
        </form>
      )}

      {(error || app.last_sync_error) && <p className="text-xs text-rose-600">{error || app.last_sync_error}</p>}
    </div>
  );
};

export const StoreAppsCard: React.FC = () => {
  const [apps, setApps] = useState<StoreApp[]>([]);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      setApps((await api.get<{ apps: StoreApp[] }>('/integrations/apps')).apps);
    } catch (err) {
      setError(loadError('store apps', err));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
      <div>
        <h3 className="text-base font-bold text-slate-900">Store Apps</h3>
        <p className="text-xs text-slate-500 mt-1">
          Connect the apps your shop already uses. Their summaries are added to the evidence behind recommendations.
        </p>
      </div>
      {error && <p className="text-xs text-rose-600">{error}</p>}
      {apps.map((app) => (
        <StoreAppRow
          key={app.provider}
          app={app}
          onChange={(updated) => setApps((list) => list.map((a) => (a.provider === updated.provider ? updated : a)))}
        />
      ))}
    </div>
  );
};
