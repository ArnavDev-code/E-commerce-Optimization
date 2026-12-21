/**
 * Core domain types for FunnelLeak AI
 */

export interface Merchant {
  id: string;
  email: string;
  name?: string | null;
  is_demo: boolean;
  email_verified_at?: string | null;
  created_at: string;
}

export interface AuthOptions {
  demo_mode: boolean;
  email_enabled: boolean;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  merchant: Merchant;
}

export interface ConnectedStore {
  id: string;
  merchant_id: string;
  platform: string;
  shop_domain: string;
  scopes?: string | null;
  is_active: boolean;
  sync_status?: 'idle' | 'syncing' | 'success' | 'failed' | string;
  last_sync_at?: string | null;
  last_sync_error?: string | null;
  data_source?: string;
  installed_at: string;
  recent_sync_logs?: SyncLogItem[];
}

export interface SyncLogItem {
  id: string;
  sync_type: string;
  status: 'started' | 'completed' | 'failed' | string;
  records_synced: number;
  error_message?: string | null;
  started_at: string;
  completed_at?: string | null;
}

export interface ProductVariant {
  id: string;
  product_id: string;
  shopify_variant_id?: string | null;
  sku?: string | null;
  title?: string | null;
  price?: number | null;
  unit_cost?: number | null;
  inventory_quantity: number;
  available: boolean;
}

export interface Product {
  id: string;
  store_id: string;
  shopify_product_id?: string | null;
  title: string;
  handle?: string | null;
  product_type?: string | null;
  vendor?: string | null;
  status: string;
  price?: number | null;
  compare_at_price?: number | null;
  unit_cost?: number | null;
  cost_source?: string | null;
  image_url?: string | null;
  variants?: ProductVariant[];
  views?: number;
  add_to_carts?: number;
  add_to_cart_rate?: number | null;
  atc_rate?: number | null;
  checkout_rate?: number | null;
  purchase_rate?: number | null;
  purchases?: number;
  revenue?: number;
  gross_margin_pct?: number | null;
  inventory_quantity?: number;
}

export interface DetectedLeak {
  id: string;
  store_id: string;
  product_id?: string | null;
  product_title?: string;
  leak_type: string;
  metric_affected: string;
  observed_value: number;
  baseline_value: number;
  sample_size: number;
  period_start: string;
  period_end: string;
  severity: 'critical' | 'high' | 'medium' | 'low';
  confidence_score?: number | null;
  evidence_quality: 'strong' | 'moderate' | 'weak';
  reason: string;
  status: 'new' | 'reviewed' | 'resolved' | 'dismissed';
  detected_at: string;
}

export interface AIDiagnosis {
  id: string;
  leak_id: string;
  provider: string;
  issue_summary: string;
  evidence: Array<{
    metric?: string;
    observed_value?: string;
    baseline_value?: string;
    sample_size?: number;
    context?: string;
    fact?: string;
    verified_by?: string;
  }>;
  possible_explanations: Array<{
    hypothesis: string;
    supporting_signals?: string[];
    likelihood: 'high' | 'medium' | 'low';
  }>;
  missing_information?: string[];
  recommended_investigation?: string[];
  further_checks?: string[];
  recommended_actions: string[] | Array<{ action: string; expected_impact: string }>;
  confidence_level: 'high' | 'medium' | 'low';
  is_fallback: boolean;
  created_at: string;
}

export interface Recommendation {
  id: string;
  store_id: string;
  leak_id?: string | null;
  product_id?: string | null;
  product_title?: string | null;
  product_price?: number | null;
  product_cost?: number | null;
  title: string;
  target_stage: string;
  expected_direction: string;
  detected_problem: string;
  supporting_evidence: Record<string, any>;
  suggested_action: string;
  business_reason: string;
  potential_impact_estimate?: number | null;
  implementation_effort: 'low' | 'medium' | 'high';
  confidence_level: 'high' | 'medium' | 'low';
  priority_score?: number | null;
  priority_breakdown?: {
    composite_score: number;
    priority_tier: string;
    impact_score: number;
    confidence_score: number;
    margin_stock_score: number;
    feasibility_score: number;
    weights: {
      impact: number;
      confidence: number;
      margin_stock: number;
      feasibility: number;
    };
    cogs_provided: boolean;
    inventory_units: number | null;
  };
  risks_or_prerequisites?: string[];
  priority: 'high' | 'medium' | 'low';
  metric_to_monitor: string;
  status:
    | 'new'
    | 'accepted'
    | 'rejected'
    | 'in_progress'
    | 'implemented'
    | 'experiment_running'
    | 'completed'
    | 'archived'
    | 'pending'
    | 'approved';
  merchant_notes?: string | null;
  cro_category?: string | null;
  evidence_hash?: string | null;
  model_name?: string | null;
  prompt_version?: string | null;
  experiment_spec?: Record<string, unknown> | null;
  evidence_refs?: string[] | null;
  created_at: string;
}

