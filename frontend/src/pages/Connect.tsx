import React, { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { AlertCircle } from 'lucide-react';
import { api } from '../api/client';

interface AuthorizeResponse {
  authorization_url: string;
  shop: string;
}

/** Landing page for installs started from Shopify: starts the authorization for the shop in the link. */
export const Connect: React.FC = () => {
  const [params] = useSearchParams();
  const shop = params.get('shop') ?? '';
  const [error, setError] = useState<string | null>(shop ? null : 'No store was given in this link.');
  const started = useRef(false);

  useEffect(() => {
    if (!shop || started.current) return;
    started.current = true;
    api
      .post<AuthorizeResponse>('/shopify/oauth/authorize', { shop })
      .then((res) => window.location.assign(res.authorization_url))
      .catch((err: any) => setError(err.message || 'Could not start the Shopify connection.'));
  }, [shop]);

  if (error) {
    return (
      <div className="mx-auto max-w-md pt-10">
        <div role="alert" className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
        <p className="mt-4 text-sm text-slate-500">
          You can also connect from <Link to="/integrations" className="font-semibold text-blue-600 hover:underline">Integrations</Link>.
        </p>
      </div>
    );
  }
  return (
    <p role="status" className="pt-10 text-center text-sm text-slate-500">
      Connecting <strong className="text-slate-800">{shop}</strong> to Shopify…
    </p>
  );
};
