import React, { useState, useEffect, useCallback } from 'react';
import { api } from '../../api/client';
import {
  PostHogConnectionStatus,
  PostHogProjectSummary,
  PostHogProjectsResponse,
  PostHogSyncResponse,
} from '../../types';
import {
  Activity,
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  KeyRound,
  RefreshCw,
  Shield,
  Trash2,
  X,
} from 'lucide-react';

const ENDPOINT_PRESETS = [
  { label: 'PostHog US Cloud', value: 'https://us.posthog.com' },
  { label: 'PostHog EU Cloud', value: 'https://eu.posthog.com' },
  { label: 'Custom / Self-Hosted', value: 'custom' },
];

export const PostHogIntegrationCard: React.FC = () => {
  const [status, setStatus] = useState<PostHogConnectionStatus | null>(null);
  const [loadingStatus, setLoadingStatus] = useState(true);

  const [showConnectModal, setShowConnectModal] = useState(false);
  const [endpointPreset, setEndpointPreset] = useState('https://us.posthog.com');
  const [customEndpoint, setCustomEndpoint] = useState('');
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [authType] = useState<'personal_api_key'>('personal_api_key');
  const [connecting, setConnecting] = useState(false);

  const [showProjectModal, setShowProjectModal] = useState(false);
  const [projectsLoading, setProjectsLoading] = useState(false);
  const [projects, setProjects] = useState<PostHogProjectSummary[]>([]);
  const [selectedProject, setSelectedProject] = useState<PostHogProjectSummary | null>(null);

  const [syncing, setSyncing] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    setLoadingStatus(true);
    try {
      const data = await api.get<PostHogConnectionStatus>('/integrations/posthog/status');
      setStatus(data);
    } catch {
      setStatus(null);
    } finally {
      setLoadingStatus(false);
    }
  }, []);

  useEffect(() => {
    fetchStatus();
  }, [fetchStatus]);

  const handleConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    const endpoint = endpointPreset === 'custom' ? customEndpoint.trim() : endpointPreset;
    if (!apiKeyInput.trim() || !endpoint) return;

    setConnecting(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await api.post<PostHogConnectionStatus>('/integrations/posthog/connect', {
        api_key: apiKeyInput.trim(),
        endpoint,
        auth_type: authType,
      });
      setStatus(res);
      setApiKeyInput('');
      setShowConnectModal(false);
      setSuccessMsg('PostHog credentials validated and encrypted. Select a project to start syncing.');
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to validate PostHog credentials.');
    } finally {
      setConnecting(false);
    }
  };

  const handleOpenProjectSelector = async () => {
    setShowProjectModal(true);
    setProjectsLoading(true);
    setErrorMsg(null);
    try {
      const res = await api.get<PostHogProjectsResponse>('/integrations/posthog/projects');
      setProjects(res.projects);
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to fetch PostHog projects.');
      setShowProjectModal(false);
    } finally {
      setProjectsLoading(false);
    }
  };

  const handleSelectProject = async () => {
    if (!selectedProject) return;
    setErrorMsg(null);
    try {
      const res = await api.post<PostHogConnectionStatus>('/integrations/posthog/project', {
        project_id: selectedProject.project_id,
        project_name: selectedProject.name,
      });
      setStatus(res);
      setShowProjectModal(false);
      setSuccessMsg(`PostHog project "${selectedProject.name}" selected.`);
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to save PostHog project.');
    }
  };

  const handleSync = async () => {
    setSyncing(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      const res = await api.post<PostHogSyncResponse>('/integrations/posthog/sync', {
        days: 30,
        incremental: Boolean(status?.last_sync_at),
      });
      if (res.success) {
        setSuccessMsg(res.message);
      } else {
        setErrorMsg(res.error || res.message);
      }
      await fetchStatus();
    } catch (err: any) {
      setErrorMsg(err.message || 'PostHog synchronization failed.');
    } finally {
      setSyncing(false);
    }
  };

  const handleDisconnect = async () => {
    setDisconnecting(true);
    setErrorMsg(null);
    setSuccessMsg(null);
    try {
      await api.post('/integrations/posthog/disconnect');
      setStatus(null);
      setSuccessMsg('PostHog disconnected and credentials cleared.');
      await fetchStatus();
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to disconnect PostHog.');
    } finally {
      setDisconnecting(false);
    }
  };

  const isConnected = status?.is_connected ?? false;
  const hasProject = Boolean(status?.provider_property_id);

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
      {/* Header */}
      <div className="p-5 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-xl border border-indigo-200">
            <Activity className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-slate-900">PostHog Analytics</h2>
              {loadingStatus ? (
                <span className="text-[11px] text-slate-400">Checking…</span>
              ) : isConnected ? (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-100 text-emerald-700 border border-emerald-200">
                  <CheckCircle2 className="w-3 h-3" /> Connected
                </span>
              ) : (
                <span className="text-[10px] font-bold uppercase bg-slate-100 text-slate-500 px-2 py-0.5 rounded-full border border-slate-200">
                  Optional · Not Connected
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 mt-0.5">
              Connect PostHog Cloud or self-hosted via API Key for behavioral funnel events. Shopify remains authoritative for revenue.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {isConnected ? (
            <>
              {!hasProject && (
                <button
                  onClick={handleOpenProjectSelector}
                  className="inline-flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold px-3 py-2 rounded-lg shadow-sm transition"
                >
                  Select Project
                </button>
              )}
              {hasProject && (
                <>
                  <button
                    onClick={handleSync}
                    disabled={syncing}
                    className="inline-flex items-center gap-1.5 bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold px-3 py-2 rounded-lg shadow-sm transition disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin' : ''}`} />
                    {syncing ? 'Syncing…' : 'Sync Now'}
                  </button>
                  <button
                    onClick={handleOpenProjectSelector}
                    className="inline-flex items-center gap-1.5 border border-slate-200 text-slate-600 hover:bg-slate-50 text-xs font-semibold px-3 py-2 rounded-lg transition"
                  >
                    Change Project
                  </button>
                </>
              )}
              <button
                onClick={handleDisconnect}
                disabled={disconnecting}
                title="Disconnect PostHog"
                className="inline-flex items-center gap-1 border border-slate-200 text-slate-500 hover:bg-rose-50 hover:text-rose-600 text-xs font-semibold px-2.5 py-2 rounded-lg transition disabled:opacity-50"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            </>
          ) : (
            <button
              onClick={() => setShowConnectModal(true)}
              className="inline-flex items-center gap-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold px-3 py-2 rounded-lg shadow-sm transition"
            >
              <KeyRound className="w-3.5 h-3.5" />
              Connect PostHog API
            </button>
          )}
        </div>
      </div>

      {/* Inline Notifications */}
      {successMsg && (
        <div className="mx-5 mt-4 p-3 bg-emerald-50 border border-emerald-200 rounded-lg flex items-center gap-2 text-xs text-emerald-800 font-medium">
          <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          {successMsg}
        </div>
      )}
      {errorMsg && (
        <div className="mx-5 mt-4 p-3 bg-rose-50 border border-rose-200 rounded-lg flex items-center gap-2 text-xs text-rose-800 font-medium">
          <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
          {errorMsg}
        </div>
      )}

      {/* Connection Details */}
      {isConnected && (
        <div className="p-5 grid grid-cols-1 md:grid-cols-3 gap-4">
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
            <span className="text-[10px] uppercase font-bold text-slate-500 block">Active Project</span>
            <span className="text-xs font-bold text-slate-800 mt-0.5 block truncate">
              {status?.provider_property_name ?? 'Not selected yet'}
            </span>
            <span className="text-[10px] text-slate-400 font-mono block mt-0.5 truncate">
              {status?.provider_endpoint || 'https://us.posthog.com'}
              {status?.provider_property_id ? ` · #${status.provider_property_id}` : ''}
            </span>
          </div>

          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
            <span className="text-[10px] uppercase font-bold text-slate-500 block">Last Synced</span>
            <span className="text-xs font-bold text-slate-800 mt-0.5 block">
              {status?.last_sync_at
                ? new Date(status.last_sync_at).toLocaleString()
                : 'Never synced'}
            </span>
            {status?.last_sync_error && (
              <span className="text-[10px] text-rose-500 mt-0.5 block truncate">{status.last_sync_error}</span>
            )}
          </div>

          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg">
            <span className="text-[10px] uppercase font-bold text-slate-500 block">Credential Security</span>
            <span className="text-xs font-bold text-emerald-700 mt-0.5 flex items-center gap-1.5">
              <Shield className="w-3.5 h-3.5" /> Encrypted at Rest
            </span>
            <span className="text-[10px] text-slate-400 mt-0.5 block">
              Personal API Key · project:read &amp; query:read
            </span>
          </div>
        </div>
      )}

      {!isConnected && !loadingStatus && (
        <div className="p-6 text-center space-y-2">
          <Activity className="w-8 h-8 text-slate-300 mx-auto" />
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Already tracking storefront behavior with PostHog? Enter your Personal API Key to import product views,
            add-to-cart events, and sessions without duplicating Shopify order revenue.
          </p>
        </div>
      )}

      {/* Credential Connect Modal */}
      {showConnectModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden">
            <div className="p-6 border-b border-slate-100 flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className="p-2.5 bg-indigo-50 text-indigo-600 rounded-xl border border-indigo-100">
                  <KeyRound className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">Connect PostHog</h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Credentials are validated immediately and encrypted before storage.
                  </p>
                </div>
              </div>
              <button onClick={() => setShowConnectModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={handleConnect} className="p-6 space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">PostHog Instance</label>
                <select
                  value={endpointPreset}
                  onChange={(e) => setEndpointPreset(e.target.value)}
                  className="w-full text-xs p-2.5 border border-slate-300 rounded-lg bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500"
                >
                  {ENDPOINT_PRESETS.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>

              {endpointPreset === 'custom' && (
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    Self-Hosted Endpoint URL
                  </label>
                  <input
                    type="url"
                    value={customEndpoint}
                    onChange={(e) => setCustomEndpoint(e.target.value)}
                    placeholder="https://posthog.yourcompany.com"
                    required
                    className="w-full text-xs font-mono p-2.5 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
                  />
                </div>
              )}

              <div>
                <label htmlFor="posthog-api-key" className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Personal API Key (Read-Only Scopes)
                </label>
                <input
                  id="posthog-api-key"
                  type="password"
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder="phx_..."
                  required
                  minLength={8}
                  autoComplete="off"
                  className="w-full text-xs font-mono p-2.5 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
                <span className="text-[11px] text-slate-400 mt-1 block">
                  Requires <code>project:read</code> and <code>query:read</code> scopes. Do not use a public <code>phc_</code> ingestion token.
                </span>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowConnectModal(false)}
                  className="px-4 py-2 border border-slate-200 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={connecting || !apiKeyInput.trim()}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-semibold shadow-sm transition disabled:opacity-50 flex items-center gap-1.5"
                >
                  {connecting ? 'Validating…' : 'Validate & Connect'}
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Project Selector Modal */}
      {showProjectModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full shadow-2xl border border-slate-200 overflow-hidden">
            <div className="p-6 border-b border-slate-100 flex items-start justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900">Select PostHog Project</h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Choose which PostHog project to sync behavioral events from.
                </p>
              </div>
              <button onClick={() => setShowProjectModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-4 max-h-80 overflow-y-auto space-y-2">
              {projectsLoading ? (
                <div className="text-center py-8 text-xs text-slate-400">Discovering PostHog projects…</div>
              ) : projects.length === 0 ? (
                <div className="text-center py-8 text-xs text-slate-500">
                  No PostHog projects found for this credential.
                </div>
              ) : (
                projects.map((proj) => (
                  <button
                    key={proj.project_id}
                    onClick={() => setSelectedProject(proj)}
                    className={`w-full text-left px-4 py-3 rounded-xl border text-xs transition flex items-center justify-between ${
                      selectedProject?.project_id === proj.project_id
                        ? 'bg-indigo-50 border-indigo-300 font-semibold text-indigo-800'
                        : 'border-slate-200 hover:bg-slate-50 text-slate-700'
                    }`}
                  >
                    <div>
                      <span className="block">{proj.name}</span>
                      {proj.organization_name && (
                        <span className="text-[10px] text-slate-400">{proj.organization_name}</span>
                      )}
                    </div>
                    <span className="text-[10px] text-slate-400 font-mono">ID: {proj.project_id}</span>
                  </button>
                ))
              )}
            </div>

            <div className="p-4 border-t border-slate-100 flex items-center justify-end gap-2">
              <button
                onClick={() => setShowProjectModal(false)}
                className="px-4 py-2 border border-slate-200 rounded-lg text-xs font-semibold text-slate-600 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                disabled={!selectedProject}
                onClick={handleSelectProject}
                className="px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-semibold shadow-sm transition disabled:opacity-40 flex items-center gap-1.5"
              >
                Save Project
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
