import React from 'react';
import { Link } from 'react-router-dom';
import { BrandMark } from '../common/BrandMark';

interface AuthShellProps {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}

export const authInputClass =
  'w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 transition focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/30';

export const AuthShell: React.FC<AuthShellProps> = ({ title, subtitle, children }) => (
  <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-5 py-10">
    <div className="w-full max-w-[400px]">
      <Link to="/login" className="mb-8 flex items-center gap-3">
        <BrandMark className="h-9 w-9" />
        <span className="font-display text-lg font-semibold tracking-tight text-slate-900">FunnelLeak AI</span>
      </Link>
      <h1 className="font-display text-[26px] font-semibold text-slate-900">{title}</h1>
      {subtitle && <p className="mt-1.5 text-sm text-slate-500">{subtitle}</p>}
      <div className="mt-6">{children}</div>
    </div>
  </div>
);
