import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import WPSRegister from './WPSRegister';
import ApiService from '../../services/api';
import { useAuth } from '../../contexts/AuthContext';

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getWPSRegister: jest.fn(),
    uploadWPSRegister: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));


const project = { id: 1, name: 'Test Project', code: 'TP', project_type: 'structure' };

describe('WPS register upload', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      isAdmin: () => true,
    });
    (ApiService.getWPSRegister as jest.Mock).mockResolvedValue([]);
  });

  test('uploads a CSV and reports created rows', async () => {
    (ApiService.uploadWPSRegister as jest.Mock).mockResolvedValue({ created: 2, updated: 0, errors: null });
    render(<WPSRegister />);

    const input = screen.getByLabelText(/upload wps csv or excel/i) as HTMLInputElement;
    expect(input).not.toBeNull();
    const file = new File(['WPS No\n'], 'wps.csv', { type: 'text/csv' });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => expect(ApiService.uploadWPSRegister).toHaveBeenCalledWith(1, file));
    expect(await screen.findByText('Processed: created 2, updated 0')).toBeInTheDocument();
    expect(ApiService.getWPSRegister).toHaveBeenCalledTimes(2);
  });

  test('shows row errors from the upload response', async () => {
    (ApiService.uploadWPSRegister as jest.Mock).mockResolvedValue({
      created: 0,
      updated: 0,
      errors: ['Row 2: wps_no required'],
    });
    render(<WPSRegister />);

    const input = screen.getByLabelText(/upload wps csv or excel/i) as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File(['x'], 'wps.csv', { type: 'text/csv' })] },
    });

    expect(await screen.findByText(/errors 1/)).toBeInTheDocument();
    expect(screen.getByText(/wps_no required/)).toBeInTheDocument();
  });

  test('hides the upload control for non-admins', () => {
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      isAdmin: () => false,
    });
    render(<WPSRegister />);

    expect(screen.queryByLabelText(/upload wps csv or excel/i)).toBeNull();
    expect(screen.queryByLabelText(/upload wps csv or excel/i)).toBeNull();
  });
});
