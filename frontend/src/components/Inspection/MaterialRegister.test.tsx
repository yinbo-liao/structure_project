import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import MaterialRegister from './MaterialRegister';
import ApiService from '../../services/api';

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getMaterialRegister: jest.fn(),
    createMaterialRegister: jest.fn(),
    updateMaterialRegister: jest.fn(),
    deleteMaterialRegister: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const project = { id: 1, name: 'Test Project', code: 'TP', project_type: 'structure' };

const material = (id: number, pieceMark: string) => ({
  id,
  project_id: 1,
  block_no: 'B-1',
  drawing_no: 'DWG-1',
  piece_mark_no: pieceMark,
  material_type: 'Plate',
  grade: 'A36',
  thickness: '10MM',
  structure_spec: 'ASTM A36',
  heat_no: 'HT-1',
  material_report_no: 'MR-1',
  structure_category: 'type-i',
  inspection_status: 'inspected',
  created_at: '2026-01-01T00:00:00',
});

describe('Material register download', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      canEdit: () => true,
      canDelete: () => true,
      isAdmin: () => true,
      user: { id: 1, role: 'admin' },
    });
    (ApiService.getMaterialRegister as jest.Mock).mockResolvedValue([
      material(1, 'PM-1'),
    ]);
    (window.URL.createObjectURL as any) = jest.fn(() => 'blob:mock');
    (window.URL.revokeObjectURL as any) = jest.fn();
    jest.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test('downloads every record, not just the table page or the template', async () => {
    const exported = [material(1, 'PM-1'), material(2, 'PM-2')];
    (ApiService.getMaterialRegister as jest.Mock).mockResolvedValue(exported);

    render(<MaterialRegister />);

    fireEvent.click(await screen.findByLabelText('Download all material records'));

    await waitFor(() => expect(window.URL.createObjectURL).toHaveBeenCalled());

    const blob = (window.URL.createObjectURL as jest.Mock).mock.calls[0][0] as Blob;
    const text = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = reject;
      reader.readAsText(blob);
    });
    const lines = text.replace(/^﻿/, '').split('\r\n');

    expect(lines[0]).toContain('"Piece Mark No"');
    expect(lines).toHaveLength(3);
    expect(text).toContain('"PM-1"');
    expect(text).toContain('"PM-2"');
    // Legacy 'inspected' status is displayed as Accepted, matching the table
    expect(text).toContain('"Accepted"');

    expect(ApiService.getMaterialRegister).toHaveBeenCalledWith(1, { skip: 0, limit: 1000 });
  });
});
