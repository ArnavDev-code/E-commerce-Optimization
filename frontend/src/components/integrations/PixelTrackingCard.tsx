import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../../api/client';
import { loadError } from './loadError';

interface PixelConfig {
  shop_domain: string;
  publicly_reachable: boolean;
  events_last_24h: number;
  can_install?: boolean;
  missing_scopes?: string[];
  snippet: string;
}

export const PixelTrackingCard: React.FC = () => {
  const [config, setConfig] = useState<PixelConfig | null>(null);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [notice, setNotice] = useState('');

  const load = useCallback(async () => {
    try {
      setConfig(await api.get<PixelConfig>('/pixel/config'));
      setError('');
    } catch (err) {
      setError(loadError('storefront tracking settings', err));
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const install = async () => {
    setInstalling(true);
    setNotice('');
    setError('');
    try {
      await api.post('/pixel/install');
      setNotice('Tracking is on. Visit your shop and click "Check for events" to confirm.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not turn on tracking.');
    } finally {
      setInstalling(false);
    }
  };

  const copy = async () => {
    if (!config) return;
    try {
      await navigator.clipboard.writeText(config.snippet);
      setCopied(true);
    } catch {
      setError('Copy failed. Select the code and copy it manually.');
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-3">
      <div>
        <h3 className="text-base font-bold text-slate-900">Storefront Tracking</h3>
        <p className="text-xs text-slate-500 mt-1">
          Records product views, add-to-carts and checkouts from your shop, only for shoppers who
          accepted analytics cookies.
        </p>
      </div>

      {error && <p className="text-xs text-rose-600">{error}</p>}
      {notice && <p className="text-xs text-emerald-700">{notice}</p>}

      {config && (
        <>
          {!config.publicly_reachable && (
            <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-3">
              Your shop cannot reach this server yet. Set PUBLIC_API_URL to a public HTTPS address,
              and restart the backend.
            </p>
          )}
          <p className="text-xs text-slate-600">
            {config.shop_domain}: {config.events_last_24h} events received in the last 24 hours.
          </p>
          {config.missing_scopes && config.missing_scopes.length > 0 && (
            <p className="text-xs text-slate-600">
              One-click setup needs extra Shopify permissions ({config.missing_scopes.join(', ')}).
              Reconnect Shopify above to grant them, or use the manual steps below.
            </p>
          )}
          <div className="flex gap-2">
            <button
              type="button"
              onClick={install}
              disabled={installing || !config.can_install || !config.publicly_reachable}
              className="text-xs font-semibold px-3 py-2 rounded-lg bg-slate-900 text-white disabled:opacity-40"
            >
              {installing ? 'Turning on…' : 'Turn on tracking'}
            </button>
            <button type="button" onClick={load} className="text-xs font-semibold px-3 py-2 rounded-lg border border-slate-200">
              Check for events
            </button>
          </div>
          <details className="text-xs text-slate-600">
            <summary className="cursor-pointer font-semibold">Set it up by hand instead</summary>
            <p className="mt-2">
              In Shopify Admin, open Settings → Customer events, add a custom pixel, paste this code,
              then connect it.
            </p>
            <pre className="text-[11px] bg-slate-50 border border-slate-200 rounded-lg p-3 max-h-40 overflow-auto mt-2">
              {config.snippet}
            </pre>
            <button type="button" onClick={copy} className="mt-2 text-xs font-semibold px-3 py-2 rounded-lg border border-slate-200">
              {copied ? 'Copied' : 'Copy code'}
            </button>
          </details>
        </>
      )}
    </div>
  );
};
