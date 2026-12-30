import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';
import UploadPreviewDialog from './UploadPreviewDialog';
import type { UploadPreviewResult } from '../../services/api';

const preview: UploadPreviewResult = {
  upload_type: 'material_register',
  dry_run: true,
  filename: 'materials.csv',
  total_rows: 3,
  valid_rows: 2,
  invalid_rows: 1,
  summary: { create: 1, update: 1, invalid: 1 },
  rows_preview: [],
  errors: [{ row: 3, field: 'structure_category', message: 'structure_category must be one of' }],
  error_csv: 'row,field,message\r\n3,structure_category,structure_category must be one of\r\n',
  policy: 'Preview is read-only.',
};

test('shows preview summary, errors, downloads error CSV and commits valid rows', async () => {
  const onClose = jest.fn();
  const onCommit = jest.fn();
  let capturedBlob: Blob | null = null;
  const createObjectURL = jest.fn((blob: Blob) => {
    capturedBlob = blob;
    return 'blob:preview';
  });
  const revokeObjectURL = jest.fn();
  Object.defineProperty(URL, 'createObjectURL', { value: createObjectURL, configurable: true });
  Object.defineProperty(URL, 'revokeObjectURL', { value: revokeObjectURL, configurable: true });
  const clickSpy = jest.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

  render(
    <UploadPreviewDialog open preview={preview} onClose={onClose} onCommit={onCommit} />
  );
  expect(screen.getByText('Upload preview — materials.csv')).toBeInTheDocument();
  expect(screen.getByText('Valid: 2')).toBeInTheDocument();
  expect(screen.getByText('Invalid: 1')).toBeInTheDocument();
  expect(screen.getByText('structure_category must be one of')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: /download error csv/i }));
  expect(createObjectURL).toHaveBeenCalled();
  expect(clickSpy).toHaveBeenCalled();
  expect(capturedBlob).not.toBeNull();
  const csvText = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(capturedBlob!);
  });
  expect(csvText).toContain('3,structure_category');
  expect(revokeObjectURL).toHaveBeenCalledWith('blob:preview');

  fireEvent.click(screen.getByRole('button', { name: /commit 2 valid row/i }));
  expect(onCommit).toHaveBeenCalled();
  clickSpy.mockRestore();
});

test('disables commit when no valid rows exist and shows a commit error', () => {
  render(
    <UploadPreviewDialog
      open
      preview={{ ...preview, valid_rows: 0, invalid_rows: 3, summary: { create: 0, update: 0, invalid: 3 } }}
      error="Commit failed"
      onClose={jest.fn()}
      onCommit={jest.fn()}
    />
  );
  expect(screen.getByRole('button', { name: /commit 0 valid row/i })).toBeDisabled();
  expect(screen.getByText('Commit failed')).toBeInTheDocument();
});
