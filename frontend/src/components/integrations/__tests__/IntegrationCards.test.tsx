import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { api } from '../../../api/client';
import { AdsIntegrationCard } from '../AdsIntegrationCard';
import { PostHogIntegrationCard } from '../PostHogIntegrationCard';
import { MixpanelIntegrationCard } from '../MixpanelIntegrationCard';
import { GA4IntegrationCard } from '../../../pages/Integrations';

vi.mock('../../../api/client', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

const connectedGa4 = {
  is_connected: true,
  connection_status: 'connected',
  provider_property_id: '123456',
  provider_property_name: 'Store property',
  last_sync_at: null,
  last_sync_error: null,
  token_expired: false,
};

const connectedAds = {
  is_connected: true,
  connection_status: 'connected',
  provider_property_id: '123456',
  provider_property_name: 'Store account',
  currency_code: 'USD',
  time_zone: 'UTC',
  last_sync_at: null,
  last_sync_error: null,
  token_expired: false,
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe('integration cards', () => {
  it('shows GA4 sync errors instead of claiming a failed response succeeded', async () => {
    vi.mocked(api.get).mockResolvedValue(connectedGa4);
    vi.mocked(api.post).mockResolvedValue({
      success: false,
      records_synced: 0,
      message: 'GA4 sync failed.',
      error: 'The selected property is unavailable.',
    });

    render(<GA4IntegrationCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sync Now' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The selected property is unavailable.'
    );
    expect(screen.queryByText(/Synced .* successfully/)).not.toBeInTheDocument();
  });

  it('renders provider-reported advertising sync failures', async () => {
    vi.mocked(api.get).mockResolvedValue(connectedAds);
    vi.mocked(api.post).mockResolvedValue({
      success: false,
      message: 'Google Ads sync failed.',
      error: 'The selected customer is no longer accessible.',
    });

    render(
      <AdsIntegrationCard
        provider="google_ads"
        title="Google Ads"
        description="Read-only campaign metrics."
      />
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Sync Now' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The selected customer is no longer accessible.'
    );
  });

  it('surfaces partial Google Ads account-discovery errors alongside accounts', async () => {
    vi.mocked(api.get)
      .mockResolvedValueOnce({
        ...connectedAds,
        provider_property_id: null,
        provider_property_name: null,
      })
      .mockResolvedValueOnce({
        accounts: [
          {
            customer_id: '1234567890',
            descriptive_name: 'Available account',
            currency_code: 'USD',
          },
        ],
        warnings: [
          'Could not discover Google Ads customer accounts for another account: DEVELOPER_TOKEN_NOT_APPROVED',
        ],
      });

    render(
      <AdsIntegrationCard
        provider="google_ads"
        title="Google Ads"
        description="Read-only campaign metrics."
      />
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Select account' }));

    expect(await screen.findByRole('status')).toHaveTextContent(
      'DEVELOPER_TOKEN_NOT_APPROVED'
    );
    expect(screen.getByRole('option', { name: /Available account/ })).toBeInTheDocument();
  });

  it('retains the PostHog merchant API-key connection workflow', async () => {
    vi.mocked(api.get).mockResolvedValue({
      is_connected: false,
      connection_status: 'disconnected',
    });
    vi.mocked(api.post).mockResolvedValue({
      is_connected: true,
      connection_status: 'connected',
      provider_property_id: null,
    });

    render(<PostHogIntegrationCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect PostHog API' }));
    fireEvent.change(screen.getByLabelText(/Personal API Key/), {
      target: { value: 'phx_personal_key' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Validate & Connect/ }));

    expect(
      await screen.findByText(/Credentials validated and encrypted/i)
    ).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith(
      '/integrations/posthog/connect',
      expect.objectContaining({ api_key: 'phx_personal_key' })
    );
  });

  it('connects Mixpanel with a service account and shows what it tracks after sync', async () => {
    vi.mocked(api.get).mockResolvedValue({ is_connected: false, connection_status: 'disconnected' });
    vi.mocked(api.post).mockResolvedValue({
      is_connected: true,
      connection_status: 'connected',
      provider_property_id: '3456789',
      provider_property_name: 'Mixpanel project 3456789',
      region: 'eu',
      service_account_username: 'svc.user',
      tracked_stages: ['product_views', 'add_to_carts'],
    });

    render(<MixpanelIntegrationCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect Mixpanel' }));
    fireEvent.change(screen.getByLabelText('Service Account Username'), { target: { value: 'svc.user' } });
    fireEvent.change(screen.getByLabelText('Service Account Secret'), { target: { value: 'secret-value-1' } });
    fireEvent.change(screen.getByLabelText('Project ID'), { target: { value: '3456789' } });
    fireEvent.change(screen.getByLabelText('Data region'), { target: { value: 'eu' } });
    fireEvent.click(screen.getByRole('button', { name: /Validate & Connect/ }));

    expect(await screen.findByText(/Mixpanel credentials validated and encrypted/i)).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith(
      '/integrations/mixpanel/connect',
      expect.objectContaining({
        service_account_username: 'svc.user',
        service_account_secret: 'secret-value-1',
        project_id: '3456789',
        region: 'eu',
      })
    );
    expect(screen.getByRole('button', { name: /Sync Now/ })).toBeInTheDocument();
  });

  it('shows the Mixpanel error when credentials are rejected', async () => {
    vi.mocked(api.get).mockResolvedValue({ is_connected: false, connection_status: 'disconnected' });
    vi.mocked(api.post).mockRejectedValue(new Error('Invalid Mixpanel Service Account username or secret.'));

    render(<MixpanelIntegrationCard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect Mixpanel' }));
    fireEvent.change(screen.getByLabelText('Service Account Username'), { target: { value: 'svc.user' } });
    fireEvent.change(screen.getByLabelText('Service Account Secret'), { target: { value: 'wrong-secret-1' } });
    fireEvent.change(screen.getByLabelText('Project ID'), { target: { value: '1' } });
    fireEvent.click(screen.getByRole('button', { name: /Validate & Connect/ }));

    expect(await screen.findByText(/Invalid Mixpanel Service Account/)).toBeInTheDocument();
  });
});
