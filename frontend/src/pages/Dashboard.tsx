import React, { useState, useEffect, useCallback } from 'react';
import { Link } from 'react-router-dom';
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
} from 'recharts';
import {
  DollarSign,
  TrendingUp,
  ShoppingCart,
  AlertTriangle,
  ArrowRight,
  Users,
  MousePointerClick,
  CreditCard,
  RefreshCw,
  Calendar,
  CheckCircle2,
  XCircle,
  Package,
  Lightbulb,
  Plug,
  BarChart3,
} from 'lucide-react';
import { api } from '../api/client';
import {
  DashboardOverviewResponse,
  AdsAnalyticsResponse,
  KpiMetricValue,
  DashboardProductIntelligence,
} from '../types';
import {
  formatCurrency,
  formatNumber,
  formatPercent,
  getSeverityBadge,
} from '../utils/format';
import { MetricCard } from '../components/common/MetricCard';

type DatePreset = '0' | '7' | '30' | '90' | 'custom';
type TrendTab = 'revenue' | 'orders' | 'conversion_rate' | 'traffic';

const PERFORMANCE_BADGES: Record<string, { label: string; cls: string }> = {
  healthy: {
    label: 'Healthy',
    cls: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  },
  leak_detected: {
    label: 'Leak Detected',
    cls: 'bg-rose-50 text-rose-700 border-rose-200',
  },
  low_stock: {
    label: 'Low Stock',
    cls: 'bg-amber-50 text-amber-700 border-amber-200',
  },
  out_of_stock: {
    label: 'Out of Stock',
    cls: 'bg-red-100 text-red-800 border-red-300',
  },
  insufficient_data: {
    label: 'Insufficient Data',
    cls: 'bg-slate-100 text-slate-600 border-slate-200',
  },
};

function formatDelta(kpi: KpiMetricValue): { text?: string; positive?: boolean } {
  if (!kpi.available || kpi.change_pct == null) return {};
  const val = Number(kpi.change_pct);
  const sign = val > 0 ? '+' : '';
  return {
    text: `${sign}${val.toFixed(1)}% vs prior period`,
    positive: val >= 0,
  };
}

