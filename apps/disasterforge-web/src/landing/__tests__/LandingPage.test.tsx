import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import LandingPage from '../LandingPage';
import App from '../../App';
import { apiService, shouldRedirectToLogin } from '../../services/api';

const AUTH_USER = {
  id: '11111111-1111-1111-1111-111111111111',
  name: 'Test Engineer',
  email: 'engineer@example.gov',
  is_active: true,
  created_at: '2026-01-01T00:00:00.000Z',
  updated_at: '2026-01-01T00:00:00.000Z',
};

function renderLanding(isAuthenticated = false) {
  return render(
    <MemoryRouter>
      <LandingPage isAuthenticated={isAuthenticated} />
    </MemoryRouter>,
  );
}

function renderAppAt(path: string) {
  window.history.pushState({}, '', path);
  return render(<App />);
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  window.history.pushState({}, '', '/');
});

describe('LandingPage', () => {
  it('renders with the product identity and primary headline', () => {
    renderLanding();

    expect(
      screen.getByRole('heading', {
        level: 1,
        name: /from complex requirements to structured software solutions/i,
      }),
    ).toBeInTheDocument();
    expect(screen.getAllByText('DisasterForge').length).toBeGreaterThan(0);
    expect(
      screen.getAllByText(/AI-Assisted Software Engineering Platform for Rapid Disaster-Response/i)
        .length,
    ).toBeGreaterThan(0);
  });

  it('renders the four engineering workflow stages', () => {
    renderLanding();

    for (const stage of [
      'Requirements Engineering',
      'Architecture Design',
      'Project Planning',
      'Application Generation',
    ]) {
      expect(screen.getByRole('heading', { name: stage })).toBeInTheDocument();
    }
  });

  it('links visitors to the registration and login routes', () => {
    renderLanding(false);

    const getStartedLinks = screen.getAllByRole('link', { name: 'Get started' });
    expect(getStartedLinks.length).toBeGreaterThan(0);
    for (const link of getStartedLinks) {
      expect(link).toHaveAttribute('href', '/register');
    }

    const signInLinks = screen.getAllByRole('link', { name: 'Sign in' });
    expect(signInLinks.length).toBeGreaterThan(0);
    for (const link of signInLinks) {
      expect(link).toHaveAttribute('href', '/login');
    }
  });

  it('offers a Go to Dashboard CTA to authenticated visitors without redirecting', () => {
    renderLanding(true);

    const dashboardLinks = screen.getAllByRole('link', { name: 'Go to Dashboard' });
    expect(dashboardLinks.length).toBeGreaterThan(0);
    for (const link of dashboardLinks) {
      expect(link).toHaveAttribute('href', '/dashboard');
    }

    expect(screen.queryByRole('link', { name: 'Get started' })).not.toBeInTheDocument();
  });
});

