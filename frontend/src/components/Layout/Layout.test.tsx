import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import { MemoryRouter } from 'react-router-dom';
import { axe, toHaveNoViolations } from 'jest-axe';
import Layout from './Layout';
import ApiService from '../../services/api';

jest.mock('../../services/api', () => ({
  __esModule: true,
  default: {
    getProjectSummary: jest.fn(),
  },
}));

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: jest.fn(),
}));

import { useAuth } from '../../contexts/AuthContext';

expect.extend(toHaveNoViolations);

const selectedProject = { id: 1, name: 'Test Project', code: 'TP001' };
const user = {
  id: 1,
  email: 'admin@test.com',
  full_name: 'Admin User',
  role: 'admin' as const,
};

describe('Layout navigation', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    localStorage.clear();
    window.HTMLElement.prototype.scrollIntoView = jest.fn();
    (ApiService.getProjectSummary as jest.Mock).mockResolvedValue({
      total_joints: 10,
      fitup_done: 4,
      final_done: 2,
    });
    (useAuth as jest.Mock).mockReturnValue({
      user,
      selectedProject,
      loading: false,
      logout: jest.fn(),
    });
  });

  test('shows AI Assistant directly below Dashboard and opens the assistant panel', async () => {
    render(
      <MemoryRouter>
        <Layout><div>Page content</div></Layout>
      </MemoryRouter>
    );

    const assistantItem = screen.getByRole('button', { name: 'AI Assistant' });
    const dashboardItem = screen.getByRole('button', { name: 'Dashboard' });

    expect(assistantItem).toBeInTheDocument();
    expect(
      dashboardItem.compareDocumentPosition(assistantItem) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
    expect((await screen.findAllByText('Joints: 4/10')).length).toBeGreaterThan(0);

    fireEvent.click(assistantItem);
    expect(await screen.findByLabelText('Message the project assistant')).toBeInTheDocument();
  });

  test('renders the assistant only when a project is selected', () => {
    (useAuth as jest.Mock).mockReturnValue({
      user,
      selectedProject: null,
      loading: false,
      logout: jest.fn(),
    });

    render(
      <MemoryRouter>
        <Layout><div>Page content</div></Layout>
      </MemoryRouter>
    );

    expect(screen.getByRole('button', { name: 'AI Assistant' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /open ai assistant/i })).not.toBeInTheDocument();
  });

  test('has no accessibility violations', async () => {
    const { container } = render(
      <MemoryRouter>
        <Layout><div>Page content</div></Layout>
      </MemoryRouter>
    );
    expect(await axe(container)).toHaveNoViolations();
  });
});
