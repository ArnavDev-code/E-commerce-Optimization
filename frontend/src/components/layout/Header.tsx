import React, { useEffect, useState } from 'react';
import { Calendar, Store } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { api } from '../../api/client';
import { ConnectedStore } from '../../types';

export const Header: React.FC = () => {
  const { isDemo } = useAuth();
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

  return (
    <header className="h-16 bg-white border-b border-slate-200 px-6 flex items-center justify-between">
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2 px-3 py-1.5 bg-slate-100 rounded-md text-xs font-medium text-slate-700">
          <Store className="w-3.5 h-3.5 text-blue-600" />
          <span>{displayShop}</span>
          <span
            className={`inline-block w-1.5 h-1.5 rounded-full ${
              isActive ? 'bg-emerald-500' : 'bg-slate-400'
            }`}
          ></span>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2 px-3 py-1.5 border border-slate-200 rounded-md text-xs font-medium text-slate-600 bg-white shadow-sm">
          <Calendar className="w-3.5 h-3.5 text-slate-400" />
          <span>{isDemo ? 'Demo Environment' : 'Live Workspace'}</span>
        </div>
      </div>
    </header>
  );
};
