import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { axe, toHaveNoViolations } from 'jest-axe';
import NDTRequests from './NDTRequests';
import ApiService from '../../services/api';

expect.extend(toHaveNoViolations);

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getStructureNDTRequests: jest.fn(),
    getFinalInspections: jest.fn(),
    getNDTRequirements: jest.fn(),
    createStructureNDTRequest: jest.fn(),
    updateStructureNDTRequest: jest.fn(),
    deleteStructureNDTRequest: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const project = { id: 1, name: 'Test Project', code: 'TP', project_type: 'structure' };

const ndtRequest = {
  id: 3,
  project_id: 1,
  final_id: 10,
  joint_no: 'J-1',
  system_no: 'DWG-1',
  line_no: 'type-I',
  spool_no: '1',
  ndt_type: 'RT',
  contractor: 'GW',
  department: 'structure',
  requirement: 'full joint',
  weld_process: 'GTAW',
  status: 'pending',
};

describe('NDT requests loading states', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      canEdit: () => true,
      canDelete: () => true,
      isAdmin: () => true,
      user: { id: 1, role: 'admin' },
    });
    (ApiService.getStructureNDTRequests as jest.Mock).mockResolvedValue([ndtRequest]);
    (ApiService.getFinalInspections as jest.Mock).mockResolvedValue([]);
    (ApiService.getNDTRequirements as jest.Mock).mockResolvedValue([]);
  });

  test('surfaces a failed request-list load instead of showing an empty table', async () => {
    (ApiService.getStructureNDTRequests as jest.Mock).mockRejectedValue({
      response: { data: { detail: 'Project data unavailable' } },
    });

    render(<NDTRequests />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Project data unavailable');
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  test('retry reloads the list and clears the error', async () => {
    (ApiService.getStructureNDTRequests as jest.Mock).mockRejectedValueOnce(new Error('Network error'));

    render(<NDTRequests />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Network error');

    fireEvent.click(screen.getByRole('button', { name: /retry/i }));

    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
    expect(ApiService.getStructureNDTRequests).toHaveBeenCalledTimes(2);
  });

  test('renders a required method that still needs an NDT request', async () => {
    (ApiService.getStructureNDTRequests as jest.Mock).mockResolvedValue([]);
    (ApiService.getFinalInspections as jest.Mock).mockResolvedValue([
      {
        id: 10,
        project_id: 1,
        final_result: 'accepted',
        joint_no: 'J-1',
        system_no: 'DWG-1',
        line_no: 'type-I',
        spool_no: '1',
        ndt_type: 'RT',
        weld_type: 'BW',
        inspection_category: 'type-I',
      },
    ]);

    render(<NDTRequests />);

    expect(await screen.findByText('J-1')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  test('has no accessibility violations once loaded', async () => {
    const { container } = render(<NDTRequests />);

    await screen.findByText(/NDT Method Filter/i);

    expect(await axe(container)).toHaveNoViolations();
  });

  test('asks for a project when none is selected and does not call the API', () => {
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: null,
      canEdit: () => false,
      canDelete: () => false,
      isAdmin: () => false,
      user: null,
    });

    render(<NDTRequests />);

    expect(screen.getByText(/please select a project first/i)).toBeInTheDocument();
    expect(ApiService.getStructureNDTRequests).not.toHaveBeenCalled();
  });
});
