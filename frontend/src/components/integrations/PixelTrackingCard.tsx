import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../../api/client';
import { loadError } from './loadError';

interface PixelConfig {
  shop_domain: string;
  publicly_reachable: boolean;
  events_last_24h: number;
  snippet: string;
}

export const PixelTrackingCard: React.FC = () => {
  const [config, setConfig] = useState<PixelConfig | null>(null);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);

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
          Records product views, add-to-carts and checkouts from your shop. In Shopify Admin, open
          Settings → Customer events, add a custom pixel, paste this code, then connect it.
        </p>
      </div>

      {error && <p className="text-xs text-rose-600">{error}</p>}

      {config && (
        <>
          {!config.publicly_reachable && (
            <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-3">
              Your shop cannot reach this server yet. Set PUBLIC_API_URL to a public HTTPS address,
              restart the backend, and copy the code again.
            </p>
          )}
          <p className="text-xs text-slate-600">
            {config.shop_domain}: {config.events_last_24h} events received in the last 24 hours.
          </p>
          <pre className="text-[11px] bg-slate-50 border border-slate-200 rounded-lg p-3 max-h-40 overflow-auto">
            {config.snippet}
          </pre>
          <div className="flex gap-2">
            <button type="button" onClick={copy} className="text-xs font-semibold px-3 py-2 rounded-lg bg-slate-900 text-white">
              {copied ? 'Copied' : 'Copy code'}
            </button>
            <button type="button" onClick={load} className="text-xs font-semibold px-3 py-2 rounded-lg border border-slate-200">
              Check for events
            </button>
          </div>
        </>
      )}
    </div>
  );
};
