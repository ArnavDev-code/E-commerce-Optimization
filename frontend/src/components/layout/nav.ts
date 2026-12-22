import {
  LayoutDashboard,
  Package,
  AlertTriangle,
  Lightbulb,
  FlaskConical,
  Plug,
  Settings as SettingsIcon,
  type LucideIcon,
} from 'lucide-react';

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  blurb: string;
}

export interface NavGroup {
  title: string;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    title: 'Understand',
    items: [
      { label: 'Overview', to: '/', icon: LayoutDashboard, blurb: 'Revenue, conversion and what changed' },
      { label: 'Products & Costs', to: '/products', icon: Package, blurb: 'How each product performs' },
      { label: 'Revenue Leaks', to: '/leaks', icon: AlertTriangle, blurb: 'Where visitors drop out of the funnel' },
    ],
  },
  {
    title: 'Improve',
    items: [
      { label: 'AI Recommendations', to: '/recommendations', icon: Lightbulb, blurb: 'Changes ranked by revenue at stake' },
      { label: 'CRO Experiments', to: '/experiments', icon: FlaskConical, blurb: 'Track what you changed and the result' },
    ],
  },
  {
    title: 'Connect',
    items: [{ label: 'Integrations', to: '/integrations', icon: Plug, blurb: 'Shopify, analytics, ads and store apps' }],
  },
  {
    title: 'Account',
    items: [{ label: 'Settings', to: '/settings', icon: SettingsIcon, blurb: 'Profile, password and your data' }],
  },
];

export const NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((group) => group.items);

export function navItemFor(pathname: string): NavItem | undefined {
  return NAV_ITEMS.find((item) => (item.to === '/' ? pathname === '/' : pathname.startsWith(item.to)));
}
