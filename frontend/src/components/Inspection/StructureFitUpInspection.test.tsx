import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { axe, toHaveNoViolations } from 'jest-axe';
import StructureFitUpInspection from './StructureFitUpInspection';
import ApiService from '../../services/api';

expect.extend(toHaveNoViolations);

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getStructureFitUpInspections: jest.fn(),
    getStructureFitUpInspectionsPage: jest.fn(),
    getStructureFinalInspections: jest.fn(),
    getStructureFitUpFilters: jest.fn(),
    getMaterialRegister: jest.fn(),
    getStructureMasterJointList: jest.fn(),
    getMasterJointList: jest.fn(),
    createStructureFitUpInspection: jest.fn(),
    updateStructureFitUpInspection: jest.fn(),
    deleteFitUpInspection: jest.fn(),
    syncStructureFitUpMaterials: jest.fn(),
    bulkCreateStructureFinalInspectionsFromFitup: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const project = { id: 1, name: 'Test Project', code: 'TP', project_type: 'structure' };

const fitup = (id: number, jointNo: string) => ({
  id,
  project_id: 1,
  block_no: 'B-1',
  draw_no: 'DWG-1',
  structure_category: 'type-I',
  page_no: '1',
  drawing_rev: 'A',
  joint_no: jointNo,
  weld_type: 'BW',
  part1_piece_mark_no: 'P-1',
  part2_piece_mark_no: 'P-2',
  weld_site: 'shop',
  weld_length: 100,
  fit_up_date: '2026-01-01T00:00:00',
  fit_up_report_no: `FU-${id}`,
  fit_up_result: 'accepted',
  inspection_category: 'type-I',
  created_at: '2026-01-01T00:00:00',
});

describe('Structure fit-up final inspection highlight', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      user: { id: 1, role: 'admin' },
      canEdit: () => true,
      canDelete: () => true,
      isAdmin: () => true,
    });
    (ApiService.getStructureFitUpInspections as jest.Mock).mockResolvedValue([
      fitup(1, 'J-1'),
      fitup(2, 'J-2'),
    ]);
    (ApiService.getStructureFitUpInspectionsPage as jest.Mock).mockResolvedValue({
      data: [fitup(1, 'J-1'), fitup(2, 'J-2')],
      total: 2,
    });
    (ApiService.getStructureFitUpFilters as jest.Mock).mockResolvedValue({ fit_up_result: ['accepted'] });
    (ApiService.getMaterialRegister as jest.Mock).mockResolvedValue([]);
    (ApiService.getStructureMasterJointList as jest.Mock).mockResolvedValue([]);
  });

  test('highlights only the joints that already have a final inspection', async () => {
    (ApiService.getStructureFinalInspections as jest.Mock).mockResolvedValue([
      { id: 10, fitup_id: 1, project_id: 1, joint_no: 'J-1' },
    ]);

    const { container } = render(<StructureFitUpInspection />);

    expect(await screen.findByText('Final inspection completed')).toBeInTheDocument();
    await waitFor(() => expect(
      container.querySelectorAll('[data-has-final-inspection="true"]').length
    ).toBe(1));

    const highlighted = container.querySelector('[data-has-final-inspection="true"]');
    expect(highlighted).toHaveTextContent('J-1');
    expect(container.querySelectorAll('tbody tr').length).toBe(2);
  });

  test('has no accessibility violations once loaded', async () => {
    (ApiService.getStructureFinalInspections as jest.Mock).mockResolvedValue([]);

    const { container } = render(<StructureFitUpInspection />);

    await screen.findByText('J-1');

    expect(await axe(container)).toHaveNoViolations();
  });
});