export interface Experiment {
  id: string;
  store_id: string;
  recommendation_id?: string | null;
  product_id?: string | null;
  name: string;
  experiment_type: 'before_after' | 'ab_test';
  hypothesis?: string | null;
  control_description?: string | null;
  treatment_description?: string | null;
  change_made?: string | null;
  status: 'draft' | 'running' | 'completed' | 'cancelled';
  start_date?: string | null;
  end_date?: string | null;
  metric_to_track?: string | null;
  created_at: string;
  results?: ExperimentResult[];
}

export interface ExperimentResult {
  id: string;
  experiment_id: string;
  metric_name: string;
  control_value: number;
  treatment_value: number;
  absolute_change: number;
  relative_change_pct?: number | null;
  control_sample_size: number;
  treatment_sample_size: number;
  is_statistically_significant?: boolean | null;
  p_value?: number | null;
  merchant_conclusion?: string | null;
  recorded_at: string;
}

export interface AnalyticsOverview {
  total_sessions: number;
  total_orders: number;
  revenue: number;
  aov: number;
  conversion_rate: number;
  gross_profit?: number | null;
  detected_leaks_count: number;
  pending_recommendations_count: number;
  active_experiments_count: number;
}

export interface GA4PropertySummary {
  property_id: string;
  display_name: string;
  account_id?: string | null;
  account_name?: string | null;
}

export interface GA4AccountSummary {
  account_id: string;
  display_name: string;
  properties: GA4PropertySummary[];
}

export interface GA4PropertiesResponse {
  accounts: GA4AccountSummary[];
  total_properties: number;
}

export interface GA4ConnectionStatus {
  is_connected: boolean;
  connection_status: 'connected' | 'disconnected' | 'error' | 'expired' | string;
  provider_property_id?: string | null;
  provider_property_name?: string | null;
  last_validated_at?: string | null;
  last_sync_at?: string | null;
  last_sync_error?: string | null;
  token_expired: boolean;
}

export interface GA4SyncResponse {
  success: boolean;
  records_synced: number;
  message: string;
  error?: string | null;
}

export type AdsProvider = 'google_ads' | 'meta_ads';

export interface AdsAccountSummary {
  account_id: string;
  name: string;
  currency: string;
  timezone_name?: string | null;
  is_manager?: boolean;
  login_customer_id?: string | null;
}

export interface AdsConnectionStatus {
  is_connected: boolean;
  connection_status: string;
  provider_property_id?: string | null;
  provider_property_name?: string | null;
  currency_code?: string | null;
  time_zone?: string | null;
  last_validated_at?: string | null;
  last_sync_at?: string | null;
  last_sync_error?: string | null;
  token_expired: boolean;
}

export interface AdsPlatformSummary {
  provider: AdsProvider;
  display_name: string;
  spend: number | null;
  currency: string;
  impressions: number | null;
  clicks: number | null;
  ctr?: number | null;
  cpc?: number | null;
  attributed_conversions?: number | null;
  attributed_conversion_value?: number | null;
  platform_roas?: number | null;
  attribution_window?: string | null;
  campaigns_count: number;
  available: boolean;
}

export interface AdCampaignPerformance {
  provider: AdsProvider;
  ad_account_id: string;
  campaign_id: string;
  campaign_name: string;
  currency: string;
  impressions?: number | null;
  reach?: number | null;
  clicks?: number | null;
  link_clicks?: number | null;
  spend: number | null;
  ctr?: number | null;
  cpc?: number | null;
  attributed_conversions?: number | null;
  attributed_conversion_value?: number | null;
  platform_roas?: number | null;
  attribution_window?: string | null;
}

export interface AdDailyTrendPoint {
  date: string;
  google_ads_spend?: number | null;
  meta_ads_spend?: number | null;
  total_spend?: number | null;
  impressions: number | null;
  clicks: number | null;
}

export interface AdsAnalyticsResponse {
  period_start: string;
  period_end: string;
  shopify_currency: string;
  currencies_aligned: boolean;
  currency_note?: string | null;
  total_ad_spend?: number | null;
  total_impressions: number | null;
  total_clicks: number | null;
  blended_ctr?: number | null;
  blended_cpc?: number | null;
  shopify_revenue: number;
  shopify_gross_profit?: number | null;
  store_mer?: number | null;
  contribution_profit_after_ad_spend?: number | null;
  google_ads: AdsPlatformSummary;
  meta_ads: AdsPlatformSummary;
  campaigns: AdCampaignPerformance[];
  daily_trends: AdDailyTrendPoint[];
}

export interface PostHogProjectSummary {
  project_id: string;
  name: string;
  uuid?: string | null;
  organization_name?: string | null;
}

export interface PostHogProjectsResponse {
  projects: PostHogProjectSummary[];
  total_projects: number;
}

