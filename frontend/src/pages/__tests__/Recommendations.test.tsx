import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { api } from '../../api/client';
import { Recommendations } from '../Recommendations';
import { Recommendation } from '../../types';

vi.mock('../../api/client', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    patch: vi.fn(),
  },
}));

const sampleRecommendation: Recommendation = {
  id: 'rec-1',
  store_id: 'store-1',
  leak_id: 'leak-1',
  title: 'Investigate the product page',
  target_stage: 'product_page',
  expected_direction: 'increase',
  detected_problem: 'Add-to-cart rate is below its recorded baseline.',
  supporting_evidence: {
    evidence_items: [
      {
        evidence_id: 'EV-LEAK-001',
        metric_name: 'add_to_cart_rate',
        observed_value: '2.5%',
        source_provider: 'funnel_leak_detector',
      },
    ],
  },
  suggested_action: 'Review the product page and measure one change.',
  business_reason: 'This investigates the observed metric without assuming an uplift.',
  implementation_effort: 'medium',
  confidence_level: 'medium',
  priority_score: 55,
  priority: 'medium',
  metric_to_monitor: 'add_to_cart_rate',
  status: 'new',
  created_at: '2026-01-01T00:00:00Z',
};

describe('Recommendations', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    let evaluationStatusCalls = 0;
    (api.get as ReturnType<typeof vi.fn>).mockImplementation((path: string) => {
      if (path === '/recommendations') return Promise.resolve([]);
      if (path === '/recommendations/evaluation-status') {
        evaluationStatusCalls += 1;
        return Promise.resolve({
          status: evaluationStatusCalls === 1 ? 'not_run' : 'insufficient_data',
        });
      }
      if (path === '/recommendations/consent') {
        return Promise.resolve({ ai_data_consent: false, gemini_enabled: false });
      }
      if (path === '/experiments') return Promise.resolve([]);
      if (path === '/products?days=30') return Promise.resolve([{ views: 10 }]);
      if (path === '/leaks') return Promise.resolve([]);
      return Promise.resolve([]);
    });
  });

  it('explains an unevaluated empty state and distinguishes insufficient traffic after evaluation', async () => {
    (api.post as ReturnType<typeof vi.fn>).mockResolvedValue([]);
    render(
      <MemoryRouter>
        <Recommendations />
      </MemoryRouter>,
    );

    expect(await screen.findByText('Store evaluation has not been run yet.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Evaluate store data and generate recommendations' }));

    await waitFor(() => {
      expect(api.post).toHaveBeenCalledWith('/recommendations/generate', {});
    });
    expect(await screen.findByText('There is not enough recent product traffic to evaluate leaks reliably.'))
      .toBeInTheDocument();
  });

  it('renders persisted recommendation evidence and lifecycle controls', async () => {
    (api.get as ReturnType<typeof vi.fn>).mockImplementation((path: string) => {
      if (path === '/recommendations') return Promise.resolve([sampleRecommendation]);
      if (path === '/recommendations/consent') {
        return Promise.resolve({ ai_data_consent: false, gemini_enabled: false });
      }
      if (path === '/experiments') return Promise.resolve([]);
      return Promise.resolve([]);
    });

    render(
      <MemoryRouter>
        <Recommendations />
      </MemoryRouter>,
    );

    expect(await screen.findByText('Investigate the product page')).toBeInTheDocument();
    expect(screen.getByText('medium confidence')).toBeInTheDocument();
    fireEvent.click(screen.getByTitle('Toggle details'));
    expect(await screen.findByText(/2.5%/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Accept/ })).toBeInTheDocument();
  });
});
