import React from 'react';
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from '@mui/material';
import DownloadIcon from '@mui/icons-material/Download';
import type { UploadPreviewResult } from '../../services/api';

interface UploadPreviewDialogProps {
  open: boolean;
  preview: UploadPreviewResult | null;
  committing?: boolean;
  error?: string | null;
  onClose: () => void;
  onCommit: () => void;
}

function downloadErrorCsv(preview: UploadPreviewResult): void {
  const blob = new Blob([preview.error_csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `${preview.filename.replace(/\.[^.]+$/, '')}_errors.csv`;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

/** UX-004 dry-run preview: summary, row-level reasons, error CSV + commit. */
const UploadPreviewDialog: React.FC<UploadPreviewDialogProps> = ({
  open,
  preview,
  committing = false,
  error,
  onClose,
  onCommit,
}) => {
  if (!preview) return null;
  const errors = preview.errors || [];
  return (
    <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth aria-labelledby="upload-preview-title">
      <DialogTitle id="upload-preview-title">Upload preview — {preview.filename}</DialogTitle>
      <DialogContent>
        <Stack direction="row" spacing={1} flexWrap="wrap" sx={{ mb: 2 }}>
          <Chip label={`Total rows: ${preview.total_rows}`} />
          <Chip color="success" label={`Valid: ${preview.valid_rows}`} />
          <Chip color={preview.invalid_rows ? 'error' : 'default'} label={`Invalid: ${preview.invalid_rows}`} />
          <Chip color="info" label={`Create: ${preview.summary.create}`} />
          <Chip color="info" label={`Update: ${preview.summary.update}`} />
        </Stack>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          {preview.policy}
        </Typography>
        {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
        {errors.length > 0 ? (
          <>
            <Alert severity="warning" sx={{ mb: 2 }}>
              {errors.length} row error(s) found. Download the error CSV, fix those rows, and re-upload.
            </Alert>
            <TableContainer sx={{ maxHeight: 320 }}>
              <Table size="small" aria-label="Upload row errors">
                <TableHead>
                  <TableRow>
                    <TableCell>Row</TableCell>
                    <TableCell>Field</TableCell>
                    <TableCell>Reason</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {errors.slice(0, 100).map((item, index) => (
                    <TableRow key={`${item.row}-${item.field}-${index}`}>
                      <TableCell>{item.row}</TableCell>
                      <TableCell>{item.field}</TableCell>
                      <TableCell>{item.message}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </>
        ) : (
          <Alert severity="success">All rows are valid and ready to commit.</Alert>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={committing}>Cancel</Button>
        <Button
          onClick={() => downloadErrorCsv(preview)}
          startIcon={<DownloadIcon />}
          disabled={errors.length === 0}
        >
          Download error CSV
        </Button>
        <Button
          variant="contained"
          onClick={onCommit}
          disabled={committing || preview.valid_rows === 0}
          startIcon={committing ? <CircularProgress size={16} color="inherit" /> : undefined}
        >
          {committing ? 'Committing…' : `Commit ${preview.valid_rows} valid row(s)`}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default UploadPreviewDialog;