export interface PostHogConnectionStatus {
  is_connected: boolean;
  connection_status: 'connected' | 'disconnected' | 'error' | 'expired' | string;
  auth_type: string;
  provider_endpoint?: string | null;
  provider_property_id?: string | null;
  provider_property_name?: string | null;
  last_validated_at?: string | null;
  last_sync_at?: string | null;
  last_sync_error?: string | null;
  event_mapping?: Record<string, string> | null;
}

export interface PostHogSyncResponse {
  success: boolean;
  records_synced: number;
  events_processed: number;
  message: string;
  error?: string | null;
}

export interface MixpanelConnectionStatus {
  is_connected: boolean;
  connection_status: 'connected' | 'disconnected' | 'error' | string;
  auth_type: string;
  region?: string | null;
  provider_endpoint?: string | null;
  provider_property_id?: string | null;
  provider_property_name?: string | null;
  service_account_username?: string | null;
  last_validated_at?: string | null;
  last_sync_at?: string | null;
  last_sync_error?: string | null;
  event_mapping?: Record<string, string> | null;
  tracked_stages?: string[] | null;
}

export interface MixpanelSyncResponse {
  success: boolean;
  records_synced: number;
  events_processed: number;
  message: string;
  error?: string | null;
}

export interface DataCoverage {
  analytics_source: string;
  commerce_source: string;
  available_sources: string[];
  sessions_available: boolean;
  product_views_available: boolean;
  add_to_carts_available: boolean;
  checkouts_available: boolean;
  missing_metrics: string[];
}

export interface FunnelStageMetric {
  stage: string;
  count: number;
  conversion_rate?: number | null;
  dropoff_rate?: number | null;
  data_source: string;
  available: boolean;
}

export interface SegmentBreakdown {
  segment_value: string;
  views: number;
  add_to_carts: number;
  add_to_cart_rate?: number | null;
  purchases: number;
  conversion_rate?: number | null;
  revenue: number;
}

export interface KpiMetricValue {
  value?: number | null;
  previous_value?: number | null;
  change_pct?: number | null;
  available: boolean;
  source: string;
}

export interface DashboardKpiSet {
  revenue: KpiMetricValue;
  total_orders: KpiMetricValue;
  aov: KpiMetricValue;
  conversion_rate: KpiMetricValue;
  sessions: KpiMetricValue;
  add_to_cart_rate: KpiMetricValue;
  checkout_completion_rate: KpiMetricValue;
  gross_profit: KpiMetricValue;
}

export interface DailyTrendPoint {
  date: string;
  revenue: number;
  orders: number;
  sessions?: number | null;
  views?: number | null;
  add_to_carts?: number | null;
  conversion_rate?: number | null;
}

export interface DashboardProductIntelligence {
  id: string;
  title: string;
  handle?: string | null;
  product_type?: string | null;
  vendor?: string | null;
  price?: number | null;
  unit_cost?: number | null;
  views?: number | null;
  add_to_carts?: number | null;
  add_to_cart_rate?: number | null;
  purchases: number;
  conversion_rate?: number | null;
  revenue: number;
  gross_margin_pct?: number | null;
  inventory_quantity: number;
  performance_status: 'healthy' | 'leak_detected' | 'low_stock' | 'out_of_stock' | 'insufficient_data' | string;
  views_available: boolean;
  views_source?: string | null;
}

export interface DashboardLeakSummary {
  total_leaks: number;
  severity_breakdown: {
    critical: number;
    high: number;
    medium: number;
    low: number;
  };
  highest_priority_leak?: DetectedLeak | null;
}

export interface DashboardRecommendationSummary {
  id: string;
  title: string;
  priority: 'high' | 'medium' | 'low' | string;
  priority_score?: number | null;
  target_stage: string;
  detected_problem: string;
  suggested_action: string;
  supporting_evidence: Record<string, any>;
  potential_impact_estimate?: number | null;
  status: string;
  product_title?: string | null;
}

export interface IntegrationHealthItem {
  provider: string;
  display_name: string;
  role: string;
  is_connected: boolean;
  status: string;
  target_label?: string | null;
  last_sync_at?: string | null;
  last_sync_error?: string | null;
  data_available: boolean;
}

export interface DashboardOverviewResponse {
  store_id: string;
  shop_domain: string;
  is_demo: boolean;
  currency: string;
  period_start: string;
  period_end: string;
  previous_period_start: string;
  previous_period_end: string;
  data_source: string;
  kpis: DashboardKpiSet;
  trends: DailyTrendPoint[];
  funnel_stages: FunnelStageMetric[];
  device_breakdown: SegmentBreakdown[];
  source_breakdown: SegmentBreakdown[];
  data_coverage: DataCoverage;
  products: DashboardProductIntelligence[];
  leak_summary: DashboardLeakSummary;
  top_recommendations: DashboardRecommendationSummary[];
  integrations: IntegrationHealthItem[];
}
