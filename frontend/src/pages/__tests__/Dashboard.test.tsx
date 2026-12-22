import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { Dashboard } from '../Dashboard';
import { api } from '../../api/client';
import { DashboardOverviewResponse } from '../../types';

vi.mock('../../api/client', () => ({
  api: {
    get: vi.fn(),
  },
}));

const MOCK_DASHBOARD: DashboardOverviewResponse = {
  store_id: 'store-1',
  shop_domain: 'acme-beauty.myshopify.com',
  is_demo: false,
  currency: 'USD',
  period_start: '2026-11-01',
  period_end: '2026-11-30',
  previous_period_start: '2026-10-02',
  previous_period_end: '2026-10-31',
  data_source: 'posthog',
  kpis: {
    revenue: { value: 4250.5, previous_value: 3500, change_pct: 21.4, available: true, source: 'shopify' },
    total_orders: { value: 52, previous_value: 40, change_pct: 30, available: true, source: 'shopify' },
    aov: { value: 81.74, previous_value: 87.5, change_pct: -6.6, available: true, source: 'shopify' },
    conversion_rate: { value: 2.6, previous_value: 2.2, change_pct: 18.2, available: true, source: 'posthog' },
    sessions: { value: 2000, previous_value: 1800, change_pct: 11.1, available: true, source: 'posthog' },
    add_to_cart_rate: { value: 6.5, previous_value: 6.0, change_pct: 8.3, available: true, source: 'posthog' },
    checkout_completion_rate: { value: null, previous_value: null, change_pct: null, available: false, source: 'posthog' },
    gross_profit: { value: 1800, previous_value: 1400, change_pct: 28.6, available: true, source: 'shopify' },
  },
  trends: [
    { date: '2026-11-29', revenue: 2000, orders: 24, sessions: 1000, views: 800, add_to_carts: 50, conversion_rate: 2.4 },
    { date: '2026-11-30', revenue: 2250.5, orders: 28, sessions: 1000, views: 850, add_to_carts: 60, conversion_rate: 2.8 },
  ],
  funnel_stages: [
    { stage: 'Sessions', count: 2000, conversion_rate: 100, dropoff_rate: 17.5, data_source: 'posthog', available: true },
    { stage: 'Product Views', count: 1650, conversion_rate: 82.5, dropoff_rate: 93.5, data_source: 'posthog', available: true },
    { stage: 'Add to Cart', count: 110, conversion_rate: 6.67, dropoff_rate: null, data_source: 'posthog', available: true },
    { stage: 'Checkout Started', count: 0, conversion_rate: null, dropoff_rate: null, data_source: 'posthog', available: false },
    { stage: 'Purchases Completed', count: 52, conversion_rate: null, dropoff_rate: 0, data_source: 'shopify', available: true },
  ],
  device_breakdown: [],
  source_breakdown: [],
  data_coverage: {
    analytics_source: 'posthog',
    commerce_source: 'shopify',
    available_sources: ['shopify', 'posthog'],
    sessions_available: true,
    product_views_available: true,
    add_to_carts_available: true,
    checkouts_available: false,
    missing_metrics: ['checkouts'],
  },
  products: [
    {
      id: 'prod-1',
      title: 'Glow Peptide Serum',
      product_type: 'Skincare',
      vendor: 'Acme',
      price: 68,
      unit_cost: 20,
      views: 850,
      add_to_carts: 22,
      add_to_cart_rate: 2.59,
      purchases: 20,
      conversion_rate: 2.35,
      revenue: 1360,
      gross_margin_pct: 70.6,
      inventory_quantity: 14,
      performance_status: 'leak_detected',
      views_available: true,
      views_source: 'posthog',
    },
  ],
  leak_summary: {
    total_leaks: 1,
    severity_breakdown: { critical: 1, high: 0, medium: 0, low: 0 },
    highest_priority_leak: {
      id: 'leak-1',
      store_id: 'store-1',
      product_id: 'prod-1',
      product_title: 'Glow Peptide Serum',
      leak_type: 'low_atc_rate',
      metric_affected: 'add_to_cart_rate',
      observed_value: 2.59,
      baseline_value: 6.5,
      sample_size: 850,
      period_start: '2026-11-01',
      period_end: '2026-11-30',
      severity: 'critical',
      confidence_score: 92,
      evidence_quality: 'strong',
      reason: 'ATC rate 2.59% is 60% below store average.',
      status: 'new',
      detected_at: '2026-11-30T10:00:00Z',
    },
  },
  top_recommendations: [
    {
      id: 'rec-1',
      title: 'Clarify serum benefits above the fold',
      priority: 'high',
      priority_score: 88,
      target_stage: 'product_page',
      detected_problem: 'Low ATC rate on Glow Peptide Serum (2.59% vs 6.50%).',
      suggested_action: 'Add clinical proof bullets and sticky ATC button.',
      supporting_evidence: { observed: 2.59 },
      potential_impact_estimate: 900,
      status: 'new',
      product_title: 'Glow Peptide Serum',
    },
  ],
  integrations: [
    {
      provider: 'shopify',
      display_name: 'Shopify Commerce',
      role: 'commerce',
      is_connected: true,
      status: 'success',
      target_label: 'acme-beauty.myshopify.com',
      last_sync_at: '2026-11-30T09:00:00Z',
      data_available: true,
    },
  ],
};

