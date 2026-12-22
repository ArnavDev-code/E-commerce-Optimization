import React from 'react';
import { LucideIcon, TrendingDown, TrendingUp } from 'lucide-react';

interface MetricCardProps {
  title: string;
  value: string;
  subtitle?: string;
  change?: string;
  isPositive?: boolean;
  icon: LucideIcon;
  variant?: 'default' | 'danger' | 'warning' | 'success';
}

const STYLES = {
  default: { bar: 'bg-slate-200', icon: 'text-slate-500 bg-slate-100' },
  danger: { bar: 'bg-rose-500', icon: 'text-rose-600 bg-rose-50' },
  warning: { bar: 'bg-amber-500', icon: 'text-amber-600 bg-amber-50' },
  success: { bar: 'bg-emerald-500', icon: 'text-emerald-600 bg-emerald-50' },
} as const;

export const MetricCard: React.FC<MetricCardProps> = ({
  title,
  value,
  subtitle,
  change,
  isPositive,
  icon: Icon,
  variant = 'default',
}) => {
  const style = STYLES[variant];
  const Trend = isPositive ? TrendingUp : TrendingDown;

  return (
    <div className="relative overflow-hidden rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:shadow-md">
      <span className={`absolute inset-x-0 top-0 h-[3px] ${style.bar}`} aria-hidden />
      <div className="flex items-center justify-between gap-3">
        <span className="text-[13px] font-medium text-slate-500">{title}</span>
        <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${style.icon}`}>
          <Icon className="h-4 w-4" strokeWidth={1.9} />
        </span>
      </div>
      <div className="mt-3 flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
        <span className="font-display text-[30px] font-semibold leading-none tracking-tight text-slate-900">{value}</span>
        {change && (
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
              isPositive ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
            }`}
          >
            <Trend className="h-3 w-3" />
            {change}
          </span>
        )}
      </div>
      {subtitle && <p className="mt-2 text-xs leading-relaxed text-slate-500">{subtitle}</p>}
    </div>
  );
};
