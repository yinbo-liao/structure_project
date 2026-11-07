import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { axe, toHaveNoViolations } from 'jest-axe';
import NDTStatus from './NDTStatus';
import ApiService from '../../services/api';

expect.extend(toHaveNoViolations);

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getNDTStatus: jest.fn(),
    getNDTStatusRecords: jest.fn(),
    getNDTRequests: jest.fn(),
    getNDTTests: jest.fn(),
    getFinalInspections: jest.fn(),
    updateNDTStatusRecord: jest.fn(),
    ensureNDTStatusRecord: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const project = { id: 1, name: 'Test Project', code: 'TP', project_type: 'structure' };

const statusRow = {
  id: 5,
  project_id: 1,
  final_id: 10,
  joint_no: 'J-1',
  weld_type: 'BW',
  welder_no: 'W-1',
  weld_size: 100,
  weld_site: 'shop weld',
  ndt_type: 'RT',
  ndt_report_no: 'RT-1',
  ndt_result: 'accepted',
  rejected_length: 0,
  system_no: 'DWG-1',
  line_no: 'type-I',
  spool_no: '1',
  created_at: '2026-01-01T00:00:00',
};

const request = {
  id: 3,
  project_id: 1,
  final_id: 10,
  ndt_type: 'RT',
  joint_no: 'J-1',
  system_no: 'DWG-1',
  line_no: 'type-I',
  spool_no: '1',
  weld_type: 'BW',
};

const testRecord = {
  id: 7,
  project_id: 1,
  final_id: 10,
  method: 'RT',
  result: 'accepted',
  report_no: 'RT-1',
  test_length: 100,
};

const finalRecord = {
  id: 10,
  project_id: 1,
  joint_no: 'J-1',
  weld_length: 100,
  weld_site: 'shop weld',
  draw_no: 'DWG-1',
  structure_category: 'type-I',
  page_no: '1',
};

describe('NDT status inline editing', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      selectedProject: project,
      canEdit: () => true,
      canDelete: () => true,
      isAdmin: () => true,
      user: { id: 1, role: 'admin' },
    });
    (ApiService.getNDTStatus as jest.Mock).mockResolvedValue([statusRow]);
    (ApiService.getNDTRequests as jest.Mock).mockResolvedValue([request]);
    (ApiService.getNDTTests as jest.Mock).mockResolvedValue([testRecord]);
    (ApiService.getFinalInspections as jest.Mock).mockResolvedValue([finalRecord]);
    (ApiService.updateNDTStatusRecord as jest.Mock).mockResolvedValue(statusRow);
  });

  test('reject rate uses the recorded rejected length, not the whole tested length', async () => {
    (ApiService.getNDTStatus as jest.Mock).mockResolvedValue([
      { ...statusRow, id: 5, final_id: 10, ndt_result: 'accepted', rejected_length: 0 },
      { ...statusRow, id: 6, final_id: 11, joint_no: 'J-2', ndt_result: 'rejected', rejected_length: 200 },
    ]);
    (ApiService.getNDTTests as jest.Mock).mockResolvedValue([
      { ...testRecord, id: 7, final_id: 10, method: 'RT', result: 'accepted', test_length: 2400 },
      { ...testRecord, id: 8, final_id: 11, method: 'RT', result: 'rejected', test_length: 1100 },
    ]);
    (ApiService.getFinalInspections as jest.Mock).mockResolvedValue([
      { ...finalRecord, id: 10 },
      { ...finalRecord, id: 11, joint_no: 'J-2' },
    ]);

    render(<NDTStatus />);

    expect(await screen.findByText('Total Length: 3500.0 mm')).toBeInTheDocument();
    expect(screen.getByText('Rejected: 200.0 mm')).toBeInTheDocument();
    expect(screen.getByText('Reject Rate: 5.7%')).toBeInTheDocument();
  });

  test('ticking a row turns the editable cells into inputs', async () => {
    render(<NDTStatus />);

    const checkbox = await screen.findByRole('checkbox');
    fireEvent.click(checkbox);

    expect(await screen.findByLabelText('Weld site')).toBeInTheDocument();
    expect(screen.getByLabelText('Weld length')).toBeInTheDocument();
    expect(screen.getByLabelText('Test length')).toBeInTheDocument();
    expect(screen.getByLabelText('Method')).toBeInTheDocument();
    expect(screen.getByLabelText('Report number')).toBeInTheDocument();
    expect(screen.getAllByLabelText('Result').length).toBeGreaterThan(1);
    expect(screen.getByLabelText('Rejected length')).toBeInTheDocument();
  });

  test('save sends only the edited values to the API and refreshes', async () => {
    render(<NDTStatus />);

    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.change(await screen.findByLabelText('Test length'), { target: { value: '120' } });
    fireEvent.change(screen.getByLabelText('Report number'), { target: { value: 'RT-REPORT-0002' } });
    fireEvent.click(screen.getByLabelText('Save inline changes'));

    await waitFor(() => expect(ApiService.updateNDTStatusRecord).toHaveBeenCalledWith(
      1,
      5,
      { test_length: 120, ndt_report_no: 'RT-REPORT-0002' },
    ));
    await waitFor(() => expect(ApiService.getNDTStatus).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByLabelText('Test length')).toBeNull());
  });

  test('saving an unrelated cell does not resend the existing report number', async () => {
    render(<NDTStatus />);

    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.change(await screen.findByLabelText('Test length'), { target: { value: '130' } });
    fireEvent.click(screen.getByLabelText('Save inline changes'));

    await waitFor(() => expect(ApiService.updateNDTStatusRecord).toHaveBeenCalledWith(
      1,
      5,
      { test_length: 130 },
    ));
  });

  test('blocks an invalid report number before calling the API', async () => {
    render(<NDTStatus />);

    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.change(await screen.findByLabelText('Report number'), { target: { value: 'UT-001' } });
    fireEvent.click(screen.getByLabelText('Save inline changes'));

    expect(await screen.findByText(/Invalid NDT report number/i)).toBeInTheDocument();
    expect(ApiService.updateNDTStatusRecord).not.toHaveBeenCalled();
  });

  test('cancel discards the edits without calling the API', async () => {
    render(<NDTStatus />);

    fireEvent.click(await screen.findByRole('checkbox'));
    fireEvent.change(await screen.findByLabelText('Test length'), { target: { value: '999' } });
    fireEvent.click(screen.getByLabelText('Cancel inline changes'));

    await waitFor(() => expect(screen.queryByLabelText('Test length')).toBeNull());
    expect(ApiService.updateNDTStatusRecord).not.toHaveBeenCalled();
  });

  test('has no accessibility violations once loaded', async () => {
    const { container } = render(<NDTStatus />);

    await waitFor(() => expect(container.querySelector('table')).toBeTruthy());

    expect(await axe(container)).toHaveNoViolations();
  });
});
