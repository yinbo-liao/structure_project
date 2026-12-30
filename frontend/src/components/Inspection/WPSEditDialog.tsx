import React from 'react';
import {
  Box,
  Button,
  Chip,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  TextField,
} from '@mui/material';

interface WPSEditDialogProps {
  open: boolean;
  editForm: any;
  setEditForm: (next: any) => void;
  positionOptions: (trade: string) => string[];
  processOptions: string[];
  onClose: () => void;
  onSubmit: () => void;
}

/** Focused edit dialog extracted from WPSRegister (UX-001). */
const WPSEditDialog: React.FC<WPSEditDialogProps> = ({
  open,
  editForm,
  setEditForm,
  positionOptions,
  processOptions,
  onClose,
  onSubmit,
}) => (
  <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
    <DialogTitle>Edit WPS</DialogTitle>
    <DialogContent>
      <Box component="form" sx={{ mt: 2 }}>
        <Grid container spacing={2}>
          <Grid item xs={12} sm={6}>
            <TextField
              fullWidth
              label="WPS No"
              value={editForm.wps_no || ''}
              onChange={(e) => setEditForm({ ...editForm, wps_no: e.target.value })}
              required
            />
          </Grid>
          <Grid item xs={12} sm={6}>
            <FormControl fullWidth>
              <InputLabel>Job Trade</InputLabel>
              <Select
                value={editForm.job_trade || 'structure'}
                label="Job Trade"
                onChange={(e) => {
                  const jt = String(e.target.value);
                  const pos = positionOptions(jt);
                  setEditForm({
                    ...editForm,
                    job_trade: jt,
                    position: pos.includes(editForm.position) ? editForm.position : '',
                  });
                }}
              >
                <MenuItem value="structure">Structure</MenuItem>
                <MenuItem value="pipe">Pipe</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} sm={6}>
            <FormControl fullWidth>
              <InputLabel>Position</InputLabel>
              <Select
                value={editForm.position || ''}
                label="Position"
                onChange={(e) => setEditForm({ ...editForm, position: String(e.target.value) })}
              >
                {positionOptions(editForm.job_trade || 'structure').map((p) => (
                  <MenuItem key={p} value={p}>{p}</MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} sm={6}>
            <FormControl fullWidth>
              <InputLabel>Process</InputLabel>
              <Select
                multiple
                value={editForm.process || []}
                label="Process"
                onChange={(e) => setEditForm({
                  ...editForm,
                  process: typeof e.target.value === 'string' ? e.target.value.split(',') : e.target.value,
                })}
                renderValue={(selected) => (
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {(Array.isArray(selected) ? selected : []).map((value: any) => (
                      <Chip key={value} label={value} size="small" />
                    ))}
                  </Box>
                )}
              >
                {processOptions.map((p) => (
                  <MenuItem key={p} value={p}>{p}</MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField
              fullWidth
              label="Material Group"
              value={editForm.material_group || ''}
              onChange={(e) => setEditForm({ ...editForm, material_group: e.target.value })}
            />
          </Grid>
          <Grid item xs={12} sm={6}>
            <TextField
              fullWidth
              label="Thickness Range"
              value={editForm.thickness_range || ''}
              onChange={(e) => setEditForm({ ...editForm, thickness_range: e.target.value })}
            />
          </Grid>
          {editForm.job_trade === 'pipe' && (
            <Grid item xs={12} sm={6}>
              <TextField
                fullWidth
                label="Pipe Dia"
                value={editForm.pipe_dia || ''}
                onChange={(e) => setEditForm({ ...editForm, pipe_dia: e.target.value })}
              />
            </Grid>
          )}
          <Grid item xs={12} sm={6}>
            <FormControl fullWidth>
              <InputLabel>Status</InputLabel>
              <Select
                value={editForm.status || 'active'}
                label="Status"
                onChange={(e) => setEditForm({ ...editForm, status: e.target.value })}
              >
                <MenuItem value="active">Active</MenuItem>
                <MenuItem value="inactive">Inactive</MenuItem>
              </Select>
            </FormControl>
          </Grid>
        </Grid>
      </Box>
    </DialogContent>
    <DialogActions>
      <Button onClick={onClose}>Cancel</Button>
      <Button onClick={onSubmit} variant="contained">Update</Button>
    </DialogActions>
  </Dialog>
);

export default WPSEditDialog;