const MOCK_ADS = {
  period_start: '2026-11-01',
  period_end: '2026-11-30',
  shopify_currency: 'USD',
  currencies_aligned: true,
  total_ad_spend: 125.5,
  total_impressions: 12000,
  total_clicks: 420,
  blended_ctr: 3.5,
  blended_cpc: 0.2988,
  shopify_revenue: 4250.5,
  shopify_gross_profit: 1800,
  store_mer: 33.87,
  contribution_profit_after_ad_spend: 1674.5,
  google_ads: {
    provider: 'google_ads',
    display_name: 'Google Ads',
    spend: 125.5,
    currency: 'USD',
    impressions: 12000,
    clicks: 420,
    attributed_conversions: 7,
    attributed_conversion_value: 390,
    attribution_window: 'google_ads_default',
    campaigns_count: 1,
    available: true,
  },
  meta_ads: {
    provider: 'meta_ads',
    display_name: 'Meta Ads',
    spend: 0,
    currency: 'USD',
    impressions: 0,
    clicks: 0,
    campaigns_count: 0,
    available: false,
  },
  campaigns: [],
  daily_trends: [
    { date: '2026-11-29', google_ads_spend: 60, meta_ads_spend: null, total_spend: null, impressions: 6000, clicks: 210 },
    { date: '2026-11-30', google_ads_spend: 65.5, meta_ads_spend: null, total_spend: null, impressions: 6000, clicks: 210 },
  ],
};

describe('Dashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders backend-calculated KPIs, unavailable state, leaks, products, and date filter updates', async () => {
    (api.get as any).mockImplementation((path: string) =>
      Promise.resolve(path.startsWith('/analytics/ads') ? MOCK_ADS : MOCK_DASHBOARD)
    );

    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('$4,250.50')).toBeInTheDocument();
    });

    expect(screen.getAllByText('52').length).toBeGreaterThan(0);
    expect(screen.getAllByText('2,000').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Unavailable').length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Glow Peptide Serum/).length).toBeGreaterThan(0);
    expect(screen.getByText('Clarify serum benefits above the fold')).toBeInTheDocument();
    expect(screen.getByText('Shopify Commerce')).toBeInTheDocument();
    expect(screen.getByText('Advertising performance')).toBeInTheDocument();
    expect(screen.getByText('Attributed conversions: 7')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '7D' }));
    await waitFor(() => {
      expect(api.get).toHaveBeenCalledWith('/analytics/dashboard?days=7');
    });
  });

  it('shows the getting-started guide when a live store has no commerce data', async () => {
    (api.get as any).mockImplementation((path: string) =>
      Promise.resolve(path.startsWith('/analytics/ads')
        ? MOCK_ADS
        : {
            ...MOCK_DASHBOARD,
            kpis: {
              ...MOCK_DASHBOARD.kpis,
              revenue: { value: 0, previous_value: 0, change_pct: 0, available: true, source: 'shopify' },
              total_orders: { value: 0, previous_value: 0, change_pct: 0, available: true, source: 'shopify' },
              sessions: { value: null, previous_value: null, change_pct: null, available: false, source: 'shopify' },
            },
            products: [],
            top_recommendations: [],
            data_coverage: { ...MOCK_DASHBOARD.data_coverage, available_sources: [] },
            integrations: [],
            leak_summary: {
              total_leaks: 0,
              severity_breakdown: { critical: 0, high: 0, medium: 0, low: 0 },
              highest_priority_leak: null,
            },
          })
    );

    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole('region', { name: 'Getting started' })).toBeInTheDocument();
    });
  });

  it('renders error state when backend request fails', async () => {
    (api.get as any).mockRejectedValue(new Error('Database unreachable'));

    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByTestId('dashboard-error')).toBeInTheDocument();
    });
    expect(screen.getByText('Database unreachable')).toBeInTheDocument();
  });
});
