import React from 'react';
import { Box, Button, MenuItem, TextField, Typography } from '@mui/material';

export interface ServerPagerProps {
  page: number;
  rowsPerPage: number;
  /** True when the last fetched page was full (there may be more rows). */
  hasNext: boolean;
  onPageChange: (page: number) => void;
  onRowsPerPageChange?: (rowsPerPage: number) => void;
  rowsPerPageOptions?: number[];
  disabled?: boolean;
}

/**
 * Lightweight prev/next pagination for server-side list endpoints. The backend
 * exposes skip/limit (no total-count header), so next is enabled while the
 * previous page was full; "Page N+" communicates that more rows may exist.
 */
const ServerPager: React.FC<ServerPagerProps> = ({
  page,
  rowsPerPage,
  hasNext,
  onPageChange,
  onRowsPerPageChange,
  rowsPerPageOptions = [25, 50, 100, 200],
  disabled = false,
}) => (
  <Box
    sx={{
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'flex-end',
      gap: 1.5,
      px: 2,
      py: 1,
      borderTop: 1,
      borderColor: 'divider',
    }}
  >
    <Button
      size="small"
      variant="outlined"
      disabled={disabled || page === 0}
      onClick={() => onPageChange(page - 1)}
      aria-label="Previous page"
    >
      Previous
    </Button>
    <Typography variant="body2" color="text.secondary" data-testid="server-pager-label">
      Page {page + 1}{hasNext ? '+' : ''}
    </Typography>
    <Button
      size="small"
      variant="outlined"
      disabled={disabled || !hasNext}
      onClick={() => onPageChange(page + 1)}
      aria-label="Next page"
    >
      Next
    </Button>
    {onRowsPerPageChange && (
      <TextField
        select
        size="small"
        label="Rows per page"
        value={rowsPerPage}
        onChange={(event) => onRowsPerPageChange(Number(event.target.value))}
        sx={{ minWidth: 120 }}
        SelectProps={{ native: false }}
      >
        {rowsPerPageOptions.map((option) => (
          <MenuItem key={option} value={option}>{option}</MenuItem>
        ))}
      </TextField>
    )}
  </Box>
);

export default ServerPager;
