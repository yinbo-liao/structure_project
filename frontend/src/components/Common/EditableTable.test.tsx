import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import EditableTable, { Column } from './EditableTable';

jest.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({
    canEdit: () => true,
    canDelete: () => true,
  }),
}));

const columns: Column[] = [
  { field: 'piece_mark_no', headerName: 'Piece Mark', editable: true },
  { field: 'grade', headerName: 'Grade', editable: true },
];

const originalRow = {
  id: 1,
  piece_mark_no: 'PM-1',
  grade: 'A36',
  updated_at: '2026-01-01T00:00:00Z',
};

function renderTable(overrides: Partial<React.ComponentProps<typeof EditableTable>> = {}) {
  return render(
    <EditableTable
      data={[originalRow]}
      columns={columns}
      selectable={false}
      showActions
      onUpdate={jest.fn()}
      {...overrides}
    />
  );
}

function deferred<T = void>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: any) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function startEditingGrade(nextGrade: string) {
  fireEvent.click(screen.getByLabelText('Edit row 1'));
  const gradeInput = screen.getByDisplayValue('A36');
  fireEvent.change(gradeInput, { target: { value: nextGrade } });
}

test('sends last-known updated_at and shows per-row saving state while saving', async () => {
  const pending = deferred();
  const onUpdate = jest.fn(() => pending.promise);
  renderTable({ onUpdate });
  startEditingGrade('A572');

  const save = screen.getByLabelText('Save row 1');
  fireEvent.click(save);
  expect(await screen.findByLabelText('Saving row 1')).toBeInTheDocument();
  expect(screen.getByLabelText('Save row 1')).toBeDisabled();
  expect(screen.getByLabelText('Cancel row 1')).toBeDisabled();
  expect(onUpdate).toHaveBeenCalledWith(
    1,
    expect.objectContaining({ grade: 'A572', expected_updated_at: '2026-01-01T00:00:00Z' })
  );

  pending.resolve();
  await waitFor(() => expect(screen.getByText('Record updated successfully')).toBeInTheDocument());
  expect(screen.queryByLabelText('Save row 1')).not.toBeInTheDocument();
});

test('rolls back the optimistic draft and shows a safe error toast on failure', async () => {
  const onUpdate = jest.fn().mockRejectedValue({
    response: { status: 500, data: { detail: 'boom secret stack' } },
  });
  renderTable({ onUpdate });
  startEditingGrade('A999');
  fireEvent.click(screen.getByLabelText('Save row 1'));

  await waitFor(() => expect(screen.getByText('The server could not complete the request. Please try again.')).toBeInTheDocument());
  expect(screen.getByDisplayValue('A36')).toBeInTheDocument();
  expect(screen.queryByText(/secret stack/)).not.toBeInTheDocument();
});

test('shows a conflict message, invokes onConflict, and keeps the current record', async () => {
  const currentRecord = {
    id: 1,
    piece_mark_no: 'PM-1',
    grade: 'A992',
    updated_at: '2026-01-02T00:00:00Z',
  };
  const onUpdate = jest.fn().mockRejectedValue({
    response: {
      status: 409,
      data: {
        detail: {
          message: 'This record was modified by someone else.',
          current_record: currentRecord,
        },
      },
    },
  });
  const onConflict = jest.fn();
  renderTable({ onUpdate, onConflict });
  startEditingGrade('A572');
  fireEvent.click(screen.getByLabelText('Save row 1'));

  await waitFor(() => expect(screen.getByText('This record was modified by someone else.')).toBeInTheDocument());
  expect(onConflict).toHaveBeenCalledWith(currentRecord);
  expect(screen.getByDisplayValue('A992')).toBeInTheDocument();
});

test('guards unsaved edits against beforeunload while editing', () => {
  renderTable({ onUpdate: jest.fn() });
  fireEvent.click(screen.getByLabelText('Edit row 1'));
  const blocked = new Event('beforeunload', { cancelable: true });
  window.dispatchEvent(blocked);
  expect(blocked.defaultPrevented).toBe(true);

  fireEvent.click(screen.getByLabelText('Cancel row 1'));
  const allowed = new Event('beforeunload', { cancelable: true });
  window.dispatchEvent(allowed);
  expect(allowed.defaultPrevented).toBe(false);
});
