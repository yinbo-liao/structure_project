import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import WelderRegister from './WelderRegister';
import ApiService from '../../services/api';

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getWelderRegister: jest.fn(),
    uploadWelderRegister: jest.fn(),
    createWelderRegister: jest.fn(),
    updateWelderRegister: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const project = { id: 1, name: 'Test Project', code: 'TP', project_type: 'structure' };

describe('Welder register upload', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      isAdmin: () => true,
    });
    (ApiService.getWelderRegister as jest.Mock).mockResolvedValue([]);
  });

  test('uploads a CSV and reports created rows', async () => {
    (ApiService.uploadWelderRegister as jest.Mock).mockResolvedValue({ created: 3, updated: 0, errors: null });
    const { container } = render(<WelderRegister />);

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input).not.toBeNull();
    const file = new File(['Welder No\n'], 'welders.csv', { type: 'text/csv' });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => expect(ApiService.uploadWelderRegister).toHaveBeenCalledWith(1, file));
    expect(await screen.findByText('Processed: created 3, updated 0')).toBeInTheDocument();
    expect(ApiService.getWelderRegister).toHaveBeenCalledTimes(2);
  });

  test('shows row errors from the upload response', async () => {
    (ApiService.uploadWelderRegister as jest.Mock).mockResolvedValue({
      created: 0,
      updated: 0,
      errors: ['Row 2: welder_no required'],
    });
    const { container } = render(<WelderRegister />);

    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File(['x'], 'welders.csv', { type: 'text/csv' })] },
    });

    expect(await screen.findByText(/errors 1/)).toBeInTheDocument();
    expect(screen.getByText(/welder_no required/)).toBeInTheDocument();
  });

  test('flags a duplicate welder no + process + position and blocks submit', async () => {
    (ApiService.getWelderRegister as jest.Mock).mockResolvedValue([
      {
        id: 9,
        welder_no: 'W-001',
        welder_name: 'Existing Welder',
        qualification: 'Structure',
        weld_process: '',
        qualified_position: '',
        validity: '',
        status: 'active',
      },
    ]);
    render(<WelderRegister />);

    await waitFor(() => expect(ApiService.getWelderRegister).toHaveBeenCalled());
    fireEvent.change(screen.getByLabelText('Welder Number'), { target: { value: 'w-001' } });
    fireEvent.change(screen.getByLabelText('Welder Name'), { target: { value: 'New Welder' } });

    expect(await screen.findByLabelText('Duplicate welder record')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /register welder/i })).toBeDisabled();
    expect(ApiService.createWelderRegister).not.toHaveBeenCalled();
  });

  test('hides the upload control for non-admins', () => {
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      isAdmin: () => false,
    });
    const { container } = render(<WelderRegister />);

    expect(container.querySelector('input[type="file"]')).toBeNull();
    expect(screen.queryByLabelText(/upload welder csv or excel/i)).toBeNull();
  });
});
