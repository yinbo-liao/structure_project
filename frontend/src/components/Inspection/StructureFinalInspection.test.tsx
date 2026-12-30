import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { axe, toHaveNoViolations } from 'jest-axe';
import StructureFinalInspection from './StructureFinalInspection';
import ApiService from '../../services/api';

expect.extend(toHaveNoViolations);

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getStructureFinalInspections: jest.fn(),
    getStructureFinalInspectionsPage: jest.fn(),
    getStructureFinalFilters: jest.fn(),
    getStructureFitUpInspections: jest.fn(),
    getStructureFitUpPendingFinal: jest.fn(),
    getStructureMasterJointList: jest.fn(),
    getWPSRegister: jest.fn(),
    getWelderRegister: jest.fn(),
    createStructureFinalInspection: jest.fn(),
    updateStructureFinalInspection: jest.fn(),
    deleteFinalInspection: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const project = { id: 1, name: 'Test Project', code: 'TP', project_type: 'structure' };

const finalRecord = {
  id: 10,
  project_id: 1,
  block_no: 'B-1',
  draw_no: 'DWG-1',
  structure_category: 'type-I',
  page_no: '1',
  joint_no: 'J-1',
  weld_type: 'BW',
  wps_no: 'WPS-1',
  welder_no: 'W-1',
  ndt_type: 'RT',
  weld_length: 100,
  final_result: 'accepted',
  final_date: '2026-01-01T00:00:00',
  final_report_no: 'FI-1',
  remarks: '',
  created_at: '2026-01-01T00:00:00',
};

describe('Structure final inspection screen', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      user: { id: 1, role: 'admin' },
      canEdit: () => true,
      canDelete: () => true,
      isAdmin: () => true,
    });
    (ApiService.getStructureFinalInspections as jest.Mock).mockResolvedValue([finalRecord]);
    (ApiService.getStructureFinalInspectionsPage as jest.Mock).mockResolvedValue({
      data: [finalRecord],
      total: 1,
    });
    (ApiService.getStructureFinalFilters as jest.Mock).mockResolvedValue({});
    (ApiService.getStructureFitUpInspections as jest.Mock).mockResolvedValue([]);
    (ApiService.getWPSRegister as jest.Mock).mockResolvedValue([]);
    (ApiService.getWelderRegister as jest.Mock).mockResolvedValue([]);
  });

  test('renders the loaded final inspections', async () => {
    render(<StructureFinalInspection />);

    expect(await screen.findByText('J-1')).toBeInTheDocument();
    expect(screen.getByText('FI-1')).toBeInTheDocument();
  });

  test('surfaces a failed load with a retry action instead of an empty table', async () => {
    (ApiService.getStructureFinalInspectionsPage as jest.Mock).mockRejectedValueOnce(new Error('boom'));

    render(<StructureFinalInspection />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to fetch final inspection records');
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
  });

  test('has no accessibility violations once loaded', async () => {
    const { container } = render(<StructureFinalInspection />);

    await screen.findByText('J-1');
    await waitFor(() => expect(container.querySelector('table')).toBeTruthy());

    expect(await axe(container)).toHaveNoViolations();
  });
});
