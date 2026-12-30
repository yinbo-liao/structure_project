import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import MasterJointList from './masterjointlist';
import ApiService from '../../services/api';

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getStructureMasterJointList: jest.fn(),
    previewMasterJointListUpload: jest.fn(),
    uploadStructureMasterJointList: jest.fn(),
    createStructureMasterJointList: jest.fn(),
    updateStructureMasterJointList: jest.fn(),
    deleteStructureMasterJointList: jest.fn(),
    autoSyncNDTStatus: jest.fn(),
    bulkCreateOrUpdateStructureFitUpFromMasterJoints: jest.fn(),
  },
  getApiErrorMessage: (_error: unknown, fallback?: string) => fallback || 'Error',
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const project = { id: 1, name: 'Structure One', code: 'STR-1', project_type: 'structure' };
const joint = {
  id: 1,
  project_id: 1,
  draw_no: 'DWG-1',
  block_no: 'B1',
  structure_category: 'COL',
  page_no: '1',
  drawing_rev: 'A',
  joint_no: 'J-100',
  thickness: '10',
  weld_type: 'BW',
  weld_length: 10,
  part1_piece_mark_no: 'PM-1',
  part2_piece_mark_no: 'PM-2',
  fitup_status: 'pending',
  final_status: 'pending',
  inspection_category: 'type-I',
  created_at: '2026-01-01T00:00:00Z',
};

describe('MasterJointList screen', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      canEdit: () => true,
      canDelete: () => true,
      isAdmin: () => true,
    });
    (ApiService.getStructureMasterJointList as jest.Mock).mockResolvedValue([joint]);
  });

  test('renders master joints', async () => {
    render(<MasterJointList />);
    expect(await screen.findByText('J-100')).toBeInTheDocument();
    expect(screen.getByText('Structure Master Joint List')).toBeInTheDocument();
  });

  test('previews an upload, shows row errors, and commits the file', async () => {
    const file = new File(['draw_no,joint_no\nDWG-1,J-100\n'], 'joints.csv', { type: 'text/csv' });
    (ApiService.previewMasterJointListUpload as jest.Mock).mockResolvedValue({
      upload_type: 'master_joint_list',
      dry_run: true,
      filename: 'joints.csv',
      total_rows: 2,
      valid_rows: 1,
      invalid_rows: 1,
      summary: { create: 1, update: 0, invalid: 1 },
      rows_preview: [],
      errors: [{ row: 3, field: 'joint_no', message: 'Required field missing: joint_no' }],
      error_csv: 'row,field,message\r\n3,joint_no,Required field missing: joint_no\r\n',
      policy: 'Preview is read-only.',
    });
    (ApiService.uploadStructureMasterJointList as jest.Mock).mockResolvedValue({
      created_count: 1,
      errors: null,
    });

    render(<MasterJointList />);
    await screen.findByText('J-100');
    fireEvent.click(screen.getByRole('button', { name: /upload csv/i }));
    const input = await screen.findByLabelText('Upload master joint list CSV or Excel file');
    fireEvent.change(input, { target: { files: [file] } });
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText('Upload preview — joints.csv')).toBeInTheDocument();
    expect(screen.getByText('Required field missing: joint_no')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /commit 1 valid row/i }));
    await waitFor(() => expect(ApiService.uploadStructureMasterJointList).toHaveBeenCalledWith(1, file));
  });
});
