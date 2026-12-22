import React from 'react';

/** A funnel with one drop falling out of it: the product in one shape. */
export const BrandMark: React.FC<{ className?: string }> = ({ className = 'w-9 h-9' }) => (
  <svg viewBox="0 0 36 36" className={className} role="img" aria-label="FunnelLeak AI" fill="none">
    <rect width="36" height="36" rx="10" className="fill-slate-900" />
    <path d="M8 9.5h20l-7.4 8.4v5.1l-5.2 2.6v-7.7L8 9.5z" fill="#fff" />
    <path d="M26.5 22.2c1.5 1.9 2.3 3.1 2.3 4.2a2.3 2.3 0 1 1-4.6 0c0-1.1.8-2.3 2.3-4.2z" fill="#6f7bfb" />
  </svg>
);