describe('public routing and authentication compatibility', () => {
  it('serves the landing page publicly at /', async () => {
    renderAppAt('/');

    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: /from complex requirements to structured software solutions/i,
      }),
    ).toBeInTheDocument();
  });

  it('serves the landing page at / for authenticated visitors with a dashboard CTA', async () => {
    localStorage.setItem('token', 'valid-token');
    vi.spyOn(apiService, 'getMe').mockResolvedValue(AUTH_USER);

    renderAppAt('/');

    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: /from complex requirements to structured software solutions/i,
      }),
    ).toBeInTheDocument();

    const dashboardLinks = await screen.findAllByRole('link', { name: 'Go to Dashboard' });
    expect(dashboardLinks.length).toBeGreaterThan(0);
    expect(dashboardLinks[0]).toHaveAttribute('href', '/dashboard');
  });

  it('keeps the existing login and registration routes accessible', async () => {
    const { unmount } = renderAppAt('/login');
    expect(
      await screen.findByRole('heading', { name: /welcome to disasterforge/i }),
    ).toBeInTheDocument();
    unmount();

    renderAppAt('/register');
    expect(await screen.findByRole('heading', { name: /create account/i })).toBeInTheDocument();
  });

  it('preserves protected-route redirection to login for unauthenticated visitors', async () => {
    renderAppAt('/dashboard');

    expect(
      await screen.findByRole('heading', { name: /welcome to disasterforge/i }),
    ).toBeInTheDocument();
  });

  it('keeps the authenticated dashboard functional at /dashboard', async () => {
    localStorage.setItem('token', 'valid-token');
    vi.spyOn(apiService, 'getMe').mockResolvedValue(AUTH_USER);
    vi.spyOn(apiService, 'getHealth').mockResolvedValue({
      status: 'ok',
      service: 'disasterforge-api',
      version: '0.1.0',
    });
    vi.spyOn(apiService, 'getReady').mockResolvedValue({
      status: 'ready',
      database: 'connected',
      service: 'disasterforge-api',
      version: '0.1.0',
    });
    vi.spyOn(apiService, 'listOrganizations').mockResolvedValue([]);

    renderAppAt('/dashboard');

    expect(
      await screen.findByRole('heading', { name: /disasterforge workspace/i }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/you are not a member of any organization/i),
    ).toBeInTheDocument();
  });

  it('only redirects to login from protected paths after a 401', () => {
    expect(shouldRedirectToLogin('/')).toBe(false);
    expect(shouldRedirectToLogin('/login')).toBe(false);
    expect(shouldRedirectToLogin('/register')).toBe(false);
    expect(shouldRedirectToLogin('/dashboard')).toBe(true);
    expect(shouldRedirectToLogin('/organizations/example')).toBe(true);
  });
});

describe('logout and session navigation', () => {
  function mockAuthenticatedSession() {
    vi.spyOn(apiService, 'getMe').mockResolvedValue(AUTH_USER);
    vi.spyOn(apiService, 'getHealth').mockResolvedValue({
      status: 'ok',
      service: 'disasterforge-api',
      version: '0.1.0',
    });
    vi.spyOn(apiService, 'getReady').mockResolvedValue({
      status: 'ready',
      database: 'connected',
      service: 'disasterforge-api',
      version: '0.1.0',
    });
    vi.spyOn(apiService, 'listOrganizations').mockResolvedValue([]);
  }

  it('clears the session and returns the user to the public landing page', async () => {
    const user = userEvent.setup();
    localStorage.setItem('token', 'valid-token');
    mockAuthenticatedSession();

    renderAppAt('/dashboard');
    await screen.findByRole('heading', { name: /disasterforge workspace/i });
    expect(localStorage.getItem('token')).toBe('valid-token');

    await user.click(screen.getByTitle('Log Out'));

    expect(localStorage.getItem('token')).toBeNull();
    expect(
      await screen.findByRole('heading', {
        level: 1,
        name: /from complex requirements to structured software solutions/i,
      }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe('/');
    expect(screen.getAllByRole('link', { name: 'Sign in' }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('link', { name: 'Get started' }).length).toBeGreaterThan(0);
    expect(screen.queryByText(/disasterforge workspace/i)).not.toBeInTheDocument();
  });

  it('redirects to the dashboard after a successful login', async () => {
    const user = userEvent.setup();
    mockAuthenticatedSession();
    vi.spyOn(apiService, 'login').mockResolvedValue({
      access_token: 'valid-token',
      token_type: 'bearer',
    });

    const { container } = renderAppAt('/login');
    await screen.findByRole('heading', { name: /welcome to disasterforge/i });

    const emailInput = container.querySelector('input[type="email"]') as HTMLInputElement;
    const passwordInput = container.querySelector('input[type="password"]') as HTMLInputElement;

    await user.type(emailInput, AUTH_USER.email);
    await user.type(passwordInput, 'secret-password');
    await user.click(screen.getByRole('button', { name: /log in/i }));

    expect(
      await screen.findByRole('heading', { name: /disasterforge workspace/i }),
    ).toBeInTheDocument();
  });
});
