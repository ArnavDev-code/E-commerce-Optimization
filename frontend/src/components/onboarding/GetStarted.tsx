import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Check, X } from 'lucide-react';
import { DashboardOverviewResponse } from '../../types';

const DISMISS_KEY = 'funnelleak_getting_started_dismissed';
const ANALYTICS_PROVIDERS = ['ga4', 'posthog', 'mixpanel'];

export interface Step {
  id: string;
  title: string;
  detail: string;
  to: string;
  cta: string;
  done: boolean;
}

export function buildSteps(data: DashboardOverviewResponse): Step[] {
  const shopify = data.integrations.find((item) => item.provider === 'shopify');
  // Visitor data counts if a source is connected or has already delivered numbers for this period.
  const hasTraffic =
    data.integrations.some((item) => ANALYTICS_PROVIDERS.includes(item.provider) && item.is_connected) ||
    data.data_coverage.available_sources.some((source) => source === 'pixel' || ANALYTICS_PROVIDERS.includes(source));
  return [
    {
      id: 'shopify',
      title: 'Connect your Shopify store',
      detail: 'Orders, products and inventory are the base for everything else.',
      to: '/integrations',
      cta: 'Connect Shopify',
      done: Boolean(shopify?.is_connected),
    },
    {
      id: 'import',
      title: 'Import your store data',
      detail: 'The first sync pulls 60 days of orders and your catalog.',
      to: '/integrations',
      cta: 'Sync now',
      done: Boolean(shopify?.data_available),
    },
    {
      id: 'traffic',
      title: 'Add visitor data',
      detail: 'Turn on tracking or connect GA4, PostHog or Mixpanel to see where shoppers drop off.',
      to: '/integrations',
      cta: 'Add a source',
      done: hasTraffic,
    },
    {
      id: 'leaks',
      title: 'Review your first leak and recommendation',
      detail: 'Leaks are ranked by revenue at stake, each with a suggested fix.',
      to: data.top_recommendations.length > 0 ? '/recommendations' : '/leaks',
      cta: 'See what we found',
      done: data.top_recommendations.length > 0,
    },
  ];
}

export const GetStarted: React.FC<{ data: DashboardOverviewResponse }> = ({ data }) => {
  const [dismissed, setDismissed] = useState(() => localStorage.getItem(DISMISS_KEY) === '1');
  const steps = buildSteps(data);
  const remaining = steps.filter((step) => !step.done);

  const next = remaining[0];
  if (data.is_demo || dismissed || !next) return null;

  return (
    <section aria-label="Getting started" className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="font-display text-lg font-semibold text-slate-900">Get started</h2>
          <p className="mt-0.5 text-sm text-slate-500">
            {steps.length - remaining.length} of {steps.length} done. Next: {next.title.toLowerCase()}.
          </p>
        </div>
        <button
          type="button"
          aria-label="Hide getting started"
          onClick={() => {
            localStorage.setItem(DISMISS_KEY, '1');
            setDismissed(true);
          }}
          className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-100" aria-hidden>
        <div
          className="h-full rounded-full bg-blue-600 transition-all"
          style={{ width: `${((steps.length - remaining.length) / steps.length) * 100}%` }}
        />
      </div>

      <ol className="mt-4 divide-y divide-slate-100">
        {steps.map((step) => (
          <li key={step.id} className="flex items-center gap-3 py-3">
            <span
              className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border text-xs ${
                step.done ? 'border-emerald-500 bg-emerald-500 text-white' : 'border-slate-300 text-transparent'
              }`}
              aria-label={step.done ? 'Done' : 'Not done'}
            >
              <Check className="h-3.5 w-3.5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className={`text-sm font-medium ${step.done ? 'text-slate-400 line-through' : 'text-slate-900'}`}>
                {step.title}
              </p>
              {!step.done && <p className="text-xs text-slate-500">{step.detail}</p>}
            </div>
            {!step.done && step.id === next.id && (
              <Link
                to={step.to}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-slate-800"
              >
                {step.cta}
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
};
