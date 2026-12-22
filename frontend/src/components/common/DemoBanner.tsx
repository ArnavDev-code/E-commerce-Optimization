import React from 'react';
import { useAuth } from '../../context/AuthContext';
import { ArrowRight } from 'lucide-react';
import { Link } from 'react-router-dom';

export const DemoBanner: React.FC = () => {
  const { isDemo } = useAuth();
  if (!isDemo) return null;

  return (
    <div className="flex items-center justify-between gap-3 bg-slate-900 px-4 py-2 text-xs text-slate-200 md:px-8">
      <p className="flex min-w-0 items-center gap-2">
        <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-400" aria-hidden />
        <span className="truncate">
          <strong className="font-semibold text-white">Demo store.</strong> Simulated Shopify and storefront data with
          deliberate conversion leaks.
        </span>
      </p>
      <Link
        to="/integrations"
        className="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-white px-3 py-1 font-semibold text-slate-900 transition hover:bg-slate-100"
      >
        Connect your store
        <ArrowRight className="h-3.5 w-3.5" />
      </Link>
    </div>
  );
};
