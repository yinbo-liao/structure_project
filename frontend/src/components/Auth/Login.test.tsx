import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { axe, toHaveNoViolations } from 'jest-axe';
import Login from './Login';

expect.extend(toHaveNoViolations);

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

jest.mock('react-router-dom', () => ({
  useNavigate: () => jest.fn(),
}), { virtual: true });

import { useAuth } from '../../contexts/AuthContext';

describe('Login accessibility', () => {
  test('has no accessibility violations', async () => {
    (useAuth as jest.Mock).mockReturnValue({ login: jest.fn() });
    const { container } = render(<Login />);

    expect(await axe(container)).toHaveNoViolations();
  });
});

describe('Login lockout messages', () => {
  test('shows how many attempts are left after a wrong password', async () => {
    const login = jest.fn().mockRejectedValue(
      new Error('Incorrect email or password. 2 attempt(s) left before the account is suspended for 1 day.')
    );
    (useAuth as jest.Mock).mockReturnValue({ login });

    render(<Login />);

    fireEvent.change(screen.getByLabelText(/email/i), { target: { value: 'user@example.test' } });
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: 'wrong' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() =>
      expect(screen.getByText(/2 attempt\(s\) left before the account is suspended/)).toBeInTheDocument()
    );
  });

  test('maps a 422 field validation error inline and hides raw server details', async () => {
    const login = jest.fn().mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 422,
        data: {
          detail: [
            { loc: ['body', 'email'], msg: 'Enter a valid email address', type: 'value_error' },
          ],
        },
      },
    });
    (useAuth as jest.Mock).mockReturnValue({ login });
    render(<Login />);
    fireEvent.change(screen.getByLabelText(/email/i), { target: { value: 'user@example.test' } });
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: 'pw' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
    expect(screen.getByText('Please correct the highlighted fields.')).toBeInTheDocument();
    expect(screen.queryByText(/value_error/)).not.toBeInTheDocument();
  });

  test('shows the suspension message while the account is locked', async () => {
    const login = jest.fn().mockRejectedValue(
      new Error('Account suspended after 3 failed login attempts. Try again after 2026-10-25 08:25 UTC.')
    );
    (useAuth as jest.Mock).mockReturnValue({ login });

    render(<Login />);

    fireEvent.change(screen.getByLabelText(/email/i), { target: { value: 'user@example.test' } });
    fireEvent.change(screen.getByLabelText(/password/i), { target: { value: 'correct-password' } });
    fireEvent.click(screen.getByRole('button', { name: /sign in/i }));

    await waitFor(() =>
      expect(screen.getByText(/Account suspended after 3 failed login attempts/)).toBeInTheDocument()
    );
  });
});
