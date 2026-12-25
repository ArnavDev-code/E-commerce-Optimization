import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { AppSuggestions } from '../components/AppSuggestions';
import { Experiment, Recommendation } from '../types';
import { formatCurrency } from '../utils/format';
import {
  Lightbulb,
  Sparkles,
  CheckCircle2,
  XCircle,
  Clock,
  TrendingUp,
  Package,
  ChevronDown,
  ChevronUp,
  Sliders,
} from 'lucide-react';

export const Recommendations: React.FC = () => {
  const navigate = useNavigate();
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [experimentResultCount, setExperimentResultCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [priorityFilter, setPriorityFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [stageFilter, setStageFilter] = useState('all');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [aiConsent, setAiConsent] = useState<boolean | null>(null);
  const [geminiEnabled, setGeminiEnabled] = useState(false);
  const [emptyState, setEmptyState] = useState<
    'not_run' | 'insufficient_data' | 'no_leaks' | 'no_recommendations' | null
  >('not_run');
  const [savingConsent, setSavingConsent] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  // Note editing state
  const [editingNoteId, setEditingNoteId] = useState<string | null>(null);
  const [noteText, setNoteText] = useState('');

  const fetchRecommendations = async () => {
    setLoading(true);
    try {
      const [data, evaluation] = await Promise.all([
        api.get<Recommendation[]>('/recommendations'),
        api.get<{ status: string }>('/recommendations/evaluation-status'),
      ]);
      setRecommendations(data);
      setLoadError(null);
      setEmptyState(
        data.length
          ? null
          : evaluation.status === 'insufficient_data' ||
              evaluation.status === 'no_leaks' ||
              evaluation.status === 'no_recommendations'
            ? evaluation.status
            : 'not_run',
      );
    } catch (err) {
      console.error('Failed to load recommendations', err);
      setLoadError(err instanceof Error ? err.message : 'Failed to load recommendations');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchRecommendations();
    api.get<{ ai_data_consent: boolean; gemini_enabled: boolean }>('/recommendations/consent')
      .then((result) => {
        setAiConsent(result.ai_data_consent);
        setGeminiEnabled(result.gemini_enabled);
      })
      .catch((err) => console.error('Failed to load AI data consent', err));
    api.get<Experiment[]>('/experiments')
      .then((experiments) => {
        setExperimentResultCount(
          experiments.reduce((total, experiment) => total + (experiment.results?.length ?? 0), 0),
        );
      })
      .catch((err) => console.error('Failed to load experiment results', err));
  }, []);

  const handleConsentChange = async (consented: boolean) => {
    setSavingConsent(true);
    setActionError(null);
    try {
      const result = await api.put<{ ai_data_consent: boolean; gemini_enabled: boolean }>('/recommendations/consent', {
        ai_data_consent: consented,
      });
      setAiConsent(result.ai_data_consent);
      setGeminiEnabled(result.gemini_enabled);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to update AI data consent');
    } finally {
      setSavingConsent(false);
    }
  };

  const handleGenerate = async () => {
    setGenerating(true);
    setActionError(null);
    try {
      const refreshed = await api.post<Recommendation[]>('/recommendations/generate', {});
      setRecommendations(refreshed);
      if (refreshed.length) {
        setEmptyState(null);
      } else {
        const evaluation = await api.get<{ status: string }>('/recommendations/evaluation-status');
        setEmptyState(
          evaluation.status === 'insufficient_data' ||
            evaluation.status === 'no_leaks' ||
            evaluation.status === 'no_recommendations'
            ? evaluation.status
            : 'not_run',
        );
      }
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Error generating recommendations');
    } finally {
      setGenerating(false);
    }
  };

  const handleStartExperiment = async (recommendation: Recommendation) => {
    setActionError(null);
    try {
      const experiment = await api.post<Experiment>('/experiments', {
        recommendation_id: recommendation.id,
      });
      setRecommendations((prev) =>
        prev.map((item) =>
          item.id === recommendation.id ? { ...item, status: 'experiment_running' } : item,
        ),
      );
      navigate('/experiments', { state: { experimentId: experiment.id } });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to start experiment');
    }
  };

  const handleStatusUpdate = async (id: string, newStatus: string) => {
    setActionError(null);
    try {
      const updated = await api.patch<Recommendation>(`/recommendations/${id}/status`, {
        status: newStatus,
      });
      setRecommendations((prev) =>
        prev.map((r) => (r.id === id ? updated : r))
      );
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Error updating recommendation status');
    }
  };

  const handleSaveNotes = async (id: string) => {
    setActionError(null);
    try {
      const updated = await api.patch<Recommendation>(`/recommendations/${id}/status`, {
        status: recommendations.find((r) => r.id === id)?.status || 'new',
        merchant_notes: noteText,
      });
      setRecommendations((prev) =>
        prev.map((r) => (r.id === id ? updated : r))
      );
      setEditingNoteId(null);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Error saving notes');
    }
  };

  // Filter recommendations
  const filtered = recommendations.filter((r) => {
    if (priorityFilter !== 'all' && r.priority.toLowerCase() !== priorityFilter.toLowerCase()) {
      return false;
    }
    if (statusFilter !== 'all') {
      const s = r.status.toLowerCase();
      if (statusFilter === 'accepted' && s !== 'accepted' && s !== 'approved') return false;
      if (statusFilter === 'new' && s !== 'new' && s !== 'pending') return false;
      if (statusFilter !== 'accepted' && statusFilter !== 'new' && s !== statusFilter) return false;
    }
    if (stageFilter !== 'all' && r.target_stage.toLowerCase() !== stageFilter.toLowerCase()) {
      return false;
    }
    if (categoryFilter !== 'all' && r.cro_category?.toLowerCase() !== categoryFilter) {
      return false;
    }
    return true;
  });

  // KPI calculations
  const highPriorityCount = recommendations.filter((r) => r.priority === 'high').length;
  const acceptedCount = recommendations.filter((r) =>
    ['accepted', 'approved', 'in_progress', 'experiment_running'].includes(r.status),
  ).length;
  const implementedCount = recommendations.filter((r) => r.status === 'implemented').length;
  const totalPotentialProfit = recommendations.reduce(
    (sum, r) => sum + (Number(r.potential_impact_estimate) || 0),
    0
  );
  const hasProfitEstimate = recommendations.some((r) => r.potential_impact_estimate != null);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
            <Lightbulb className="w-6 h-6 text-amber-500" />
            AI CRO Recommendations
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Prioritized by conversion lift, statistical evidence quality, product margins, and feasibility.
          </p>
        </div>
        <button
          onClick={handleGenerate}
          disabled={generating}
          className="inline-flex items-center gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-4 py-2.5 rounded-lg shadow-sm transition disabled:opacity-50"
        >
          <Sparkles className={`w-3.5 h-3.5 ${generating ? 'animate-spin' : ''}`} />
          {generating ? 'Evaluating Store Leaks...' : 'Regenerate Recommendations'}
        </button>
      </div>

      <AppSuggestions />

      {actionError && (
        <div
          role="alert"
          className="flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800"
        >
          <span>{actionError}</span>
          <button
            type="button"
            onClick={() => setActionError(null)}
            className="text-rose-600 hover:text-rose-800 font-semibold"
          >
            Dismiss
          </button>
        </div>
      )}

      <section className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-bold text-slate-900">Gemini data processing consent</h2>
            <p className="text-xs text-slate-500 mt-1 max-w-3xl">
              When enabled, diagnosis and recommendation generation may send aggregated funnel, inventory, margin,
              and advertising metrics to Gemini. Product names are anonymized; customer details, raw events,
              account identifiers, and credentials are excluded.
              Without consent, the deterministic recommendation engine is used.
            </p>
            <p className="text-[11px] text-slate-500 mt-1">
              {geminiEnabled
                ? 'Gemini is configured on the backend.'
                : 'Gemini is not enabled on the backend; generation uses deterministic recommendations.'}
            </p>
          </div>
          <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 shrink-0">
            <input
              type="checkbox"
              checked={aiConsent ?? false}
              disabled={aiConsent === null || savingConsent}
              onChange={(event) => handleConsentChange(event.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
            />
            {savingConsent ? 'Saving…' : aiConsent ? 'Consent enabled' : 'Consent disabled'}
          </label>
        </div>
      </section>

      {/* KPI Overview Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider block">
            Total Recommendations
          </span>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="text-2xl font-extrabold text-slate-900">{recommendations.length}</span>
            <span className="text-xs text-slate-400">active interventions</span>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-rose-200/80 shadow-sm bg-rose-50/20">
          <span className="text-xs font-semibold text-rose-800 uppercase tracking-wider block">
            High Priority Interventions
          </span>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="text-2xl font-extrabold text-rose-600">{highPriorityCount}</span>
            <span className="text-xs text-rose-600/80">score &ge; 70</span>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-emerald-200/80 shadow-sm bg-emerald-50/20">
          <span className="text-xs font-semibold text-emerald-800 uppercase tracking-wider block">
            Modeled Profit Impact
          </span>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="text-2xl font-extrabold text-emerald-600 font-mono">
              {hasProfitEstimate ? formatCurrency(totalPotentialProfit) : 'Unavailable'}
            </span>
            <span className="text-[11px] text-emerald-700">
              {hasProfitEstimate ? 'deterministic estimate' : 'no validated recovery model'}
            </span>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-blue-200/80 shadow-sm bg-blue-50/20">
          <span className="text-xs font-semibold text-blue-800 uppercase tracking-wider block">
            Merchant Accepted / Active
          </span>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="text-2xl font-extrabold text-blue-700">{acceptedCount}</span>
            <span className="text-xs text-blue-600/80">in experiment pipeline</span>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-violet-200/80 shadow-sm bg-violet-50/20">
          <span className="text-xs font-semibold text-violet-800 uppercase tracking-wider block">
            Implemented Recommendations
          </span>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="text-2xl font-extrabold text-violet-700">{implementedCount}</span>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-cyan-200/80 shadow-sm bg-cyan-50/20">
          <span className="text-xs font-semibold text-cyan-800 uppercase tracking-wider block">
            Recorded Experiment Results
          </span>
          <div className="flex items-baseline gap-2 mt-1">
            <span className="text-2xl font-extrabold text-cyan-700">{experimentResultCount}</span>
          </div>
        </div>
      </div>

      {/* Filter Toolbar */}
      <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2">
            <Sliders className="w-4 h-4 text-slate-400" />
            <span className="text-xs font-semibold text-slate-600">Filters:</span>
          </div>

          <select
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
            className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5 bg-slate-50 text-slate-700 focus:bg-white"
          >
            <option value="all">All Priorities</option>
            <option value="high">High Priority (&ge;70)</option>
            <option value="medium">Medium Priority (40-69)</option>
            <option value="low">Low Priority (&lt;40)</option>
          </select>

          <select
            value={stageFilter}
            onChange={(e) => setStageFilter(e.target.value)}
            className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5 bg-slate-50 text-slate-700 focus:bg-white"
          >
            <option value="all">All Funnel Stages</option>
            <option value="product_page">Product Page</option>
            <option value="cart">Cart Drawer / Page</option>
            <option value="checkout">Checkout Step</option>
            <option value="post_purchase">Post-Purchase</option>
          </select>

          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5 bg-slate-50 text-slate-700 focus:bg-white"
          >
            <option value="all">All CRO Categories</option>
            <option value="product_page">Product-page CRO</option>
            <option value="cart">Cart CRO</option>
            <option value="checkout">Checkout CRO</option>
            <option value="paid_acquisition">Paid acquisition CRO</option>
            <option value="profitability">Profitability CRO</option>
          </select>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5 bg-slate-50 text-slate-700 focus:bg-white"
          >
            <option value="all">All Statuses</option>
            <option value="new">New / Pending</option>
            <option value="accepted">Accepted / Approved</option>
            <option value="in_progress">In Progress</option>
            <option value="experiment_running">Experiment Running</option>
            <option value="implemented">Implemented</option>
            <option value="completed">Completed</option>
            <option value="rejected">Rejected</option>
            <option value="archived">Archived</option>
          </select>
        </div>

        <span className="text-xs text-slate-500">
          Showing <strong>{filtered.length}</strong> of {recommendations.length} recommendations
        </span>
      </div>

      {/* Recommendations List */}
      <div className="space-y-4">
        {loading ? (
          <div className="bg-white p-12 text-center rounded-xl border border-slate-200 text-xs text-slate-400">
            Loading recommendations...
          </div>
        ) : loadError ? (
          <div className="bg-white p-12 text-center rounded-xl border border-rose-200 text-xs text-rose-700">
            Could not load recommendations: {loadError}
          </div>
        ) : recommendations.length === 0 ? (
          <div className="bg-white p-12 text-center rounded-xl border border-slate-200 space-y-3">
            <Lightbulb className="w-8 h-8 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-700">
              {emptyState === 'no_leaks'
                ? 'No significant leaks were detected in the evaluated period.'
                : emptyState === 'insufficient_data'
                ? 'There is not enough recent product traffic to evaluate leaks reliably.'
                : emptyState === 'no_recommendations'
                ? 'Leaks were detected, but no recommendation candidates were produced.'
                : 'Store evaluation has not been run yet.'}
            </p>
            <p className="text-xs text-slate-500">
              {emptyState === 'insufficient_data'
                ? 'Connect and sync analytics data, then evaluate again after the minimum sample thresholds are met.'
                : emptyState === 'no_leaks'
                ? 'The evaluation uses available merchant data and does not create recommendations without evidence.'
                : 'Regeneration evaluates recent store data first, then creates recommendations only for detected leaks.'}
            </p>
            {!aiConsent && (
              <p className="text-xs text-slate-500">
                Gemini consent is disabled; recommendations remain deterministic.
              </p>
            )}
            <button
              onClick={handleGenerate}
              disabled={generating}
              className="text-xs text-blue-600 font-semibold hover:underline"
            >
              Evaluate store data and generate recommendations
            </button>
          </div>
        ) : filtered.length === 0 ? (
          <div className="bg-white p-12 text-center rounded-xl border border-slate-200 text-xs text-slate-500">
            No recommendations match the selected filters.
          </div>
        ) : (
          filtered.map((rec) => {
            const isExpanded = expandedId === rec.id;
            const score = rec.priority_score ? Number(rec.priority_score) : 50;
            const breakdown = rec.priority_breakdown;
            const experimentSpec = rec.experiment_spec ?? {};
            const verifiedObservations = Array.isArray(experimentSpec.verified_observations)
              ? experimentSpec.verified_observations.filter((item): item is string => typeof item === 'string')
              : [];
            const potentialExplanations = Array.isArray(experimentSpec.potential_explanations)
              ? experimentSpec.potential_explanations.filter((item): item is string => typeof item === 'string')
              : [];
            const evidenceItems = Array.isArray(rec.supporting_evidence?.evidence_items)
              ? rec.supporting_evidence.evidence_items as Array<Record<string, unknown>>
              : [];
            const secondaryKpis = Array.isArray(experimentSpec.secondary_kpis)
              ? experimentSpec.secondary_kpis.filter((item): item is string => typeof item === 'string')
              : [];
            const implementationSteps = Array.isArray(experimentSpec.implementation_steps)
              ? experimentSpec.implementation_steps.filter((item): item is string => typeof item === 'string')
              : [];

            return (
              <div
                key={rec.id}
                className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden transition hover:border-slate-300"
              >
                {/* Main Card Header */}
                <div className="p-5">
                  <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                    {/* Left: Priority Badge & Title */}
                    <div className="space-y-2 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        {/* Score Pill */}
                        <div
                          className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-bold border ${
                            score >= 70
                              ? 'bg-rose-50 border-rose-200 text-rose-700'
                              : score >= 40
                              ? 'bg-amber-50 border-amber-200 text-amber-700'
                              : 'bg-slate-50 border-slate-200 text-slate-600'
                          }`}
                        >
                          <TrendingUp className="w-3.5 h-3.5" />
                          <span>Priority Score: {score.toFixed(0)}/100</span>
                        </div>

                        {/* Stage Badge */}
                        <span className="text-[10px] font-bold uppercase tracking-wider bg-slate-100 text-slate-600 px-2.5 py-1 rounded-full border border-slate-200">
                          {rec.target_stage.replace(/_/g, ' ')}
                        </span>
                        <span className="text-[10px] font-bold uppercase tracking-wider bg-emerald-50 text-emerald-700 px-2.5 py-1 rounded-full border border-emerald-200">
                          {rec.confidence_level} confidence
                        </span>
                        {rec.cro_category && (
                          <span className="text-[10px] font-bold uppercase tracking-wider bg-indigo-50 text-indigo-700 px-2.5 py-1 rounded-full border border-indigo-200">
                            {rec.cro_category.replace(/_/g, ' ')}
                          </span>
                        )}

                        {/* Status Badge */}
                        <span
                          className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${
                            rec.status === 'accepted' ||
                            rec.status === 'approved' ||
                            rec.status === 'completed' ||
                            rec.status === 'implemented'
                              ? 'bg-emerald-100 text-emerald-800'
                              : rec.status === 'rejected'
                              ? 'bg-slate-100 text-slate-500 line-through'
                              : rec.status === 'archived'
                              ? 'bg-slate-100 text-slate-500'
                              : rec.status === 'in_progress' || rec.status === 'experiment_running'
                              ? 'bg-blue-100 text-blue-800'
                              : 'bg-indigo-50 text-indigo-700'
                          }`}
                        >
                          {rec.status.replace(/_/g, ' ')}
                        </span>
                      </div>

                      <h3 className="text-base font-bold text-slate-900 leading-snug">
                        {rec.title}
                      </h3>

                      {rec.product_title && (
                        <div className="flex items-center gap-2 text-xs text-slate-500">
                          <Package className="w-3.5 h-3.5 text-slate-400" />
                          <span>Target: <strong className="text-slate-700">{rec.product_title}</strong></span>
                          {rec.product_price && (
                            <span className="font-mono text-slate-600">
                              ({formatCurrency(Number(rec.product_price))})
                            </span>
                          )}
                        </div>
                      )}
                    </div>

                    {/* Right: Profit Impact & Action Workflow */}
                    <div className="flex flex-col sm:items-end justify-between gap-3 shrink-0">
                      {rec.potential_impact_estimate !== null && rec.potential_impact_estimate !== undefined ? (
                        <div className="sm:text-right">
                          <span className="text-[10px] uppercase font-bold text-emerald-700 tracking-wider block">
                            Est. Monthly Profit Lift
                          </span>
                          <span className="text-lg font-extrabold text-emerald-600 font-mono">
                            +{formatCurrency(Number(rec.potential_impact_estimate))}
                          </span>
                        </div>
                      ) : (
                        <div className="sm:text-right bg-amber-50 border border-amber-200 rounded px-2.5 py-1">
                          <span className="text-[10px] font-semibold text-amber-800 block">
                            No validated profit estimate
                          </span>
                          <span className="text-[10px] text-amber-700">
                            A measured recovery model is required; COGS alone is not enough.
                          </span>
                        </div>
                      )}

                      {/* Status Action Buttons */}
                      <div className="flex items-center gap-2">
                        {rec.status === 'new' && (
                          <>
                            <button
                              onClick={() => handleStatusUpdate(rec.id, 'accepted')}
                              className="inline-flex items-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold px-3 py-1.5 rounded-lg transition"
                            >
                              <CheckCircle2 className="w-3.5 h-3.5" />
                              <span>Accept</span>
                            </button>
                            <button
                              onClick={() => handleStatusUpdate(rec.id, 'rejected')}
                              className="inline-flex items-center gap-1 bg-slate-100 hover:bg-slate-200 text-slate-600 text-xs font-semibold px-2.5 py-1.5 rounded-lg transition"
                            >
                              <XCircle className="w-3.5 h-3.5" />
                              <span>Reject</span>
                            </button>
                          </>
                        )}

                        {(rec.status === 'accepted' || rec.status === 'in_progress') && (
                          <button
                            onClick={() => handleStartExperiment(rec)}
                            className="inline-flex items-center gap-1 bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-3 py-1.5 rounded-lg transition"
                          >
                            <Clock className="w-3.5 h-3.5" />
                            <span>Start Experiment</span>
                          </button>
                        )}

                        {rec.status === 'experiment_running' && (
                          <button
                            onClick={() => navigate('/experiments')}
                            className="inline-flex items-center gap-1 bg-blue-50 text-blue-700 text-xs font-semibold px-3 py-1.5 rounded-lg transition"
                          >
                            <Clock className="w-3.5 h-3.5" />
                            <span>View Experiment</span>
                          </button>
                        )}

                        {(rec.status === 'in_progress' || rec.status === 'experiment_running') && (
                          <button
                            onClick={() => handleStatusUpdate(rec.id, 'implemented')}
                            className="inline-flex items-center gap-1 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold px-3 py-1.5 rounded-lg transition"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            <span>Mark Implemented</span>
                          </button>
                        )}

                        {rec.status === 'implemented' && (
                          <button
                            onClick={() => handleStatusUpdate(rec.id, 'archived')}
                            className="inline-flex items-center gap-1 bg-slate-100 hover:bg-slate-200 text-slate-600 text-xs font-semibold px-3 py-1.5 rounded-lg transition"
                          >
                            Archive
                          </button>
                        )}

                        <button
                          onClick={() => setExpandedId(isExpanded ? null : rec.id)}
                          className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg hover:bg-slate-100 transition"
                          title="Toggle details"
                        >
                          {isExpanded ? (
                            <ChevronUp className="w-4 h-4" />
                          ) : (
                            <ChevronDown className="w-4 h-4" />
                          )}
                        </button>
                      </div>
                    </div>
                  </div>

                  {/* Core Action & Reason Preview */}
                  <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                    <div className="p-3 bg-slate-50 border border-slate-200/80 rounded-lg">
                      <span className="font-bold text-slate-800 uppercase tracking-wider text-[10px] block mb-1">
                        Suggested Intervention
                      </span>
                      <p className="text-slate-700 leading-relaxed">{rec.suggested_action}</p>
                    </div>

                    <div className="p-3 bg-slate-50 border border-slate-200/80 rounded-lg">
                      <span className="font-bold text-slate-800 uppercase tracking-wider text-[10px] block mb-1">
                        Business Justification
                      </span>
                      <p className="text-slate-700 leading-relaxed">{rec.business_reason}</p>
                    </div>
                  </div>
                </div>

                {/* Expanded Scoring Breakdown and Diagnostics */}
                {isExpanded && (
                  <div className="border-t border-slate-100 bg-slate-50/50 p-5 space-y-5">
                    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                      <div className="bg-white p-4 rounded-lg border border-emerald-200">
                        <h4 className="text-xs font-bold uppercase tracking-wider text-emerald-800 mb-2">
                          Verified observations
                        </h4>
                        {verifiedObservations.length > 0 ? (
                          <ul className="list-disc pl-4 space-y-1 text-xs text-slate-700">
                            {verifiedObservations.map((observation, index) => <li key={index}>{observation}</li>)}
                          </ul>
                        ) : (
                          <p className="text-xs text-slate-500">See the source evidence below; no additional facts were supplied.</p>
                        )}
                      </div>
                      <div className="bg-white p-4 rounded-lg border border-amber-200">
                        <h4 className="text-xs font-bold uppercase tracking-wider text-amber-800 mb-2">
                          Hypotheses requiring validation
                        </h4>
                        {potentialExplanations.length > 0 ? (
                          <ul className="list-disc pl-4 space-y-1 text-xs text-slate-700">
                            {potentialExplanations.map((hypothesis, index) => <li key={index}>{hypothesis}</li>)}
                          </ul>
                        ) : (
                          <p className="text-xs text-slate-500">No hypotheses were recorded.</p>
                        )}
                      </div>
                    </div>

                    {evidenceItems.length > 0 && (
                      <div className="bg-white p-4 rounded-lg border border-slate-200">
                        <h4 className="text-xs font-bold uppercase tracking-wider text-slate-800 mb-2">
                          Evidence and source attribution
                        </h4>
                        <div className="space-y-2">
                          {evidenceItems.map((item, index) => (
                            <div key={String(item.evidence_id ?? index)} className="text-xs text-slate-700">
                              <span className="font-semibold">{String(item.metric_name ?? 'Metric')}</span>
                              {': '}{String(item.observed_value ?? 'Unavailable')}
                              {' · '}{String(item.source_provider ?? 'source unavailable')}
                              {item.baseline_value != null && <> · baseline {String(item.baseline_value)}</>}
                              {item.reporting_period != null && <> · {String(item.reporting_period)}</>}
                            </div>
                          ))}
                        </div>
                        {rec.evidence_refs && rec.evidence_refs.length > 0 && (
                          <p className="text-[10px] text-slate-500 mt-2">
                            Referenced evidence: {rec.evidence_refs.join(', ')}
                          </p>
                        )}
                      </div>
                    )}

                    {(typeof experimentSpec.control_experience === 'string' ||
                      typeof experimentSpec.treatment_experience === 'string') && (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        <div className="bg-white p-3 rounded-lg border border-slate-200 text-xs">
                          <strong className="block text-slate-800 mb-1">Control experience</strong>
                          {String(experimentSpec.control_experience || 'Not specified')}
                        </div>
                        <div className="bg-white p-3 rounded-lg border border-blue-200 text-xs">
                          <strong className="block text-blue-800 mb-1">Treatment experience</strong>
                          {String(experimentSpec.treatment_experience || 'Not specified')}
                        </div>
                      </div>
                    )}

                    {(implementationSteps.length > 0 || secondaryKpis.length > 0) && (
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                        {implementationSteps.length > 0 && (
                          <div>
                            <strong className="block text-slate-800 mb-1">Implementation steps</strong>
                            <ol className="list-decimal pl-4 space-y-1 text-slate-600">
                              {implementationSteps.map((step, index) => <li key={index}>{step}</li>)}
                            </ol>
                          </div>
                        )}
                        <div>
                          <strong className="block text-slate-800 mb-1">Measurement</strong>
                          <p className="text-slate-600">Primary KPI: {rec.metric_to_monitor}</p>
                          {secondaryKpis.length > 0 && (
                            <p className="text-slate-600 mt-1">Secondary KPIs: {secondaryKpis.join(', ')}</p>
                          )}
                          {typeof experimentSpec.measurement_guidance === 'string' && (
                            <p className="text-slate-600 mt-1">{experimentSpec.measurement_guidance}</p>
                          )}
                        </div>
                      </div>
                    )}

                    {/* Multi-Factor Score Breakdown Bars */}
                    {breakdown && (
                      <div className="space-y-3">
                        <span className="text-xs font-bold text-slate-800 uppercase tracking-wider block">
                          Transparent 4-Factor Prioritization Model
                        </span>
                        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                          {/* Impact */}
                          <div className="bg-white p-3 rounded-lg border border-slate-200">
                            <div className="flex justify-between text-xs mb-1">
                              <span className="text-slate-600 font-medium">Impact (35%)</span>
                              <span className="font-bold text-slate-900 font-mono">
                                {breakdown.impact_score}/100
                              </span>
                            </div>
                            <div className="w-full bg-slate-100 h-2 rounded-full overflow-hidden">
                              <div
                                className="bg-rose-500 h-full rounded-full"
                                style={{ width: `${breakdown.impact_score}%` }}
                              />
                            </div>
                            <span className="text-[10px] text-slate-400 mt-1 block">
                              Based on leak severity & traffic volume
                            </span>
                          </div>

                          {/* Confidence */}
                          <div className="bg-white p-3 rounded-lg border border-slate-200">
                            <div className="flex justify-between text-xs mb-1">
                              <span className="text-slate-600 font-medium">Confidence (25%)</span>
                              <span className="font-bold text-slate-900 font-mono">
                                {breakdown.confidence_score}/100
                              </span>
                            </div>
                            <div className="w-full bg-slate-100 h-2 rounded-full overflow-hidden">
                              <div
                                className="bg-blue-500 h-full rounded-full"
                                style={{ width: `${breakdown.confidence_score}%` }}
                              />
                            </div>
                            <span className="text-[10px] text-slate-400 mt-1 block">
                              Statistical test & sample threshold
                            </span>
                          </div>

                          {/* Margin & Stock */}
                          <div className="bg-white p-3 rounded-lg border border-slate-200">
                            <div className="flex justify-between text-xs mb-1">
                              <span className="text-slate-600 font-medium">Margin & Stock (20%)</span>
                              <span className="font-bold text-slate-900 font-mono">
                                {breakdown.margin_stock_score}/100
                              </span>
                            </div>
                            <div className="w-full bg-slate-100 h-2 rounded-full overflow-hidden">
                              <div
                                className="bg-emerald-500 h-full rounded-full"
                                style={{ width: `${breakdown.margin_stock_score}%` }}
                              />
                            </div>
                            <span className="text-[10px] text-slate-400 mt-1 block">
                              {breakdown.inventory_units == null
                                ? 'Inventory unavailable'
                                : `Stock: ${breakdown.inventory_units} units`}
                              {' · '}{breakdown.cogs_provided ? 'COGS verified' : 'COGS pending'}
                            </span>
                          </div>

                          {/* Feasibility */}
                          <div className="bg-white p-3 rounded-lg border border-slate-200">
                            <div className="flex justify-between text-xs mb-1">
                              <span className="text-slate-600 font-medium">Feasibility (20%)</span>
                              <span className="font-bold text-slate-900 font-mono">
                                {breakdown.feasibility_score}/100
                              </span>
                            </div>
                            <div className="w-full bg-slate-100 h-2 rounded-full overflow-hidden">
                              <div
                                className="bg-amber-500 h-full rounded-full"
                                style={{ width: `${breakdown.feasibility_score}%` }}
                              />
                            </div>
                            <span className="text-[10px] text-slate-400 mt-1 block capitalize">
                              Effort: {rec.implementation_effort}
                            </span>
                          </div>
                        </div>
                      </div>
                    )}

                    {/* Prerequisites and Caveats */}
                    {rec.risks_or_prerequisites && rec.risks_or_prerequisites.length > 0 && (
                      <div className="p-3 bg-amber-50/50 border border-amber-200 rounded-lg text-xs space-y-1.5">
                        <span className="font-bold text-amber-900 uppercase tracking-wider text-[10px] block">
                          Prerequisites & Operational Notes
                        </span>
                        <ul className="pl-4 list-disc space-y-1 text-amber-800">
                          {rec.risks_or_prerequisites.map((risk, rIdx) => (
                            <li key={rIdx}>{risk}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* Merchant Notes Section */}
                    <div className="bg-white p-4 rounded-lg border border-slate-200 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-800 uppercase tracking-wider">
                          Merchant Implementation Notes
                        </span>
                        {editingNoteId !== rec.id && (
                          <button
                            onClick={() => {
                              setEditingNoteId(rec.id);
                              setNoteText(rec.merchant_notes || '');
                            }}
                            className="text-xs text-blue-600 hover:underline font-semibold"
                          >
                            {rec.merchant_notes ? 'Edit Notes' : '+ Add Note'}
                          </button>
                        )}
                      </div>

                      {editingNoteId === rec.id ? (
                        <div className="space-y-2">
                          <textarea
                            value={noteText}
                            onChange={(e) => setNoteText(e.target.value)}
                            placeholder="Add notes for your team (e.g., Assigned to Sarah for next week's sprint)..."
                            className="w-full text-xs p-2.5 border border-slate-300 rounded-lg focus:outline-none focus:ring-1 focus:ring-blue-500"
                            rows={3}
                          />
                          <div className="flex items-center gap-2">
                            <button
                              onClick={() => handleSaveNotes(rec.id)}
                              className="px-3 py-1 bg-blue-600 text-white text-xs font-semibold rounded-md hover:bg-blue-700"
                            >
                              Save Note
                            </button>
                            <button
                              onClick={() => setEditingNoteId(null)}
                              className="px-3 py-1 bg-slate-100 text-slate-600 text-xs font-semibold rounded-md hover:bg-slate-200"
                            >
                              Cancel
                            </button>
                          </div>
                        </div>
                      ) : (
                        <p className="text-xs text-slate-600 italic">
                          {rec.merchant_notes || 'No merchant notes recorded yet.'}
                        </p>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
