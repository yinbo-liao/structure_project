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

interface WelderEditDialogProps {
  open: boolean;
  editForm: any;
  setEditForm: (next: any) => void;
  processOptions: string[];
  positionOptions: string[];
  onClose: () => void;
  onSubmit: () => void;
}

/** Focused edit dialog extracted from WelderRegister (UX-001). */
const WelderEditDialog: React.FC<WelderEditDialogProps> = ({
  open,
  editForm,
  setEditForm,
  processOptions,
  positionOptions,
  onClose,
  onSubmit,
}) => (
  <Dialog open={open} onClose={onClose} maxWidth="md" fullWidth>
    <DialogTitle>Edit Welder</DialogTitle>
    <DialogContent>
      <Grid container spacing={2} sx={{ mt: 1 }}>
        <Grid item xs={12} sm={6}>
          <TextField
            label="Welder Number" value={editForm.welder_no}
            onChange={(e) => setEditForm({ ...editForm, welder_no: e.target.value })}
            fullWidth size="small"
          />
        </Grid>
        <Grid item xs={12} sm={6}>
          <TextField
            label="Welder Name" value={editForm.welder_name}
            onChange={(e) => setEditForm({ ...editForm, welder_name: e.target.value })}
            fullWidth size="small"
          />
        </Grid>
        <Grid item xs={12} sm={6}>
          <FormControl fullWidth size="small">
            <InputLabel>Qualification</InputLabel>
            <Select
              value={editForm.qualification} label="Qualification"
              onChange={(e) => setEditForm({ ...editForm, qualification: String(e.target.value) })}
            >
              <MenuItem value="PIPE">PIPE</MenuItem>
              <MenuItem value="Structure">Structure</MenuItem>
            </Select>
          </FormControl>
        </Grid>
        <Grid item xs={12} sm={6}>
          <TextField
            label="Qualified Material" value={editForm.qualified_material}
            onChange={(e) => setEditForm({ ...editForm, qualified_material: e.target.value })}
            fullWidth size="small"
          />
        </Grid>
        <Grid item xs={12} sm={6}>
          <TextField
            label="Thickness Range" value={editForm.thickness_range}
            onChange={(e) => setEditForm({ ...editForm, thickness_range: e.target.value })}
            fullWidth size="small"
          />
        </Grid>
        <Grid item xs={12} sm={6}>
          <TextField
            label="Production Test Date" type="date" value={editForm.production_test_date}
            onChange={(e) => setEditForm({ ...editForm, production_test_date: e.target.value })}
            fullWidth size="small" InputLabelProps={{ shrink: true }}
          />
        </Grid>
        <Grid item xs={12} sm={6}>
          <FormControl fullWidth size="small">
            <InputLabel>Weld Process</InputLabel>
            <Select
              multiple value={editForm.weld_process} label="Weld Process"
              onChange={(e) => setEditForm({ ...editForm, weld_process: e.target.value })}
              renderValue={(selected) => (
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                  {(selected as string[]).map((value) => (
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
          <FormControl fullWidth size="small">
            <InputLabel>Qualified Position</InputLabel>
            <Select
              value={editForm.qualified_position} label="Qualified Position"
              onChange={(e) => setEditForm({ ...editForm, qualified_position: String(e.target.value) })}
            >
              {positionOptions.map((p) => (
                <MenuItem key={p} value={p}>{p}</MenuItem>
              ))}
            </Select>
          </FormControl>
        </Grid>
        <Grid item xs={12} sm={6}>
          <TextField
            label="Validity (dd/mm/yy)" value={editForm.validity}
            fullWidth size="small" disabled placeholder="Auto-calculated"
          />
        </Grid>
        <Grid item xs={12} sm={6}>
          <FormControl fullWidth size="small">
            <InputLabel>Status</InputLabel>
            <Select
              value={editForm.status} label="Status"
              onChange={(e) => setEditForm({ ...editForm, status: String(e.target.value) })}
            >
              <MenuItem value="active">Active</MenuItem>
              <MenuItem value="invalid">Invalid</MenuItem>
            </Select>
          </FormControl>
        </Grid>
      </Grid>
    </DialogContent>
    <DialogActions>
      <Button onClick={onClose}>Cancel</Button>
      <Button onClick={onSubmit} variant="contained">Save Changes</Button>
    </DialogActions>
  </Dialog>
);

export default WelderEditDialog;
