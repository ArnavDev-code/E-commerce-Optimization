import React, { useEffect, useState } from 'react';
import { api } from '../api/client';

interface Suggestion {
  id: string;
  source: string;
  title: string;
  found: string;
  action: string;
  products: string[];
  as_of: string | null;
}

const SOURCES: Record<string, string> = { klaviyo: 'Klaviyo', judgeme: 'Judge.me', clarity: 'Microsoft Clarity' };

export const AppSuggestions: React.FC = () => {
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    api
      .get<{ suggestions?: Suggestion[] }>('/integrations/apps/suggestions')
      .then((data) => setSuggestions(data.suggestions ?? []))
      .catch(() => setFailed(true));
  }, []);

  if (failed) {
    return <p className="text-xs text-rose-600">Could not load suggestions from your connected apps.</p>;
  }
  if (!suggestions.length) return null;

  return (
    <section className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm space-y-3">
      <div>
        <h2 className="text-sm font-bold text-slate-900">From your connected apps</h2>
        <p className="text-xs text-slate-500 mt-1">
          Gaps found in your app settings and data. These do not depend on shop traffic.
        </p>
      </div>
      <ul className="divide-y divide-slate-100">
        {suggestions.map((item) => (
          <li key={item.id} className="py-3 space-y-1">
            <h3 className="text-sm font-semibold text-slate-900">{item.title}</h3>
            <p className="text-xs text-slate-600">{item.found}</p>
            <p className="text-xs text-slate-800">{item.action}</p>
            {item.products.length > 0 && (
              <details className="text-xs text-slate-500">
                <summary className="cursor-pointer">Show products</summary>
                <ul className="list-disc pl-4 mt-1">
                  {item.products.map((product, index) => (
                    <li key={`${product}-${index}`}>{product}</li>
                  ))}
                </ul>
              </details>
            )}
            <p className="text-[11px] text-slate-400">
              {SOURCES[item.source] ?? item.source}
              {item.as_of ? ` · as of ${item.as_of}` : ''}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
};
