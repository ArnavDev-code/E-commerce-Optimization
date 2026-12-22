import React, { FormEvent, useEffect, useState } from 'react';
import { api } from '../api/client';
import { Experiment, ExperimentResult } from '../types';

type ResultForm = {
  metric_name: string;
  control_value: string;
  treatment_value: string;
  control_sample_size: string;
  treatment_sample_size: string;
  merchant_conclusion: string;
};

const EMPTY_RESULT: ResultForm = {
  metric_name: '',
  control_value: '',
  treatment_value: '',
  control_sample_size: '',
  treatment_sample_size: '',
  merchant_conclusion: '',
};

export const Experiments: React.FC = () => {
  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [activeForm, setActiveForm] = useState<string | null>(null);
  const [resultForm, setResultForm] = useState<ResultForm>(EMPTY_RESULT);
  const [saving, setSaving] = useState(false);

  const loadExperiments = async () => {
    setLoading(true);
    try {
      setExperiments(await api.get<Experiment[]>('/experiments'));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load experiments');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadExperiments();
  }, []);

  const updateStatus = async (experiment: Experiment, status: 'completed' | 'cancelled') => {
    try {
      const updated = await api.patch<Experiment>(`/experiments/${experiment.id}`, { status });
      setExperiments((previous) =>
        previous.map((item) => (item.id === updated.id ? updated : item)),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update experiment');
    }
  };

  const saveResult = async (event: FormEvent, experiment: Experiment) => {
    event.preventDefault();
    const control = Number(resultForm.control_value);
    const treatment = Number(resultForm.treatment_value);
    const controlSample = Number(resultForm.control_sample_size);
    const treatmentSample = Number(resultForm.treatment_sample_size);
    if (
      !resultForm.metric_name.trim() ||
      !Number.isFinite(control) ||
      !Number.isFinite(treatment) ||
      !Number.isInteger(controlSample) ||
      !Number.isInteger(treatmentSample) ||
      controlSample < 0 ||
      treatmentSample < 0
    ) {
      setError('Enter a metric, finite measured values, and non-negative sample sizes.');
      return;
    }

    setSaving(true);
    try {
      const result = await api.post<ExperimentResult>(`/experiments/${experiment.id}/results`, {
        metric_name: resultForm.metric_name.trim(),
        control_value: control,
        treatment_value: treatment,
        control_sample_size: controlSample,
        treatment_sample_size: treatmentSample,
        merchant_conclusion: resultForm.merchant_conclusion || null,
      });
      setExperiments((previous) =>
        previous.map((item) =>
          item.id === experiment.id
            ? { ...item, results: [...(item.results ?? []), result] }
            : item,
        ),
      );
      setActiveForm(null);
      setResultForm(EMPTY_RESULT);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to record experiment result');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold text-slate-900">CRO Experiments</h1>
        <p className="mt-1 text-sm text-slate-500">
          Track approved changes and record measured outcomes. Statistical significance is not inferred by this workflow.
        </p>
      </header>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-sm text-slate-500">
          Loading experiments…
        </div>
      ) : experiments.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-sm text-slate-600">
          No experiments yet. Accept a recommendation and choose “Start Experiment” to begin.
        </div>
      ) : (
        <div className="space-y-4">
          {experiments.map((experiment) => (
            <article key={experiment.id} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="font-semibold text-slate-900">{experiment.name}</h2>
                  <p className="mt-1 text-xs text-slate-500">
                    {experiment.experiment_type === 'before_after'
                      ? 'Before/after comparison; not a randomized A/B test.'
                      : 'A/B test; confirm traffic allocation was randomized.'}
                    {' · '}Metric: {experiment.metric_to_track || 'Not specified'}
                  </p>
                  <p className="mt-2 text-sm text-slate-700">{experiment.hypothesis}</p>
                </div>
                <span className="rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold uppercase text-blue-700">
                  {experiment.status}
                </span>
              </div>

              <div className="grid gap-3 text-sm md:grid-cols-2">
                <div className="rounded-lg bg-slate-50 p-3">
                  <strong className="block text-xs uppercase text-slate-500">Control</strong>
                  <span>{experiment.control_description || 'Not recorded'}</span>
                </div>
                <div className="rounded-lg bg-blue-50/60 p-3">
                  <strong className="block text-xs uppercase text-blue-700">Treatment</strong>
                  <span>{experiment.treatment_description || 'Not recorded'}</span>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                {experiment.status === 'running' && (
                  <>
                    <button
                      onClick={() => {
                        setActiveForm(activeForm === experiment.id ? null : experiment.id);
                        setError(null);
                      }}
                      className="rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-700"
                    >
                      Record measured result
                    </button>
                    <button
                      onClick={() => updateStatus(experiment, 'completed')}
                      className="rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      Complete experiment
                    </button>
                    <button
                      onClick={() => updateStatus(experiment, 'cancelled')}
                      className="rounded-lg bg-slate-100 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-200"
                    >
                      Cancel
                    </button>
                  </>
                )}
              </div>

              {activeForm === experiment.id && (
                <form
                  onSubmit={(event) => saveResult(event, experiment)}
                  className="grid gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 md:grid-cols-2"
                >
                  <label className="text-xs font-medium text-slate-700">
                    Metric name
                    <input
                      value={resultForm.metric_name}
                      onChange={(event) => setResultForm({ ...resultForm, metric_name: event.target.value })}
                      className="mt-1 w-full rounded border border-slate-300 p-2"
                      required
                    />
                  </label>
                  <label className="text-xs font-medium text-slate-700">
                    Merchant conclusion (optional)
                    <input
                      value={resultForm.merchant_conclusion}
                      onChange={(event) => setResultForm({ ...resultForm, merchant_conclusion: event.target.value })}
                      className="mt-1 w-full rounded border border-slate-300 p-2"
                    />
                  </label>
                  {([
                    ['control_value', 'Control value'],
                    ['treatment_value', 'Treatment value'],
                    ['control_sample_size', 'Control sample size'],
                    ['treatment_sample_size', 'Treatment sample size'],
                  ] as const).map(([field, label]) => (
                    <label key={field} className="text-xs font-medium text-slate-700">
                      {label}
                      <input
                        type="number"
                        step="any"
                        min={field.includes('sample_size') ? 0 : undefined}
                        value={resultForm[field]}
                        onChange={(event) => setResultForm({ ...resultForm, [field]: event.target.value })}
                        className="mt-1 w-full rounded border border-slate-300 p-2"
                        required
                      />
                    </label>
                  ))}
                  <div className="flex items-end gap-2">
                    <button
                      type="submit"
                      disabled={saving}
                      className="rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
                    >
                      {saving ? 'Saving…' : 'Save result'}
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveForm(null)}
                      className="rounded-lg bg-white px-3 py-2 text-xs font-semibold text-slate-600"
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              )}

              {(experiment.results?.length ?? 0) > 0 && (
                <div className="space-y-2 border-t border-slate-100 pt-3">
                  <h3 className="text-xs font-bold uppercase text-slate-600">Recorded outcomes</h3>
                  {experiment.results?.map((result) => (
                    <div key={result.id} className="rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                      <strong>{result.metric_name}</strong>: {result.control_value} → {result.treatment_value}
                      {' · '}Change: {result.absolute_change}
                      {result.relative_change_pct == null
                        ? ' (relative change unavailable from a zero control value)'
                        : ` (${Number(result.relative_change_pct).toFixed(2)}%)`}
                      {' · '}Statistical significance: not calculated
                      {result.merchant_conclusion && <p className="mt-1">{result.merchant_conclusion}</p>}
                    </div>
                  ))}
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
};
