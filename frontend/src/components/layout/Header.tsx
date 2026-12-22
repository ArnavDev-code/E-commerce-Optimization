import React, { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { Menu, Store } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { api } from '../../api/client';
import { ConnectedStore } from '../../types';
import { navItemFor } from './nav';

interface HeaderProps {
  onOpenMenu: () => void;
}

export const Header: React.FC<HeaderProps> = ({ onOpenMenu }) => {
  const { isDemo } = useAuth();
  const { pathname } = useLocation();
  const [shopDomain, setShopDomain] = useState<string | null>(null);
  const [isActive, setIsActive] = useState<boolean>(false);

  useEffect(() => {
    let mounted = true;
    api
      .get<ConnectedStore>('/shopify/status')
      .then((st) => {
        if (mounted) {
          setShopDomain(st.shop_domain);
          setIsActive(Boolean(st.is_active));
        }
      })
      .catch(() => {
        if (mounted) {
          setShopDomain(null);
          setIsActive(false);
        }
      });
    return () => {
      mounted = false;
    };
  }, []);

  const displayShop = shopDomain || (isDemo ? 'demo-store.myshopify.com' : 'No store connected');
  const current = navItemFor(pathname);

  return (
    <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-slate-200 bg-slate-50/85 px-4 backdrop-blur md:px-8">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          onClick={onOpenMenu}
          aria-label="Open menu"
          className="-ml-1 rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
        >
          <Menu className="h-5 w-5" />
        </button>
        <div className="min-w-0 leading-tight">
          <p className="truncate font-display text-base font-semibold text-slate-900">{current?.label ?? 'FunnelLeak AI'}</p>
          {current && <p className="hidden truncate text-xs text-slate-500 sm:block">{current.blurb}</p>}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <div className="flex max-w-[11rem] items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-sm sm:max-w-none">
          <Store className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          <span className="truncate">{displayShop}</span>
          <span
            className={`inline-block h-1.5 w-1.5 shrink-0 rounded-full ${isActive ? 'bg-emerald-500' : 'bg-slate-300'}`}
            title={isActive ? 'Connected' : 'Not connected'}
          />
        </div>
        <span
          className={`hidden rounded-full px-2.5 py-1 text-[11px] font-semibold sm:inline-block ${
            isDemo ? 'bg-amber-100 text-amber-800' : 'bg-blue-50 text-blue-700'
          }`}
        >
          {isDemo ? 'Demo' : 'Live'}
        </span>
      </div>
    </header>
  );
};
