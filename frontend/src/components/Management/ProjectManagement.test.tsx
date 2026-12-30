import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import ProjectManagement from './ProjectManagement';
import ApiService from '../../services/api';

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getProjects: jest.fn(),
    createProject: jest.fn(),
    updateProject: jest.fn(),
    deleteProject: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

const LOGO = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';

describe('Project management screen', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    (useAuth as jest.Mock).mockReturnValue({
      user: { id: 1, email: 'admin@mpdms.com', role: 'admin' },
    });
    (ApiService.getProjects as jest.Mock).mockResolvedValue([
      {
        id: 1,
        name: 'Refinery Expansion',
        code: 'RE-1',
        description: 'Phase 1',
        project_type: 'structure',
        builder_name: 'Apex Builders',
        builder_logo: LOGO,
        client_name: 'Northwind Energy',
        client_logo: LOGO,
        project_class: 'Class 1',
      },
    ]);
  });

  test('shows builder logo, client logo and class columns', async () => {
    const { container } = render(<ProjectManagement />);

    expect(await screen.findByText('Apex Builders')).toBeInTheDocument();
    expect(screen.getByText('Northwind Energy')).toBeInTheDocument();
    expect(screen.getByText('Class 1')).toBeInTheDocument();

    expect(screen.getByRole('columnheader', { name: 'Builder' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Client' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Class' })).toBeInTheDocument();

    const avatars = container.querySelectorAll('img[src^="data:image/"]');
    expect(avatars.length).toBe(2);
    avatars.forEach(avatar => expect(avatar).toHaveAttribute('alt', ''));
  });

  test('falls back to a dash when a project has no profile values', async () => {
    (ApiService.getProjects as jest.Mock).mockResolvedValue([
      { id: 2, name: 'Bare Project', code: 'BP-1', project_type: 'structure' },
    ]);

    render(<ProjectManagement />);

    expect(await screen.findByText('Bare Project')).toBeInTheDocument();
    expect(screen.getAllByText('-').length).toBeGreaterThanOrEqual(3);
  });
});
