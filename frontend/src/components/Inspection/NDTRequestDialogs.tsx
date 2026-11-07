import React from 'react';
import {
  Button,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Grid,
  MenuItem,
  TextField,
  Typography,
} from '@mui/material';
import { FinalInspection, NDTRequest } from '../../types';

/**
 * Dialogs for the NDT request screen, split out so the screen file stays
 * focused on the request table and its data flow.
 */

export interface NDTFinalOption {
  id: number;
  label: string;
  fi: FinalInspection;
}

export interface NDTRequestFormDialogProps {
  open: boolean;
  /** True when editing an existing request rather than creating one. */
  editing: boolean;
  form: Partial<NDTRequest>;
  finalOptions: NDTFinalOption[];
  contractorOptions: string[];
  onChange: (form: Partial<NDTRequest>) => void;
  onCancel: () => void;
  onSubmit: () => void;
}

export const NDTRequestFormDialog: React.FC<NDTRequestFormDialogProps> = ({
  open,
  editing,
  form,
  finalOptions,
  contractorOptions,
  onChange,
  onCancel,
  onSubmit,
}) => {
  const selectFinal = (id: number) => {
    const opt = finalOptions.find(o => o.id === id);
    if (!opt) return;
    const fi = opt.fi;
    onChange({
      ...form,
      final_id: id,
      system_no: fi.system_no,
      line_no: fi.line_no,
      spool_no: fi.spool_no,
      joint_no: fi.joint_no,
      weld_type: fi.weld_type,
      welder_no: fi.welder_no,
      weld_size: fi.weld_length,
      pipe_dia: (fi as any).pipe_dia,
      inspection_category: fi.inspection_category || 'type-I',
    });
  };

  return (
    <Dialog open={open} onClose={onCancel} maxWidth="md" fullWidth>
      <DialogTitle>{editing ? 'Edit' : 'New'} Structure NDT Request</DialogTitle>
      <DialogContent>
        <Grid container spacing={2} sx={{ mt: 1 }}>
          <Grid item xs={12} sm={6}>
            <TextField
              select
              fullWidth
              label="Joint (Final Accepted)"
              value={(form.final_id as any) || ''}
              onChange={e => selectFinal(Number(e.target.value))}
            >
              {finalOptions.map(o => (
                <MenuItem key={o.id} value={o.id}>{o.label}</MenuItem>
              ))}
            </TextField>
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField
              select
              fullWidth
              label="NDT-Contractor"
              value={form.contractor || ''}
              onChange={e => onChange({ ...form, contractor: e.target.value })}
            >
              {contractorOptions.map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
            </TextField>
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth label="Department" value={form.department || ''} onChange={e => onChange({ ...form, department: e.target.value })} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField select fullWidth label="Requirement" value={form.requirement || 'full joint'} onChange={e => onChange({ ...form, requirement: e.target.value })}>
              {['full joint', 'partial'].map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
            </TextField>
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField select fullWidth label="NDT Type" value={form.ndt_type || 'UT'} onChange={e => onChange({ ...form, ndt_type: e.target.value })}>
              {['RT', 'UT', 'PT', 'MP', 'FT', 'PMI'].map(m => (<MenuItem key={m} value={m}>{m}</MenuItem>))}
            </TextField>
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth label="Report No" value={form.ndt_report_no || ''} onChange={e => onChange({ ...form, ndt_report_no: e.target.value })} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField select fullWidth label="Result" value={form.ndt_result || ''} onChange={e => onChange({ ...form, ndt_result: e.target.value })}>
              {['accepted', 'rejected'].map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
            </TextField>
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField select fullWidth label="Weld Process" value={form.weld_process || 'GTAW'} onChange={e => onChange({ ...form, weld_process: e.target.value })}>
              {['GTAW', 'SMAW', 'FCAW'].map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
            </TextField>
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth type="datetime-local" label="Request Time" value={(form.request_time as any) || ''} onChange={e => onChange({ ...form, request_time: e.target.value })} InputLabelProps={{ shrink: true }} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth type="datetime-local" label="Test Time" value={(form.test_time as any) || ''} onChange={e => onChange({ ...form, test_time: e.target.value })} InputLabelProps={{ shrink: true }} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth label="Drawing No" value={form.system_no || ''} onChange={e => onChange({ ...form, system_no: e.target.value })} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth label="Structure Category" value={form.line_no || ''} onChange={e => onChange({ ...form, line_no: e.target.value })} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth label="Page No" value={form.spool_no || ''} onChange={e => onChange({ ...form, spool_no: e.target.value })} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField fullWidth label="Joint No" value={form.joint_no || ''} onChange={e => onChange({ ...form, joint_no: e.target.value })} />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField
              select
              fullWidth
              label="Inspection Category"
              value={form.inspection_category || 'type-I'}
              onChange={e => onChange({ ...form, inspection_category: e.target.value as NDTRequest['inspection_category'] })}
            >
              <MenuItem value="type-I">Type I</MenuItem>
              <MenuItem value="type-II">Type II</MenuItem>
              <MenuItem value="type-III">Type III</MenuItem>
              <MenuItem value="type-IV">Special</MenuItem>
            </TextField>
          </Grid>
          <Grid item xs={12}>
            <TextField fullWidth label="Detail" value={form.detail_description || ''} onChange={e => onChange({ ...form, detail_description: e.target.value })} multiline rows={3} />
          </Grid>
        </Grid>
      </DialogContent>
      <DialogActions>
        <Button onClick={onCancel}>Cancel</Button>
        <Button onClick={onSubmit} variant="contained">{editing ? 'Save' : 'Create'}</Button>
      </DialogActions>
    </Dialog>
  );
};

export interface DeleteNDTRequestDialogProps {
  open: boolean;
  row: NDTRequest | null;
  onCancel: () => void;
  onConfirm: () => void;
}

export const DeleteNDTRequestDialog: React.FC<DeleteNDTRequestDialogProps> = ({
  open,
  row,
  onCancel,
  onConfirm,
}) => (
  <Dialog open={open} onClose={onCancel} maxWidth="sm" fullWidth>
    <DialogTitle>Delete NDT Request</DialogTitle>
    <DialogContent>
      <Typography>
        Confirm deletion for joint: {(row?.line_no || '-') + '-' + (row?.spool_no || '-') + '-' + (row?.joint_no || '-')}
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
        Contractor: {row?.contractor || '-'} • Requirement: {row?.requirement || '-'}
      </Typography>
    </DialogContent>
    <DialogActions>
      <Button onClick={onCancel}>Cancel</Button>
      <Button onClick={onConfirm} color="error" variant="contained">Delete</Button>
    </DialogActions>
  </Dialog>
);
