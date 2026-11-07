import React from 'react';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Checkbox,
  MenuItem,
  Typography,
} from '@mui/material';
import { FinalInspection, NDTRequest } from '../../types';

/**
 * Required-method table for the NDT request screen.
 *
 * Split out of NDTRequests.tsx so the screen keeps only data loading and
 * mutation logic. Rows are final inspections with an accepted result that
 * still need an NDT request for one of their methods.
 */

export interface NDTRequiredEntry {
  /** `${projectId}-${systemNo}-${lineNo}-${spoolNo}-${jointNo}-${method}` */
  key: string;
  final: FinalInspection;
  method: string;
  exists: boolean;
}

export interface NDTDraft {
  request_time?: string;
  rfi_no?: string;
}

export interface NDTRequestsTableProps {
  rows: NDTRequiredEntry[];
  existingMap: Map<string, NDTRequest>;
  selectedKeys: Set<string>;
  drafts: Record<string, NDTDraft>;
  bulk: { contractor: string; requirement: string };
  canEdit: () => boolean;
  onToggleSelected: (key: string) => void;
  onCreateFromFinal: (entry: NDTRequiredEntry) => void;
  onDraftChange: (key: string, field: keyof NDTDraft, value: string) => void;
}

const headerCell = {
  fontWeight: 600,
  backgroundColor: 'grey.100',
  fontSize: '0.875rem',
  padding: '16px 16px',
  borderBottom: '2px solid',
  borderBottomColor: 'primary.main',
};

const bodyCell = { padding: '12px 16px', fontSize: '0.875rem' };

export const NDTRequestsTable: React.FC<NDTRequestsTableProps> = ({
  rows,
  existingMap,
  selectedKeys,
  drafts,
  bulk,
  canEdit,
  onToggleSelected,
  onCreateFromFinal,
  onDraftChange,
}) => (
  <Table size="medium" sx={{ minWidth: 1600 }}>
    <TableHead>
      <TableRow>
        <TableCell sx={{ ...headerCell, padding: '16px 8px', width: 60 }}><strong>Select</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>Block no</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>Drawing No</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 160, minWidth: 160 }}><strong>NDT Contractor</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 120, minWidth: 120 }}><strong>contractor</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>Structure Category</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>Joint No</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>Weld Type</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 160, minWidth: 160 }}><strong>Inspection Category</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>Welder No</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>Weld Length</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 160, minWidth: 160 }}><strong>Requirement</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 140, minWidth: 140 }}><strong>NDT Method</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 180, minWidth: 180 }}><strong>Request Status</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 180, minWidth: 180 }}><strong>Request Date</strong></TableCell>
        <TableCell sx={{ ...headerCell, width: 160, minWidth: 160 }}><strong>RFI No</strong></TableCell>
      </TableRow>
    </TableHead>
    <TableBody>
      {rows.length === 0 ? (
        <TableRow>
          <TableCell colSpan={16} align="center" sx={{ padding: '24px 16px' }}>
            <Typography variant="body2" color="text.secondary">
              No required NDT methods from final inspections
            </Typography>
          </TableCell>
        </TableRow>
      ) : (
        rows.map((e) => {
          const req = existingMap.get(e.key);
          const selected = selectedKeys.has(e.key);
          return (
            <TableRow key={e.key} sx={{ '&:hover': { backgroundColor: 'action.hover' } }}>
              <TableCell sx={{ padding: '12px 8px' }}>
                <Checkbox
                  checked={selected}
                  onChange={() => onToggleSelected(e.key)}
                  disabled={e.exists || !canEdit()}
                  size="small"
                  inputProps={{ 'aria-label': `Select ${e.final.joint_no || 'joint'} ${e.method}` }}
                />
              </TableCell>
              <TableCell sx={bodyCell}>{e.final.block_no || '-'}</TableCell>
              <TableCell sx={bodyCell}>{(req as any)?.draw_no || (e.final as any).draw_no || '-'}</TableCell>
              <TableCell sx={bodyCell}>{bulk.contractor || '-'}</TableCell>
              <TableCell sx={bodyCell}>{(req as any)?.draw_no || (e.final as any).draw_no || e.final.system_no || '-'}</TableCell>
              <TableCell sx={bodyCell}>{(req as any)?.structure_category || (e.final as any).structure_category || e.final.line_no || '-'}</TableCell>
              <TableCell sx={bodyCell}>{req?.joint_no || (e.final as any).joint_no || '-'}</TableCell>
              <TableCell sx={bodyCell}>{e.final.weld_type || '-'}</TableCell>
              <TableCell sx={bodyCell}>{e.final.inspection_category || 'type-I'}</TableCell>
              <TableCell sx={bodyCell}>{e.final.welder_no || '-'}</TableCell>
              <TableCell sx={bodyCell}>{e.final.weld_length || '-'}</TableCell>
              <TableCell sx={bodyCell}>{bulk.requirement}</TableCell>
              <TableCell sx={bodyCell}>{e.method}</TableCell>
              <TableCell sx={{ padding: '12px 16px' }}>
                <TextField
                  select
                  size="small"
                  value={e.exists ? 'RFI Raised' : 'pending'}
                  onChange={(ev) => {
                    if (String(ev.target.value) === 'RFI Raised' && !e.exists) {
                      onCreateFromFinal(e);
                    }
                  }}
                  disabled={!(selected && !e.exists && drafts[e.key]?.request_time && drafts[e.key]?.rfi_no)}
                  sx={{ minWidth: 140 }}
                >
                  <MenuItem value="pending">pending</MenuItem>
                  <MenuItem value="RFI Raised">RFI Raised</MenuItem>
                </TextField>
              </TableCell>
              <TableCell sx={{ padding: '12px 16px' }}>
                {e.exists ? (
                  req?.request_time ? new Date(req.request_time).toLocaleDateString() : '-'
                ) : selected ? (
                  <TextField
                    size="small"
                    type="date"
                    value={drafts[e.key]?.request_time || ''}
                    onChange={(ev) => onDraftChange(e.key, 'request_time', ev.target.value)}
                    sx={{ minWidth: 160 }}
                  />
                ) : (
                  '-'
                )}
              </TableCell>
              <TableCell sx={{ padding: '12px 16px' }}>
                {e.exists ? (
                  req?.ndt_report_no || '-'
                ) : selected ? (
                  <TextField
                    size="small"
                    placeholder="Enter RFI No"
                    value={drafts[e.key]?.rfi_no || ''}
                    onChange={(ev) => onDraftChange(e.key, 'rfi_no', ev.target.value)}
                    sx={{ minWidth: 140 }}
                  />
                ) : (
                  '-'
                )}
              </TableCell>
            </TableRow>
          );
        })
      )}
    </TableBody>
  </Table>
);
