import { render, screen } from '@testing-library/react';
import { cleanup, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { apiService } from '../../services/api';
import { APPLICATION_ID, GENERATION_ID, GENERATE_RESPONSE, PROJECT_ID, SOURCE_PLAN_ID, TEMPLATE_ID, TECHNOLOGY_PROFILE_ID } from './fixtures';
import GenerateApplicationForm from '../GenerateApplicationForm';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function fillValidForm() {
  fireEvent.change(screen.getByLabelText(/Source Plan ID/i), {
    target: { value: `  ${SOURCE_PLAN_ID}  ` },
  });
  fireEvent.change(screen.getByLabelText(/Template ID/i), { target: { value: TEMPLATE_ID } });
  fireEvent.change(screen.getByLabelText(/Technology Profile ID/i), {
    target: { value: TECHNOLOGY_PROFILE_ID },
  });
  fireEvent.change(screen.getByLabelText(/What should the application do/i), {
    target: { value: 'Build a flood-risk alerting dashboard.' },
  });
}

describe('GenerateApplicationForm', () => {
  it('submits a trimmed, validated request through the existing apiService', async () => {
    const user = userEvent.setup();
    const generate = vi.spyOn(apiService, 'generateApplication').mockResolvedValue(GENERATE_RESPONSE);
    const onGenerated = vi.fn();

    render(<GenerateApplicationForm projectId={PROJECT_ID} onGenerated={onGenerated} />);

    fillValidForm();
    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    expect(generate).toHaveBeenCalledWith(PROJECT_ID, {
      source_plan_id: SOURCE_PLAN_ID,
      template_id: TEMPLATE_ID,
      technology_profile_id: TECHNOLOGY_PROFILE_ID,
      user_request: 'Build a flood-risk alerting dashboard.',
    });
    expect(await screen.findByText(/Generation submitted/i)).toBeInTheDocument();
    expect(onGenerated).toHaveBeenCalledWith(APPLICATION_ID, GENERATION_ID);
  });

  it('does not submit when a required field is missing', async () => {
    const user = userEvent.setup();
    const generate = vi.spyOn(apiService, 'generateApplication').mockResolvedValue(GENERATE_RESPONSE);

    render(<GenerateApplicationForm projectId={PROJECT_ID} onGenerated={vi.fn()} />);

    fireEvent.change(screen.getByLabelText(/Source Plan ID/i), { target: { value: SOURCE_PLAN_ID } });
    fireEvent.change(screen.getByLabelText(/Template ID/i), { target: { value: TEMPLATE_ID } });
    fireEvent.change(screen.getByLabelText(/What should the application do/i), {
      target: { value: 'Build a dashboard.' },
    });

    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    expect(generate).not.toHaveBeenCalled();
    expect(screen.getByTestId('generate-error')).toHaveTextContent('Technology Profile ID is required.');
  });

  it('rejects invalid UUIDs before hitting the network', async () => {
    const user = userEvent.setup();
    const generate = vi.spyOn(apiService, 'generateApplication').mockResolvedValue(GENERATE_RESPONSE);

    render(<GenerateApplicationForm projectId={PROJECT_ID} onGenerated={vi.fn()} />);

    fireEvent.change(screen.getByLabelText(/Source Plan ID/i), { target: { value: 'not-a-uuid' } });
    fireEvent.change(screen.getByLabelText(/Template ID/i), { target: { value: TEMPLATE_ID } });
    fireEvent.change(screen.getByLabelText(/Technology Profile ID/i), {
      target: { value: TECHNOLOGY_PROFILE_ID },
    });
    fireEvent.change(screen.getByLabelText(/What should the application do/i), {
      target: { value: 'Build a dashboard.' },
    });

    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    expect(generate).not.toHaveBeenCalled();
    expect(screen.getByTestId('generate-error')).toHaveTextContent('Source Plan ID must be a valid UUID.');
  });

  it('caps the user request at 2000 characters and updates the counter', () => {
    render(<GenerateApplicationForm projectId={PROJECT_ID} onGenerated={vi.fn()} />);

    const textarea = screen.getByLabelText(/What should the application do/i) as HTMLTextAreaElement;

    fireEvent.change(textarea, { target: { value: 'a'.repeat(1999) } });
    expect(textarea.value).toHaveLength(1999);
    expect(screen.getByTestId('user-request-remaining')).toHaveTextContent('1 chars left');

    fireEvent.change(textarea, { target: { value: 'a'.repeat(2005) } });
    expect(textarea.value.length).toBeLessThanOrEqual(2000);
  });

  it('rejects a request consisting only of whitespace', async () => {
    const user = userEvent.setup();
    const generate = vi.spyOn(apiService, 'generateApplication').mockResolvedValue(GENERATE_RESPONSE);

    render(<GenerateApplicationForm projectId={PROJECT_ID} onGenerated={vi.fn()} />);

    fireEvent.change(screen.getByLabelText(/Source Plan ID/i), { target: { value: SOURCE_PLAN_ID } });
    fireEvent.change(screen.getByLabelText(/Template ID/i), { target: { value: TEMPLATE_ID } });
    fireEvent.change(screen.getByLabelText(/Technology Profile ID/i), {
      target: { value: TECHNOLOGY_PROFILE_ID },
    });
    fireEvent.change(screen.getByLabelText(/What should the application do/i), {
      target: { value: '     ' },
    });

    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    expect(generate).not.toHaveBeenCalled();
    expect(screen.getByTestId('generate-error')).toHaveTextContent(/Please describe what you want/i);
  });

  it('disables the submit button while the request is in flight', async () => {
    const user = userEvent.setup();
    let resolvePromise!: (value: typeof GENERATE_RESPONSE) => void;
    vi.spyOn(apiService, 'generateApplication').mockReturnValue(
      new Promise((resolve) => {
        resolvePromise = resolve;
      }),
    );

    render(<GenerateApplicationForm projectId={PROJECT_ID} onGenerated={vi.fn()} />);

    fillValidForm();
    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    expect(screen.getByRole('button', { name: /Generating.../i })).toBeDisabled();
    resolvePromise(GENERATE_RESPONSE);
    expect(await screen.findByText(/Generation submitted/i)).toBeInTheDocument();
  });

  it('maps a 502 response to a user-safe message', async () => {
    const user = userEvent.setup();
    vi.spyOn(apiService, 'generateApplication').mockRejectedValue({
      status: 502,
      detail: 'upstream secret detail',
    });

    render(<GenerateApplicationForm projectId={PROJECT_ID} onGenerated={vi.fn()} />);

    fillValidForm();
    await user.click(screen.getByRole('button', { name: /Generate Application/i }));

    expect(await screen.findByTestId('generate-error')).toHaveTextContent(
      'The generation service is temporarily unavailable.',
    );
  });
});