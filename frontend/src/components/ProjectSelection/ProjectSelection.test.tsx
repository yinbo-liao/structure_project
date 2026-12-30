import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import { MemoryRouter } from 'react-router-dom';
import { axe, toHaveNoViolations } from 'jest-axe';
import ProjectSelection from './ProjectSelection';
import { ApiService } from '../../services/api';

expect.extend(toHaveNoViolations);

const mockNavigate = jest.fn();
jest.mock('react-router-dom', () => ({
  ...jest.requireActual('react-router-dom'),
  useNavigate: () => mockNavigate,
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

jest.mock('../../services/api', () => ({
  ApiService: {
    getProjects: jest.fn(),
    getProjectSummary: jest.fn(),
    getUsers: jest.fn(),
    assignProjectsToUser: jest.fn(),
    createProject: jest.fn(),
  },
}));

import { useAuth } from '../../contexts/AuthContext';

const project = {
  id: 1,
  name: 'Structure One',
  code: 'STR-1',
  description: 'Demo',
  owner_id: 1,
  project_type: 'structure',
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

const summary = {
  project_id: 1,
  project_name: 'Structure One',
  total_joints: 10,
  fitup_done: 4,
  final_done: 2,
  material_used: 8,
  material_missing_from_fitup: 1,
  material_pending_inspection: 2,
  material_inspected: 6,
  material_rejected: 0,
  ndt_requests_total: 3,
  ndt_requests_pending: 1,
  ndt_requests_approved: 2,
  weld_accept_length_total: 0,
  weld_reject_length_total: 0,
  ndt_success_rates: {},
  fitup_outstanding: 6,
  final_outstanding: 8,
  ndt_done: 2,
  ndt_outstanding: 1,
  wps_total: 0,
  wps_active: 0,
  welder_total: 0,
  welder_active: 0,
};

beforeEach(() => {
  jest.clearAllMocks();
  localStorage.clear();
  (useAuth as jest.Mock).mockReturnValue({
    user: { id: 1, email: 'admin@test.com', full_name: 'Admin', role: 'admin' },
    logout: jest.fn(),
    setSelectedProject: jest.fn(),
  });
  (ApiService.getProjects as jest.Mock).mockResolvedValue([project]);
  (ApiService.getProjectSummary as jest.Mock).mockResolvedValue(summary);
  (ApiService.getUsers as jest.Mock).mockResolvedValue([]);
});

test('selects a project and navigates to the dashboard', async () => {
  const setSelectedProject = jest.fn();
  (useAuth as jest.Mock).mockReturnValue({
    user: { id: 1, email: 'admin@test.com', full_name: 'Admin', role: 'admin' },
    logout: jest.fn(),
    setSelectedProject,
  });
  render(
    <MemoryRouter>
      <ProjectSelection />
    </MemoryRouter>
  );
  expect(await screen.findByText('Structure One')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /^enter$/i }));
  expect(setSelectedProject).toHaveBeenCalledWith(project);
  expect(mockNavigate).toHaveBeenCalledWith('/dashboard');
});

test('has no accessibility violations', async () => {
  const { container } = render(
    <MemoryRouter>
      <ProjectSelection />
    </MemoryRouter>
  );
  expect(await screen.findByText('Structure One')).toBeInTheDocument();
  expect(await axe(container)).toHaveNoViolations();
});
