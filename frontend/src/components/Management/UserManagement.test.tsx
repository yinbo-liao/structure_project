import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import UserManagement from './UserManagement';
import ApiService from '../../services/api';
import { useAuth } from '../../contexts/AuthContext';

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getUsers: jest.fn(),
    getProjects: jest.fn(),
    unlockUser: jest.fn(),
    createUser: jest.fn(),
    assignProjectsToUser: jest.fn(),
    resetPassword: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));


const lockedUser = {
  id: 2,
  email: 'locked@example.test',
  full_name: 'Locked User',
  role: 'inspector',
  is_active: true,
  is_locked: true,
  locked_until: '2026-10-25T08:00:00Z',
  created_at: '2026-01-01T00:00:00Z',
  assigned_projects: [],
};

const normalUser = {
  ...lockedUser,
  id: 3,
  email: 'ok@example.test',
  is_locked: false,
  locked_until: null,
};

describe('User management unlock', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      user: { id: 1, email: 'admin@mpdms.com', role: 'admin' },
    });
    (ApiService.getUsers as jest.Mock).mockResolvedValue([lockedUser, normalUser]);
    (ApiService.getProjects as jest.Mock).mockResolvedValue([]);
    (ApiService.unlockUser as jest.Mock).mockResolvedValue(undefined);
  });

  test('shows Unlock only for suspended users and clears the lock', async () => {
    render(<UserManagement />);

    expect(await screen.findByText('Suspended')).toBeInTheDocument();
    expect(screen.getByLabelText('Unlock locked@example.test')).toBeInTheDocument();
    expect(screen.queryByLabelText('Unlock ok@example.test')).toBeNull();

    fireEvent.click(screen.getByLabelText('Unlock locked@example.test'));

    await waitFor(() => expect(ApiService.unlockUser).toHaveBeenCalledWith(2));
    expect(
      await screen.findByText(/locked@example.test unlocked/)
    ).toBeInTheDocument();
    // The list is reloaded so the Suspended chip disappears.
    await waitFor(() => expect(ApiService.getUsers).toHaveBeenCalledTimes(2));
  });

  test('surfaces an unlock error', async () => {
    (ApiService.unlockUser as jest.Mock).mockRejectedValue({
      response: { data: { detail: 'User not found' } },
    });

    render(<UserManagement />);

    fireEvent.click(await screen.findByLabelText('Unlock locked@example.test'));

    expect(await screen.findByText('User not found')).toBeInTheDocument();
  });
});
