import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { api } from '../../api/client';
import { ForgotPassword } from '../ForgotPassword';
import { ResetPassword } from '../ResetPassword';
import { Settings } from '../Settings';
import { Login } from '../Login';

vi.mock('../../api/client', () => ({ api: { get: vi.fn(), post: vi.fn(), patch: vi.fn() } }));

const auth = {
  merchant: { id: '1', email: 'owner@shop.com', name: 'Glow', is_demo: false, email_verified_at: null, created_at: '' },
  isDemo: false,
  setMerchantProfile: vi.fn(),
  logout: vi.fn(),
  login: vi.fn(),
  loginDemo: vi.fn(),
  register: vi.fn(),
};
vi.mock('../../context/AuthContext', () => ({ useAuth: () => auth }));

const at = (path: string, element: React.ReactElement, route = '*') =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path={route} element={element} />
        <Route path="/" element={<p>home page</p>} />
        <Route path="/connect" element={<p>connect page</p>} />
      </Routes>
    </MemoryRouter>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  auth.merchant.is_demo = false;
  auth.isDemo = false;
  (api.get as any).mockResolvedValue({ demo_mode: true, email_enabled: true });
});

describe('forgot and reset password', () => {
  it('asks for an email and shows the same confirmation either way', async () => {
    (api.post as any).mockResolvedValue({ message: 'ok' });
    at('/forgot-password', <ForgotPassword />);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Send reset link' })).toBeEnabled());
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@b.co' } });
    fireEvent.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByText(/a reset link is on its way/i)).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith('/auth/forgot-password', { email: 'a@b.co' });
  });

  it('says so when this server cannot send email', async () => {
    (api.get as any).mockResolvedValue({ demo_mode: true, email_enabled: false });
    at('/forgot-password', <ForgotPassword />);
    expect(await screen.findByText(/not set up on this server/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Send reset link' })).toBeNull();
  });

  it('rejects mismatched passwords before calling the server, then saves with the link token', async () => {
    (api.post as any).mockResolvedValue({ message: 'ok' });
    at('/reset-password?token=abc123def456', <ResetPassword />);
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'brand-new-pass' } });
    fireEvent.change(screen.getByLabelText('Repeat new password'), { target: { value: 'different-pass' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update password' }));
    expect(await screen.findByText(/do not match/i)).toBeInTheDocument();
    expect(api.post).not.toHaveBeenCalled();

    fireEvent.change(screen.getByLabelText('Repeat new password'), { target: { value: 'brand-new-pass' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update password' }));
    expect(await screen.findByText(/Password updated/)).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith('/auth/reset-password', { token: 'abc123def456', password: 'brand-new-pass' });
  });

  it('offers a new link when the token is rejected or missing', async () => {
    (api.post as any).mockRejectedValue(new Error('This reset link is invalid or has expired.'));
    at('/reset-password?token=abc123def456', <ResetPassword />);
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'brand-new-pass' } });
    fireEvent.change(screen.getByLabelText('Repeat new password'), { target: { value: 'brand-new-pass' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update password' }));
    expect(await screen.findByRole('link', { name: 'Request a new link' })).toBeInTheDocument();
  });

  it('shows a clear message when the link has no token', () => {
    at('/reset-password', <ResetPassword />);
    expect(screen.getByRole('alert')).toHaveTextContent(/missing its token/);
  });
});

describe('sign in', () => {
  it('shows "Forgot your password?" only when the server can send email', async () => {
    at('/login', <Login />);
    expect(await screen.findByRole('link', { name: 'Forgot your password?' })).toHaveAttribute('href', '/forgot-password');
  });

  it('hides it when email is not set up', async () => {
    (api.get as any).mockResolvedValue({ demo_mode: true, email_enabled: false });
    at('/login', <Login />);
    await waitFor(() => expect(api.get).toHaveBeenCalled());
    expect(screen.queryByRole('link', { name: 'Forgot your password?' })).toBeNull();
  });

  it('returns to the page the merchant was heading to, but never to another site', async () => {
    auth.login.mockResolvedValue(undefined);
    const submit = () => {
      fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@b.co' } });
      fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret123' } });
      fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    };

    const first = at('/login?next=%2Fconnect%3Fshop%3Dglow.myshopify.com', <Login />, '/login');
    submit();
    expect(await screen.findByText('connect page')).toBeInTheDocument();
    first.unmount();

    at('/login?next=%2F%2Fevil.example.com', <Login />, '/login');
    submit();
    expect(await screen.findByText('home page')).toBeInTheDocument();
  });
});

describe('settings', () => {
  it('changes the password with the current one', async () => {
    (api.post as any).mockResolvedValue({ message: 'ok' });
    at('/settings', <Settings />);
    fireEvent.change(screen.getByLabelText('Current password'), { target: { value: 'secret123' } });
    fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'brand-new-pass' } });
    fireEvent.click(screen.getByRole('button', { name: 'Update password' }));
    expect(await screen.findByText('Password updated.')).toBeInTheDocument();
    expect(api.post).toHaveBeenCalledWith('/account/change-password', {
      current_password: 'secret123',
      new_password: 'brand-new-pass',
    });
  });

  it('only enables account deletion once the email is typed, then signs out', async () => {
    (api.post as any).mockResolvedValue({ message: 'gone' });
    const assign = vi.fn();
    Object.defineProperty(window, 'location', { value: { ...window.location, assign }, writable: true });
    at('/settings', <Settings />);

    const button = screen.getByRole('button', { name: 'Delete my account' });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Type your email/), { target: { value: 'OWNER@shop.com' } });
    fireEvent.change(screen.getByLabelText('Password', { selector: '#delete-password' }), { target: { value: 'secret123' } });
    expect(button).toBeEnabled();
    fireEvent.click(button);

    await waitFor(() => expect(auth.logout).toHaveBeenCalled());
    expect(api.post).toHaveBeenCalledWith('/account/delete', { password: 'secret123', confirm_email: 'OWNER@shop.com' });
    expect(assign).toHaveBeenCalledWith('/login');
  });

  it('is read-only in the shared demo', () => {
    auth.merchant.is_demo = true;
    auth.isDemo = true;
    at('/settings', <Settings />);
    expect(screen.getByText(/account settings are read-only/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save profile' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Update password' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Delete my account' })).toBeDisabled();
  });
});