export const Dashboard: React.FC = () => {
  const [data, setData] = useState<DashboardOverviewResponse | null>(null);
  const [adsData, setAdsData] = useState<AdsAnalyticsResponse | null>(null);
  const [adsError, setAdsError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [datePreset, setDatePreset] = useState<DatePreset>('30');
  const [customStart, setCustomStart] = useState<string>('');
  const [customEnd, setCustomEnd] = useState<string>('');
  const [dataSource, setDataSource] = useState<string>('auto');
  const [trendTab, setTrendTab] = useState<TrendTab>('revenue');

  const fetchDashboard = useCallback(async () => {
    if (datePreset === 'custom' && (!customStart || !customEnd)) {
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (datePreset === 'custom') {
        params.set('start_date', customStart);
        params.set('end_date', customEnd);
      } else {
        params.set('days', datePreset);
      }
      if (dataSource && dataSource !== 'auto') {
        params.set('data_source', dataSource);
      }
      const res = await api.get<DashboardOverviewResponse>(
        `/analytics/dashboard?${params.toString()}`
      );
      setData(res);
    } catch (err: any) {
      setError(err.message || 'Failed to load dashboard metrics.');
    } finally {
      setLoading(false);
    }
  }, [datePreset, customStart, customEnd, dataSource]);

  useEffect(() => {
    fetchDashboard();
  }, [fetchDashboard]);

  const fetchAdsAnalytics = useCallback(async () => {
    if (datePreset === 'custom' && (!customStart || !customEnd)) return;
    const params = new URLSearchParams();
    if (datePreset === 'custom') {
      params.set('start_date', customStart);
      params.set('end_date', customEnd);
    } else {
      params.set('days', datePreset);
    }
    try {
      const result = await api.get<AdsAnalyticsResponse>(`/analytics/ads?${params.toString()}`);
      setAdsData(result);
      setAdsError(null);
    } catch (err: any) {
      setAdsData(null);
      setAdsError(err.message || 'Advertising performance is unavailable.');
    }
  }, [datePreset, customStart, customEnd]);

  useEffect(() => {
    void fetchAdsAnalytics();
  }, [fetchAdsAnalytics]);

  const handleApplyCustomDates = (e: React.FormEvent) => {
    e.preventDefault();
    if (!customStart || !customEnd) return;
    if (customStart > customEnd) {
      setError('Start date must be on or before end date.');
      return;
    }
    fetchDashboard();
  };

  if (loading && !data) {
    return (
      <div className="space-y-6 animate-pulse" data-testid="dashboard-loading">
        <div className="h-10 bg-slate-200 rounded-lg w-1/3"></div>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {Array.from({ length: 8 }).map((_, idx) => (
            <div key={idx} className="h-28 bg-white rounded-xl border border-slate-200 p-5" />
          ))}
        </div>
        <div className="h-72 bg-white rounded-xl border border-slate-200" />
      </div>
    );
  }

  if (error && !data) {
    return (
      <div
        className="bg-rose-50 border border-rose-200 rounded-xl p-6 text-center space-y-3"
        data-testid="dashboard-error"
      >
        <AlertTriangle className="w-8 h-8 text-rose-600 mx-auto" />
        <h2 className="text-base font-bold text-rose-900">Unable to load Overview Dashboard</h2>
        <p className="text-xs text-rose-700">{error}</p>
        <button
          onClick={fetchDashboard}
          className="inline-flex items-center gap-1.5 bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold px-4 py-2 rounded-lg"
        >
          <RefreshCw className="w-3.5 h-3.5" /> Retry
        </button>
      </div>
    );
  }

  if (!data) return null;

  const { kpis, trends, funnel_stages, data_coverage, products, leak_summary, top_recommendations, integrations } = data;
  const currency = data.currency || 'USD';

  const revDelta = formatDelta(kpis.revenue);
  const ordDelta = formatDelta(kpis.total_orders);
  const aovDelta = formatDelta(kpis.aov);
  const convDelta = formatDelta(kpis.conversion_rate);
  const sessDelta = formatDelta(kpis.sessions);
  const atcDelta = formatDelta(kpis.add_to_cart_rate);
  const chkDelta = formatDelta(kpis.checkout_completion_rate);
  const gpDelta = formatDelta(kpis.gross_profit);

  const hasAnyCommerceData =
    Number(kpis.total_orders.value || 0) > 0 || products.length > 0;

  const trendChartData = trends.map((pt) => ({
    ...pt,
    label: pt.date.slice(5),
    revenue: Number(pt.revenue || 0),
    orders: Number(pt.orders || 0),
    sessions: pt.sessions != null ? Number(pt.sessions) : null,
    views: pt.views != null ? Number(pt.views) : null,
    conversion_rate: pt.conversion_rate != null ? Number(pt.conversion_rate) : null,
  }));

  const behavioralTrafficAvailable =
    data_coverage.sessions_available || data_coverage.product_views_available;

  const renderPerfBadge = (p: DashboardProductIntelligence) => {
    const info = PERFORMANCE_BADGES[p.performance_status] ?? {
      label: 'Insufficient Data',
      cls: 'bg-slate-100 text-slate-600 border-slate-200',
    };
    return (
      <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${info.cls}`}>
        {info.label}
      </span>
    );
  };

  return (
    <div className="space-y-6">
      {/* Header & Controls */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
              Revenue Recovery Overview
            </h1>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold border ${
                data.is_demo
                  ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                  : 'bg-emerald-50 text-emerald-700 border-emerald-200'
              }`}
            >
              {data.is_demo ? 'Demo Dataset' : data.shop_domain ? `Live Store · ${data.shop_domain}` : 'No store connected'}
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Period: {data.period_start} to {data.period_end} (vs prior {data.previous_period_start} to{' '}
            {data.previous_period_end}) &bull; Commerce: Shopify &bull; Behavioral:{' '}
            {data.data_source.toUpperCase()}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Date Preset Selector */}
          <div className="inline-flex bg-white border border-slate-200 rounded-lg p-1 shadow-sm">
            {(
              [
                ['0', 'Today'],
                ['7', '7D'],
                ['30', '30D'],
                ['90', '90D'],
                ['custom', 'Custom'],
              ] as [DatePreset, string][]
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                onClick={() => setDatePreset(val)}
                className={`px-2.5 py-1 text-xs font-semibold rounded-md transition ${
                  datePreset === val
                    ? 'bg-blue-600 text-white'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Behavioral Source Selector */}
          <select
            aria-label="Behavioral Data Source"
            value={dataSource}
            onChange={(e) => setDataSource(e.target.value)}
            className="text-xs font-semibold border border-slate-200 rounded-lg px-2.5 py-2 bg-white text-slate-700 shadow-sm outline-none focus:ring-2 focus:ring-blue-500"
          >
            <option value="auto">Source: Auto ({data.data_source.toUpperCase()})</option>
            <option value="ga4">GA4 Behavioral</option>
            <option value="posthog">PostHog Behavioral</option>
            <option value="mixpanel">Mixpanel Behavioral</option>
            <option value="shopify">Shopify Commerce Only</option>
          </select>

          <button
            type="button"
            onClick={fetchDashboard}
            disabled={loading}
            className="inline-flex items-center gap-1.5 border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold px-3 py-2 rounded-lg shadow-sm transition disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Custom Date Range Picker */}
      {datePreset === 'custom' && (
        <form
          onSubmit={handleApplyCustomDates}
          className="bg-white p-3 rounded-xl border border-slate-200 shadow-sm flex flex-wrap items-center gap-3"
        >
          <Calendar className="w-4 h-4 text-slate-400" />
          <input
            type="date"
            aria-label="Start Date"
            value={customStart}
            onChange={(e) => setCustomStart(e.target.value)}
            required
            className="text-xs border border-slate-300 rounded-md px-2.5 py-1.5"
          />
          <span className="text-xs text-slate-400">to</span>
          <input
            type="date"
            aria-label="End Date"
            value={customEnd}
            onChange={(e) => setCustomEnd(e.target.value)}
            required
            className="text-xs border border-slate-300 rounded-md px-2.5 py-1.5"
          />
          <button
            type="submit"
            className="bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-3 py-1.5 rounded-md"
          >
            Apply Range
          </button>
        </form>
      )}

      {error && (
        <div className="bg-rose-50 border border-rose-200 rounded-lg px-4 py-2.5 text-xs text-rose-700 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <section className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
          <div>
            <h2 className="text-base font-bold text-slate-900">Advertising performance</h2>
            <p className="text-xs text-slate-500 mt-1">
              Platform-reported attribution is separate from Shopify-verified orders and revenue.
            </p>
          </div>
          {adsData && (
            <span className="text-[11px] text-slate-500">
              {adsData.period_start} to {adsData.period_end}
            </span>
          )}
        </div>
        {adsError ? (
          <p role="alert" className="text-xs text-rose-700">{adsError}</p>
        ) : !adsData ? (
          <p className="text-xs text-slate-500">Loading advertising performance…</p>
        ) : !adsData.google_ads.available && !adsData.meta_ads.available ? (
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <p className="text-xs text-slate-500">No advertising performance is available for this period.</p>
            <Link to="/integrations" className="text-xs font-semibold text-blue-600 hover:underline">
              Connect Google Ads or Meta Ads
            </Link>
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {[adsData.google_ads, adsData.meta_ads].map((platform) => (
                <div key={platform.provider} className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                  <h3 className="text-xs font-bold text-slate-800">{platform.display_name}</h3>
                  {platform.available ? (
                    <>
                      <p className="text-lg font-bold text-slate-900 mt-1">
                        {platform.spend != null
                          ? formatCurrency(platform.spend, platform.currency)
                          : 'Unavailable'}
                        <span className="text-[10px] font-medium text-slate-500"> spend</span>
                      </p>
                      <p className="text-[11px] text-slate-600 mt-1">
                        {platform.impressions != null ? formatNumber(platform.impressions) : 'Unavailable'} impressions
                        {' · '}{platform.clicks != null ? formatNumber(platform.clicks) : 'Unavailable'} clicks
                      </p>
                      <p className="text-[11px] text-slate-600 mt-1">
                        CTR: {platform.ctr != null ? `${platform.ctr}%` : 'Unavailable'}
                        {' · '}CPC: {platform.cpc != null
                          ? formatCurrency(platform.cpc, platform.currency)
                          : 'Unavailable'}
                      </p>
                      <p className="text-[11px] text-slate-600">
                        Platform-attributed ROAS: {platform.platform_roas != null
                          ? `${platform.platform_roas}x`
                          : 'Unavailable'}
                      </p>
                      <p className="text-[11px] text-slate-600 mt-1">
                        Attributed conversions: {platform.attributed_conversions ?? 'Unavailable'}
                      </p>
                      <p className="text-[11px] text-slate-600">
                        Attributed value: {platform.attributed_conversion_value != null
                          ? formatCurrency(platform.attributed_conversion_value, platform.currency)
                          : 'Unavailable'}
                        {platform.attribution_window ? ` · ${platform.attribution_window}` : ''}
                      </p>
                    </>
                  ) : (
                    <p className="text-xs text-slate-500 mt-2">No synced data</p>
                  )}
                </div>
              ))}
              <div className="rounded-lg border border-blue-200 bg-blue-50 p-3">
                <h3 className="text-xs font-bold text-blue-900">Combined spend</h3>
                <p className="text-lg font-bold text-blue-900 mt-1">
                  {adsData.total_ad_spend != null
                    ? formatCurrency(adsData.total_ad_spend, adsData.shopify_currency)
                    : 'Unavailable'}
                </p>
                <p className="text-[11px] text-blue-800">
                  Store MER: {adsData.store_mer != null ? `${adsData.store_mer}x` : 'Unavailable'}
                  {' · '}Shopify revenue / ad spend
                </p>
                <p className="text-[11px] text-blue-800 mt-1">
                  Contribution profit after ad spend: {adsData.contribution_profit_after_ad_spend != null
                    ? formatCurrency(adsData.contribution_profit_after_ad_spend, adsData.shopify_currency)
                    : 'Unavailable'}
                </p>
                {!adsData.currencies_aligned && adsData.currency_note && (
                  <p className="text-[10px] text-amber-800 mt-1">{adsData.currency_note}</p>
                )}
              </div>
              <div className="rounded-lg border border-slate-200 bg-white p-3">
                <h3 className="text-xs font-bold text-slate-800">Aggregate traffic</h3>
                <p className="text-[11px] text-slate-600 mt-2">
                  CTR: {adsData.blended_ctr != null ? `${adsData.blended_ctr}%` : 'Unavailable'}
                  {' · '}CPC: {adsData.blended_cpc != null
                    ? formatCurrency(adsData.blended_cpc, adsData.shopify_currency)
                    : 'Unavailable'}
                </p>
                <p className="text-[10px] text-slate-500 mt-2">
                  Attributed results are not Shopify purchases.
                </p>
              </div>
            </div>
            {adsData.campaigns.length > 0 && (
              <div className="overflow-x-auto border border-slate-200 rounded-lg">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Platform / Campaign</th>
                      <th className="px-3 py-2">Spend</th>
                      <th className="px-3 py-2">Clicks</th>
                      <th className="px-3 py-2">CTR</th>
                      <th className="px-3 py-2">CPC</th>
                      <th className="px-3 py-2">Attributed conversions</th>
                      <th className="px-3 py-2">Attributed value</th>
                      <th className="px-3 py-2">Platform ROAS</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {adsData.campaigns.slice(0, 10).map((campaign) => (
                      <tr key={`${campaign.provider}:${campaign.ad_account_id}:${campaign.campaign_id}`}>
                        <td className="px-3 py-2">
                          <span className="block font-semibold text-slate-800">{campaign.campaign_name}</span>
                          <span className="text-[10px] text-slate-500">{campaign.provider.replace('_', ' ')}</span>
                        </td>
                        <td className="px-3 py-2">
                          {campaign.spend != null
                            ? formatCurrency(campaign.spend, campaign.currency)
                            : 'Unavailable'}
                        </td>
                        <td className="px-3 py-2">{campaign.clicks ?? 'Unavailable'}</td>
                        <td className="px-3 py-2">{campaign.ctr != null ? `${campaign.ctr}%` : 'Unavailable'}</td>
                        <td className="px-3 py-2">
                          {campaign.cpc != null
                            ? formatCurrency(campaign.cpc, campaign.currency)
                            : 'Unavailable'}
                        </td>
                        <td className="px-3 py-2">{campaign.attributed_conversions ?? 'Unavailable'}</td>
                        <td className="px-3 py-2">
                          {campaign.attributed_conversion_value != null
                            ? formatCurrency(campaign.attributed_conversion_value, campaign.currency)
                            : 'Unavailable'}
                        </td>
                        <td className="px-3 py-2">
                          {campaign.platform_roas != null ? `${campaign.platform_roas}x` : 'Unavailable'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {adsData.daily_trends.length > 0 && (
              <div className="h-52 rounded-lg border border-slate-200 p-3">
                <h3 className="text-xs font-bold text-slate-800 mb-2">Daily advertising spend</h3>
                <ResponsiveContainer width="100%" height="85%">
                  <AreaChart
                    data={adsData.daily_trends.map((point) => ({
                      ...point,
                      day: point.date.slice(5),
                      google_ads_spend: point.google_ads_spend ?? null,
                      meta_ads_spend: point.meta_ads_spend ?? null,
                    }))}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="day" tick={{ fontSize: 10 }} />
                    <YAxis tick={{ fontSize: 10 }} />
                    <Tooltip />
                    <Area
                      type="monotone"
                      dataKey="google_ads_spend"
                      name={`Google Ads (${adsData.google_ads.currency})`}
                      stroke="#2563eb"
                      fill="#2563eb"
                      fillOpacity={0.12}
                      connectNulls={false}
                    />
                    <Area
                      type="monotone"
                      dataKey="meta_ads_spend"
                      name={`Meta Ads (${adsData.meta_ads.currency})`}
                      stroke="#7c3aed"
                      fill="#7c3aed"
                      fillOpacity={0.12}
                      connectNulls={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )}
          </>
        )}
      </section>

      {/* Empty Live Store Notice */}
      {!data.is_demo && !hasAnyCommerceData && (
        <div
          className="bg-blue-50 border border-blue-200 rounded-xl p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
          data-testid="dashboard-empty-state"
        >
          <div>
            <h2 className="text-sm font-bold text-blue-900">
              No store commerce data synced yet
            </h2>
            <p className="text-xs text-blue-700 mt-1">
              Connect your Shopify store and optional GA4 or PostHog analytics source to populate real orders, funnel dropoffs, and product intelligence.
            </p>
          </div>
          <Link
            to="/integrations"
            className="inline-flex items-center gap-1.5 bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-4 py-2 rounded-lg shrink-0"
          >
            Configure Integrations <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      )}

      {/* KPI Cards Grid (8 real metrics) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <MetricCard
          title="Total Revenue"
          value={formatCurrency(kpis.revenue.value, currency)}
          subtitle={`Shopify authoritative (${currency})`}
          change={revDelta.text}
          isPositive={revDelta.positive}
          icon={DollarSign}
        />
        <MetricCard
          title="Total Orders"
          value={formatNumber(kpis.total_orders.value)}
          subtitle="Non-cancelled Shopify orders"
          change={ordDelta.text}
          isPositive={ordDelta.positive}
          icon={ShoppingCart}
        />
        <MetricCard
          title="Average Order Value"
          value={formatCurrency(kpis.aov.value, currency)}
          subtitle={
            kpis.gross_profit.available && kpis.gross_profit.value != null
              ? `Gross profit: ${formatCurrency(kpis.gross_profit.value, currency)}${
                  gpDelta.text ? ` (${gpDelta.text})` : ''
                }`
              : 'Add COGS to unlock gross profit'
          }
          change={aovDelta.text}
          isPositive={aovDelta.positive}
          icon={TrendingUp}
        />
        <MetricCard
          title="Conversion Rate"
          value={
            kpis.conversion_rate.available && kpis.conversion_rate.value != null
              ? formatPercent(kpis.conversion_rate.value, 2)
              : 'Unavailable'
          }
          subtitle={
            kpis.conversion_rate.available
              ? `Orders / ${kpis.sessions.available ? 'Sessions' : 'Views'} (${kpis.conversion_rate.source})`
              : 'Connect GA4 or PostHog for traffic'
          }
          change={convDelta.text}
          isPositive={convDelta.positive}
          icon={BarChart3}
          variant={kpis.conversion_rate.available ? 'default' : 'warning'}
        />
        <MetricCard
          title="Sessions"
          value={
            kpis.sessions.available && kpis.sessions.value != null
              ? formatNumber(kpis.sessions.value)
              : 'Unavailable'
          }
          subtitle={
            kpis.sessions.available
              ? `Source: ${kpis.sessions.source.toUpperCase()}`
              : 'No behavioral session telemetry'
          }
          change={sessDelta.text}
          isPositive={sessDelta.positive}
          icon={Users}
          variant={kpis.sessions.available ? 'default' : 'warning'}
        />
        <MetricCard
          title="Add-to-Cart Rate"
          value={
            kpis.add_to_cart_rate.available && kpis.add_to_cart_rate.value != null
              ? formatPercent(kpis.add_to_cart_rate.value, 2)
              : 'Unavailable'
          }
          subtitle={
            kpis.add_to_cart_rate.available
              ? `Source: ${kpis.add_to_cart_rate.source.toUpperCase()}`
              : 'ATC or view events missing'
          }
          change={atcDelta.text}
          isPositive={atcDelta.positive}
          icon={MousePointerClick}
          variant={kpis.add_to_cart_rate.available ? 'default' : 'warning'}
        />
        <MetricCard
          title="Checkout Completion"
          value={
            kpis.checkout_completion_rate.available && kpis.checkout_completion_rate.value != null
              ? formatPercent(kpis.checkout_completion_rate.value, 2)
              : 'Unavailable'
          }
          subtitle={
            kpis.checkout_completion_rate.available
              ? `Orders / Checkouts (${kpis.checkout_completion_rate.source})`
              : 'Checkout events not tracked'
          }
          change={chkDelta.text}
          isPositive={chkDelta.positive}
          icon={CreditCard}
          variant={kpis.checkout_completion_rate.available ? 'default' : 'warning'}
        />
        <MetricCard
          title="Detected Revenue Leaks"
          value={`${leak_summary.total_leaks} Active`}
          subtitle={
            leak_summary.total_leaks > 0
              ? `${leak_summary.severity_breakdown.critical} critical · ${leak_summary.severity_breakdown.high} high`
              : 'No active leaks detected'
          }
          variant={leak_summary.total_leaks > 0 ? 'danger' : 'success'}
          icon={AlertTriangle}
        />
      </div>

      {/* Trends Chart & Conversion Funnel */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Trend Analytics (2 cols) */}
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-slate-900">Performance Trends</h2>
              <p className="text-xs text-slate-500">
                Daily store performance across {data.period_start} – {data.period_end}
              </p>
            </div>
            <div className="inline-flex bg-slate-100 rounded-lg p-1 text-xs font-semibold">
              {(
                [
                  ['revenue', 'Revenue'],
                  ['orders', 'Orders'],
                  ['conversion_rate', 'Conv. Rate'],
                  ['traffic', 'Traffic'],
                ] as [TrendTab, string][]
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setTrendTab(key)}
                  className={`px-2.5 py-1 rounded-md transition ${
                    trendTab === key ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="h-64 w-full">
            {(trendTab === 'traffic' || trendTab === 'conversion_rate') && !behavioralTrafficAvailable ? (
              <div className="h-full flex flex-col items-center justify-center text-center bg-slate-50 rounded-lg border border-dashed border-slate-200 p-6">
                <Users className="w-7 h-7 text-slate-300 mb-2" />
                <p className="text-xs font-semibold text-slate-700">
                  Traffic &amp; conversion trend unavailable
                </p>
                <p className="text-[11px] text-slate-500 mt-1 max-w-sm">
                  Connect Google Analytics 4 or PostHog to inspect daily session and conversion-rate trends alongside Shopify orders.
                </p>
              </div>
            ) : trendChartData.length === 0 ? (
              <div className="h-full flex items-center justify-center text-xs text-slate-400">
                No trend data in the selected date range.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                {trendTab === 'orders' ? (
                  <BarChart data={trendChartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                    <Tooltip />
                    <Bar dataKey="orders" name="Orders" fill="#2563eb" radius={[4, 4, 0, 0]} />
                  </BarChart>
                ) : (
                  <AreaChart data={trendChartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                    <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                    <YAxis tick={{ fontSize: 11 }} />
                    <Tooltip />
                    {trendTab === 'revenue' && (
                      <Area
                        type="monotone"
                        dataKey="revenue"
                        name={`Revenue (${currency})`}
                        stroke="#2563eb"
                        fill="#dbeafe"
                        strokeWidth={2}
                      />
                    )}
                    {trendTab === 'conversion_rate' && (
                      <Area
                        type="monotone"
                        dataKey="conversion_rate"
                        name="Conversion Rate (%)"
                        stroke="#10b981"
                        fill="#d1fae5"
                        strokeWidth={2}
                      />
                    )}
                    {trendTab === 'traffic' && (
                      <>
                        <Area
                          type="monotone"
                          dataKey="sessions"
                          name="Sessions"
                          stroke="#6366f1"
                          fill="#e0e7ff"
                          strokeWidth={2}
                        />
                        <Area
                          type="monotone"
                          dataKey="views"
                          name="Product Views"
                          stroke="#0ea5e9"
                          fill="#e0f2fe"
                          strokeWidth={2}
                        />
                      </>
                    )}
                  </AreaChart>
                )}
              </ResponsiveContainer>
            )}
          </div>
        </div>

        {/* Funnel Analytics (1 col) */}
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-bold text-slate-900">Conversion Funnel</h2>
              <p className="text-xs text-slate-500">
                Source: {data_coverage.analytics_source.toUpperCase()} + Shopify Orders
              </p>
            </div>
          </div>

          <div className="space-y-3">
            {funnel_stages.map((st, idx) => {
              const pct = st.conversion_rate != null ? Number(st.conversion_rate) : null;
              return (
                <div
                  key={st.stage}
                  className="p-3 rounded-lg border border-slate-100 bg-slate-50/70 space-y-1.5"
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-800">
                      {idx + 1}. {st.stage}
                    </span>
                    <span className="text-[10px] uppercase font-mono text-slate-400">
                      {st.data_source}
                    </span>
                  </div>
                  <div className="flex items-baseline justify-between">
                    {st.available ? (
                      <span className="text-base font-bold text-slate-900 font-mono">
                        {formatNumber(st.count)}
                      </span>
                    ) : (
                      <span className="text-xs font-semibold text-amber-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded">
                        Unavailable
                      </span>
                    )}
                    <span className="text-xs text-slate-500 font-mono">
                      {st.available && pct != null ? `${pct.toFixed(1)}% step rate` : '—'}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>

          {data_coverage.missing_metrics.length > 0 && (
            <p className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2.5">
              Missing behavioral metrics: {data_coverage.missing_metrics.join(', ')}. Shown as unavailable instead of fabricated zeros.
            </p>
          )}
        </div>
      </div>

      {/* Revenue Leakage & AI Recommendations */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Revenue Leakage Summary */}
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 text-rose-500" />
                Revenue Leakage Summary
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Deterministic conversion &amp; dropoff leaks across your catalog
              </p>
            </div>
            <Link
              to="/leaks"
              className="text-xs font-semibold text-blue-600 hover:text-blue-700 flex items-center gap-1"
            >
              View All Leaks <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>

          <div className="grid grid-cols-4 gap-2 text-center">
            {(
              [
                ['Critical', leak_summary.severity_breakdown.critical, 'bg-rose-50 text-rose-800 border-rose-200'],
                ['High', leak_summary.severity_breakdown.high, 'bg-orange-50 text-orange-800 border-orange-200'],
                ['Medium', leak_summary.severity_breakdown.medium, 'bg-amber-50 text-amber-800 border-amber-200'],
                ['Low', leak_summary.severity_breakdown.low, 'bg-slate-50 text-slate-700 border-slate-200'],
              ] as [string, number, string][]
            ).map(([label, cnt, cls]) => (
              <div key={label} className={`p-2.5 rounded-lg border ${cls}`}>
                <span className="text-[10px] font-bold uppercase block">{label}</span>
                <span className="text-lg font-bold">{cnt}</span>
              </div>
            ))}
          </div>

          {leak_summary.highest_priority_leak ? (
            <div className="p-4 rounded-xl border border-rose-200 bg-rose-50/40 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-bold text-slate-900">
                  Highest-Priority Leak: {leak_summary.highest_priority_leak.product_title}
                </span>
                <span
                  className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                    getSeverityBadge(leak_summary.highest_priority_leak.severity).bg
                  }`}
                >
                  {getSeverityBadge(leak_summary.highest_priority_leak.severity).text}
                </span>
              </div>
              <p className="text-xs text-slate-700">
                {leak_summary.highest_priority_leak.reason}
              </p>
              <div className="flex items-center justify-between text-[11px] text-slate-500 pt-1">
                <span>
                  Observed: <strong>{Number(leak_summary.highest_priority_leak.observed_value).toFixed(2)}%</strong> vs Baseline{' '}
                  <strong>{Number(leak_summary.highest_priority_leak.baseline_value).toFixed(2)}%</strong> (n={leak_summary.highest_priority_leak.sample_size})
                </span>
                <Link
                  to="/leaks"
                  className="font-semibold text-blue-600 hover:text-blue-700 flex items-center gap-1"
                >
                  Open Diagnosis <ArrowRight className="w-3 h-3" />
                </Link>
              </div>
            </div>
          ) : (
            <div className="p-5 rounded-xl border border-dashed border-slate-200 text-center text-xs text-slate-500">
              No active revenue leaks detected yet. Run leak detection from the Revenue Leaks page once behavioral data is available.
            </div>
          )}
        </div>

        {/* AI Recommendations Summary */}
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                <Lightbulb className="w-4 h-4 text-amber-500" />
                Top AI Recommendations
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Prioritized CRO interventions backed by funnel &amp; margin evidence
              </p>
            </div>
            <Link
              to="/recommendations"
              className="text-xs font-semibold text-blue-600 hover:text-blue-700 flex items-center gap-1"
            >
              All Recommendations <ArrowRight className="w-3.5 h-3.5" />
            </Link>
          </div>

          {top_recommendations.length === 0 ? (
            <div className="p-5 rounded-xl border border-dashed border-slate-200 text-center text-xs text-slate-500">
              No recommendations generated yet. Generate prioritized recommendations from active leaks.
            </div>
          ) : (
            <div className="space-y-3">
              {top_recommendations.slice(0, 3).map((rec) => (
                <div
                  key={rec.id}
                  className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/50 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-slate-900 truncate">
                      {rec.title}
                    </span>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {rec.priority_score != null && (
                        <span className="text-[10px] font-mono bg-blue-50 text-blue-700 border border-blue-200 px-1.5 py-0.5 rounded font-semibold">
                          Score {Number(rec.priority_score).toFixed(0)}
                        </span>
                      )}
                      <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">
                        {rec.priority}
                      </span>
                    </div>
                  </div>
                  <p className="text-xs text-slate-600 line-clamp-2">{rec.detected_problem}</p>
                  <p className="text-[11px] text-slate-500">
                    Action: <span className="font-medium text-slate-700">{rec.suggested_action}</span>
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Product Intelligence Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="p-5 border-b border-slate-100 flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
              <Package className="w-4 h-4 text-blue-600" />
              Product Intelligence
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Per-product conversion, margin, and stock status for the selected reporting period
            </p>
          </div>
          <Link
            to="/products"
            className="text-xs font-semibold text-blue-600 hover:text-blue-700 flex items-center gap-1"
          >
            Manage Products &amp; COGS <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>

        {products.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">
            No products synced for this store yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 text-slate-500 font-semibold border-b border-slate-200">
                  <th className="py-3 px-4">Product</th>
                  <th className="py-3 px-3 text-right">Views</th>
                  <th className="py-3 px-3 text-right">Add to Cart</th>
                  <th className="py-3 px-3 text-right">Conv. Rate</th>
                  <th className="py-3 px-3 text-right">Revenue</th>
                  <th className="py-3 px-3 text-right">Gross Margin</th>
                  <th className="py-3 px-3 text-right">Inventory</th>
                  <th className="py-3 px-4">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-medium text-slate-700">
                {products.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/80 transition">
                    <td className="py-3 px-4 max-w-xs">
                      <div className="font-semibold text-slate-900 truncate">{p.title}</div>
                      <div className="text-[11px] text-slate-400">
                        {p.product_type || 'Catalog'} {p.vendor ? `· ${p.vendor}` : ''}
                      </div>
                    </td>
                    <td className="py-3 px-3 text-right font-mono">
                      {p.views_available && p.views != null ? (
                        formatNumber(p.views)
                      ) : (
                        <span className="text-slate-400">Unavailable</span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-right font-mono">
                      {p.views_available && p.add_to_carts != null ? (
                        formatNumber(p.add_to_carts)
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-right font-mono">
                      {p.conversion_rate != null ? (
                        formatPercent(p.conversion_rate, 2)
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-right font-mono font-semibold text-slate-900">
                      {formatCurrency(p.revenue, currency)}
                    </td>
                    <td className="py-3 px-3 text-right font-mono">
                      {p.gross_margin_pct != null ? (
                        <span className="text-emerald-700">{formatPercent(p.gross_margin_pct, 1)}</span>
                      ) : (
                        <span className="text-slate-400">No COGS</span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-right font-mono">{formatNumber(p.inventory_quantity)}</td>
                    <td className="py-3 px-4">{renderPerfBadge(p)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Integration Health Panel */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
              <Plug className="w-4 h-4 text-indigo-600" />
              Integration Health &amp; Data Freshness
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Connected data providers, last sync timestamps, and data coverage
            </p>
          </div>
          <Link
            to="/integrations"
            className="text-xs font-semibold text-blue-600 hover:text-blue-700 flex items-center gap-1"
          >
            Manage Connections <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {integrations.map((item) => (
            <div
              key={item.provider}
              className="p-4 rounded-xl border border-slate-200 bg-slate-50/60 space-y-2"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-900">{item.display_name}</span>
                {item.is_connected ? (
                  <span className="inline-flex items-center gap-1 text-[10px] font-bold text-emerald-700 bg-emerald-100 border border-emerald-200 px-2 py-0.5 rounded-full">
                    <CheckCircle2 className="w-3 h-3" /> Connected
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 text-[10px] font-bold text-slate-500 bg-slate-100 border border-slate-200 px-2 py-0.5 rounded-full">
                    <XCircle className="w-3 h-3" /> {item.status}
                  </span>
                )}
              </div>
              <div className="text-[11px] text-slate-600 truncate">
                Target: <span className="font-mono">{item.target_label || 'Not configured'}</span>
              </div>
              <div className="text-[11px] text-slate-500">
                Last Sync:{' '}
                {item.last_sync_at
                  ? new Date(item.last_sync_at).toLocaleString()
                  : 'Never synced'}
              </div>
              <div className="text-[11px]">
                Data Available:{' '}
                <strong className={item.data_available ? 'text-emerald-700' : 'text-slate-500'}>
                  {item.data_available ? 'Yes' : 'No'}
                </strong>
              </div>
              {item.last_sync_error && (
                <div className="text-[11px] text-rose-600 bg-rose-50 border border-rose-200 rounded p-1.5 truncate">
                  {item.last_sync_error}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
