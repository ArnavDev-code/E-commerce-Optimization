import React, { useEffect, useState } from 'react';
import { Mail, MousePointerClick, Star, Lightbulb } from 'lucide-react';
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

const SOURCE_ICONS: Record<string, React.ReactNode> = {
  klaviyo: <Mail className="h-4 w-4" />,
  judgeme: <Star className="h-4 w-4" />,
  clarity: <MousePointerClick className="h-4 w-4" />,
};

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
    <section aria-label="From your connected apps" className="space-y-3">
      <div>
        <h2 className="font-display text-base font-semibold text-slate-900">From your connected apps</h2>
        <p className="mt-0.5 text-xs text-slate-500">
          Gaps found in your app settings and data. These do not depend on shop traffic.
        </p>
      </div>
      <ul className="grid gap-3 md:grid-cols-2">
        {suggestions.map((item) => (
          <li key={item.id} className="flex flex-col gap-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="flex items-start gap-3">
              <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-blue-600">
                {SOURCE_ICONS[item.source] ?? <Lightbulb className="h-4 w-4" />}
              </span>
              <div className="min-w-0">
                <h3 className="text-sm font-semibold text-slate-900">{item.title}</h3>
                <p className="mt-1 text-xs leading-relaxed text-slate-500">{item.found}</p>
              </div>
            </div>
            <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-800">
              <span className="font-semibold">Do this: </span>
              {item.action}
            </p>
            {item.products.length > 0 && (
              <details className="text-xs text-slate-500">
                <summary className="cursor-pointer font-medium text-slate-600">Show products ({item.products.length})</summary>
                <ul className="mt-1 list-disc pl-4">
                  {item.products.map((product, index) => (
                    <li key={`${product}-${index}`}>{product}</li>
                  ))}
                </ul>
              </details>
            )}
            <p className="mt-auto text-[11px] text-slate-400">
              {SOURCES[item.source] ?? item.source}
              {item.as_of ? ` · as of ${item.as_of}` : ''}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
};
