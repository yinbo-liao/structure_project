import React, { useEffect, useState } from 'react';
import {
  Container, Typography, Box, Paper, Grid, TextField, Button,
  FormControl, InputLabel, Select, MenuItem, Chip, Alert,
  Table, TableHead, TableRow, TableCell, TableBody,
  Tabs, Tab, Stack, Dialog, DialogTitle, DialogContent, DialogActions
} from '@mui/material';
import Upload from '@mui/icons-material/Upload';
import { useAuth } from '../../contexts/AuthContext';
import { ErrorState, LoadingState } from '../Common/AsyncState';
import ServerPager from '../Common/ServerPager';
import { useAsyncData } from '../../hooks/useAsyncData';
import ApiService from '../../services/api';

interface TabPanelProps {
  children?: React.ReactNode;
  index: number;
  value: number;
}

function TabPanel(props: TabPanelProps) {
  const { children, value, index, ...other } = props;
  return (
    <div
      role="tabpanel"
      hidden={value !== index}
      id={`welder-tabpanel-${index}`}
      aria-labelledby={`welder-tab-${index}`}
      {...other}
    >
      {value === index && <Box sx={{ py: 3 }}>{children}</Box>}
    </div>
  );
}

const WelderRegister: React.FC = () => {
  const { selectedProject, isAdmin } = useAuth();
  const isStructureProject = selectedProject?.project_type === 'structure';
  const [form, setForm] = useState<any>({
    welder_no: '', 
    welder_name: '', 
    qualification: '', 
    qualified_material: '', 
    thickness_range: '', 
    weld_process: [], 
    qualified_position: '', 
    production_test_date: '', 
    validity: '', 
    status: 'active' 
  });
  const [tabValue, setTabValue] = useState(0);
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(50);
  const [editOpen, setEditOpen] = useState(false);
  const [editItem, setEditItem] = useState<any>(null);
  const [editForm, setEditForm] = useState<any>({});
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState('');
  const [messageSeverity, setMessageSeverity] = useState<'success' | 'warning' | 'error'>('success');

  const processOptions = ['GTAW', 'FCAW', 'SAW', 'SMAW', 'FCAW-Oribit.'];
  const positionOptions = ['2G', '3G', '4G', '2F', '3F', '6GR', '6G', '5F'];

  const formatDDMMYY = (date: Date) => {
    const dd = String(date.getDate()).padStart(2, '0');
    const mm = String(date.getMonth() + 1).padStart(2, '0');
    const yy = String(date.getFullYear()).slice(-2);
    return `${dd}/${mm}/${yy}`;
  };

  const computeValidityFrom = (dateISO?: string) => {
    try {
      const base = dateISO ? new Date(dateISO) : new Date();
      const sixMonths = new Date(base.getTime());
      sixMonths.setMonth(sixMonths.getMonth() + 6);
      return formatDDMMYY(sixMonths);
    } catch {
      return '';
    }
  };

  const tabFilters = tabValue === 1
    ? { status: 'active' }
    : tabValue === 2
      ? { qualification: 'pipe' }
      : tabValue === 3
        ? { qualification: 'structure' }
        : {};

  useEffect(() => {
    setPage(0);
  }, [selectedProject?.id, tabValue]);

  const {
    data: welderRows,
    loading,
    error: loadError,
    reload: load,
  } = useAsyncData<any[]>(
    () =>
      selectedProject
        ? ApiService.getWelderRegister(selectedProject.id, {
            skip: page * rowsPerPage,
            limit: rowsPerPage,
            ...tabFilters,
          })
        : Promise.resolve([]),
    [selectedProject?.id, page, rowsPerPage, tabValue],
    { enabled: Boolean(selectedProject), initialData: [] }
  );
  const items = welderRows ?? [];
  const hasNextPage = items.length === rowsPerPage;

  const getErrorMessage = (error: any, fallback: string) => {
    const detail = error?.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) return detail.map((d: any) => d?.msg || JSON.stringify(d)).join('; ');
    return error?.message || fallback;
  };

  const handleUpload = async (file: File) => {
    if (!selectedProject) return;
    try {
      setUploading(true);
      const res = await ApiService.uploadWelderRegister(selectedProject.id, file);
      const created = res?.created || 0;
      const updated = res?.updated || 0;
      const errors = Array.isArray(res?.errors) ? res.errors : [];
      if (errors.length > 0) {
        setMessage(`Processed: created ${created}, updated ${updated} • errors ${errors.length} (e.g., ${errors.slice(0, 3).join(' | ')})`);
        setMessageSeverity('warning');
      } else {
        setMessage(`Processed: created ${created}, updated ${updated}`);
        setMessageSeverity('success');
      }
      await load();
    } catch (err: any) {
      setMessage(getErrorMessage(err, 'Upload failed'));
      setMessageSeverity('error');
    } finally {
      setUploading(false);
    }
  };

  const submit = async () => {
    if (!selectedProject) return;
    const payload = {
      ...form,
      project_id: selectedProject.id,
      validity: computeValidityFrom(form.production_test_date),
      weld_process: Array.isArray(form.weld_process) ? (form.weld_process as string[]).join(',') : form.weld_process
    };
    try {
      await ApiService.createWelderRegister(selectedProject!.id, payload);
      setMessage('Welder registered successfully');
      setMessageSeverity('success');
      setForm({
        welder_no: '',
        welder_name: '',
        qualification: '',
        qualified_material: '',
        thickness_range: '',
        weld_process: [],
        qualified_position: '',
        production_test_date: '',
        validity: '',
        status: 'active'
      });
      await load();
    } catch (err: any) {
      setMessage(getErrorMessage(err, 'Failed to register welder'));
      setMessageSeverity('error');
    }
  };

  const openEdit = (item: any) => {
    setEditItem(item);
    setEditForm({
      welder_no: item.welder_no || '',
      welder_name: item.welder_name || '',
      qualification: item.qualification || '',
      qualified_material: item.qualified_material || '',
      thickness_range: item.thickness_range || '',
      weld_process: item.weld_process ? item.weld_process.split(',') : [],
      qualified_position: item.qualified_position || '',
      production_test_date: item.production_test_date || '',
      validity: item.validity || '',
      status: item.status || 'active'
    });
    setEditOpen(true);
  };

  const submitEdit = async () => {
    if (!editItem) return;
    const payload = {
      ...editForm,
      weld_process: Array.isArray(editForm.weld_process) ? (editForm.weld_process as string[]).join(',') : editForm.weld_process
    };
    try {
      await ApiService.updateWelderRegister(selectedProject!.id, editItem.id, payload);
      setEditOpen(false);
      setMessage('Welder updated successfully');
      setMessageSeverity('success');
      await load();
    } catch (err: any) {
      setMessage(getErrorMessage(err, 'Failed to update welder'));
      setMessageSeverity('error');
    }
  };

  const getStatusColor = (status: string) => {
    switch (status?.toLowerCase()) {
      case 'active': return 'success';
      case 'invalid': return 'error';
      case 'expired': return 'warning';
      default: return 'default';
    }
  };

  const getQualificationColor = (qualification: string) => {
    switch (qualification?.toLowerCase()) {
      case 'pipe': return 'primary';
      case 'structure': return 'secondary';
      default: return 'default';
    }
  };

  // Duplicate check keyed on welder no + process + position (same rule as the backend).
  const normalizeKeyPart = (value: any) => {
    const raw = Array.isArray(value) ? value.join(',') : value;
    return String(raw ?? '').replace(/\s+/g, ' ').trim().toLowerCase();
  };
  const formProcessKey = Array.isArray(form.weld_process) ? (form.weld_process as string[]).join(',') : form.weld_process;
  const duplicateItem = form.welder_no.trim()
    ? items.find(item =>
        normalizeKeyPart(item.welder_no) === normalizeKeyPart(form.welder_no) &&
        normalizeKeyPart(item.weld_process) === normalizeKeyPart(formProcessKey) &&
        normalizeKeyPart(item.qualified_position) === normalizeKeyPart(form.qualified_position)
      )
    : undefined;

  return (
    <Container maxWidth="xl" sx={{ mt: 4 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Typography variant="h4">{isStructureProject ? 'Structure Welder Register' : 'Pipe Welder Register'}</Typography>
        <Stack direction="row" spacing={2} alignItems="center">
          <Typography variant="subtitle1" color="text.secondary">
            Page {page + 1}: {items.length} Welders
          </Typography>
          {isAdmin() && (
            <Button
              variant="outlined"
              startIcon={<Upload />}
              component="label"
              disabled={uploading || !selectedProject}
              aria-label="Upload welder CSV or Excel"
            >
              {uploading ? 'Uploading…' : 'Upload CSV/XLSX'}
              <input
                hidden
                type="file"
                accept=".csv,.xlsx,.xls"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  if (file) await handleUpload(file);
                  e.target.value = '';
                }}
              />
            </Button>
          )}
        </Stack>
      </Box>

      {loadError && <ErrorState message={loadError} onRetry={load} />}
      {loading && items.length === 0 && (
        <LoadingState label="Loading welder records…" />
      )}

      {message && (
        <Alert severity={messageSeverity} sx={{ mb: 2 }} onClose={() => setMessage('')}>
          {message}
        </Alert>
      )}

      {isAdmin() && (
        <Paper sx={{ p: 3, mb: 4, bgcolor: 'background.default' }}>
          <Typography variant="h6" gutterBottom sx={{ color: 'primary.main' }}>
            Register New Welder
          </Typography>
          {duplicateItem && (
            <Alert severity="warning" sx={{ mb: 2 }} aria-label="Duplicate welder record">
              Duplicate record: Welder No &quot;{duplicateItem.welder_no}&quot; with Process
              &quot;{duplicateItem.weld_process || '-'}&quot; and Position
              &quot;{duplicateItem.qualified_position || '-'}&quot; already exists. Change the
              process or position to register another qualification.
            </Alert>
          )}
          <Grid container spacing={3}>
            <Grid item xs={12} sm={6} md={3}>
              <TextField 
                label="Welder Number" 
                value={form.welder_no} 
                onChange={e => setForm({ ...form, welder_no: e.target.value })} 
                fullWidth 
                size="small"
                placeholder="e.g., WLD-001"
              />
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <TextField 
                label="Welder Name" 
                value={form.welder_name} 
                onChange={e => setForm({ ...form, welder_name: e.target.value })} 
                fullWidth 
                size="small"
                placeholder="Full name"
              />
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Qualification</InputLabel>
                <Select 
                  value={form.qualification} 
                  label="Qualification" 
                  onChange={e => setForm({ ...form, qualification: String(e.target.value) })}
                >
                  <MenuItem value="PIPE">PIPE</MenuItem>
                  <MenuItem value="Structure">Structure</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <TextField 
                label="Qualified Material" 
                value={form.qualified_material} 
                onChange={e => setForm({ ...form, qualified_material: e.target.value })} 
                fullWidth 
                size="small"
                placeholder="e.g., CS, SS"
              />
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <TextField 
                label="Thickness Range" 
                value={form.thickness_range} 
                onChange={e => setForm({ ...form, thickness_range: e.target.value })} 
                fullWidth 
                size="small"
                placeholder="e.g., 3-25mm"
              />
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <TextField 
                label="Production Test Date" 
                type="date" 
                value={form.production_test_date} 
                onChange={e => setForm({ ...form, production_test_date: e.target.value })} 
                fullWidth 
                size="small"
                InputLabelProps={{ shrink: true }}
              />
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Weld Process</InputLabel>
                <Select 
                  multiple 
                  value={form.weld_process} 
                  label="Weld Process" 
                  onChange={e => setForm({ ...form, weld_process: e.target.value })}
                  renderValue={(selected) => (
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                      {(selected as string[]).map((value) => (
                        <Chip key={value} label={value} size="small" />
                      ))}
                    </Box>
                  )}
                >
                  {processOptions.map(p => (
                    <MenuItem key={p} value={p}>{p}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Qualified Position</InputLabel>
                <Select 
                  value={form.qualified_position} 
                  label="Qualified Position" 
                  onChange={e => setForm({ ...form, qualified_position: String(e.target.value) })}
                >
                  {positionOptions.map(p => (
                    <MenuItem key={p} value={p}>{p}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <TextField 
                label="Validity (dd/mm/yy)" 
                value={computeValidityFrom(form.production_test_date)} 
                fullWidth 
                size="small"
                disabled
                placeholder="Auto-calculated"
              />
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Status</InputLabel>
                <Select 
                  value={form.status} 
                  label="Status" 
                  onChange={e => setForm({ ...form, status: String(e.target.value) })}
                >
                  <MenuItem value="active">Active</MenuItem>
                  <MenuItem value="invalid">Invalid</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <Button 
                variant="contained" 
                onClick={submit} 
                fullWidth 
                sx={{ height: '40px' }}
                disabled={!form.welder_no.trim() || !form.welder_name.trim() || !!duplicateItem}
              >
                Register Welder
              </Button>
            </Grid>
          </Grid>
        </Paper>
      )}

      <Paper sx={{ width: '100%' }}>
        <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
          <Tabs value={tabValue} onChange={(e, newValue) => setTabValue(newValue)}>
            <Tab label="All Welders" />
            <Tab label="Active" />
            <Tab label="Pipe" />
            <Tab label="Structure" />
          </Tabs>
        </Box>

        <TabPanel value={tabValue} index={0}>
          {!loading && items.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography variant="h6" color="text.secondary">
                No welder records found
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                Register your first welder using the form above
              </Typography>
            </Box>
          ) : (
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell><strong>Welder No</strong></TableCell>
                  <TableCell><strong>Name</strong></TableCell>
                  <TableCell><strong>Qualification</strong></TableCell>
                  <TableCell><strong>Material</strong></TableCell>
                  <TableCell><strong>Thickness Range</strong></TableCell>
                  <TableCell><strong>Process</strong></TableCell>
                  <TableCell><strong>Position</strong></TableCell>
                  <TableCell><strong>Validity</strong></TableCell>
                  <TableCell><strong>Status</strong></TableCell>
                  {isAdmin() && <TableCell><strong>Actions</strong></TableCell>}
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((item) => (
                  <TableRow key={item.id} hover>
                    <TableCell>
                      <Typography variant="body2" fontWeight="bold">
                        {item.welder_no}
                      </Typography>
                    </TableCell>
                    <TableCell>{item.welder_name || '-'}</TableCell>
                    <TableCell>
                      <Chip 
                        label={item.qualification || '-'} 
                        size="small" 
                        color={getQualificationColor(item.qualification)}
                        variant="outlined"
                      />
                    </TableCell>
                    <TableCell>{item.qualified_material || '-'}</TableCell>
                    <TableCell>{item.thickness_range || '-'}</TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={0.5} flexWrap="wrap">
                        {item.weld_process?.split(',').map((p: string, idx: number) => (
                          <Chip key={idx} label={p.trim()} size="small" variant="outlined" />
                        ))}
                      </Stack>
                    </TableCell>
                    <TableCell>{item.qualified_position || '-'}</TableCell>
                    <TableCell>
                      <Typography 
                        variant="body2" 
                        color={item.status === 'invalid' ? 'error.main' : 'text.primary'}
                        fontWeight={item.status === 'active' ? 'bold' : 'normal'}
                      >
                        {item.validity || '-'}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Chip 
                        label={item.status || 'active'} 
                        size="small" 
                        color={getStatusColor(item.status)}
                        variant="filled"
                      />
                    </TableCell>
                    {isAdmin() && (
                      <TableCell>
                        <Button 
                          variant="outlined" 
                          size="small" 
                          onClick={() => openEdit(item)}
                        >
                          Edit
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabPanel>

        <TabPanel value={tabValue} index={1}>
          {items.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography variant="h6" color="text.secondary">
                No active welders found
              </Typography>
            </Box>
          ) : (
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell><strong>Welder No</strong></TableCell>
                  <TableCell><strong>Name</strong></TableCell>
                  <TableCell><strong>Qualification</strong></TableCell>
                  <TableCell><strong>Material</strong></TableCell>
                  <TableCell><strong>Thickness Range</strong></TableCell>
                  <TableCell><strong>Process</strong></TableCell>
                  <TableCell><strong>Position</strong></TableCell>
                  <TableCell><strong>Validity</strong></TableCell>
                  {isAdmin() && <TableCell><strong>Actions</strong></TableCell>}
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((item) => (
                  <TableRow key={item.id} hover>
                    <TableCell>
                      <Typography variant="body2" fontWeight="bold">
                        {item.welder_no}
                      </Typography>
                    </TableCell>
                    <TableCell>{item.welder_name || '-'}</TableCell>
                    <TableCell>
                      <Chip 
                        label={item.qualification || '-'} 
                        size="small" 
                        color={getQualificationColor(item.qualification)}
                        variant="outlined"
                      />
                    </TableCell>
                    <TableCell>{item.qualified_material || '-'}</TableCell>
                    <TableCell>{item.thickness_range || '-'}</TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={0.5} flexWrap="wrap">
                        {item.weld_process?.split(',').map((p: string, idx: number) => (
                          <Chip key={idx} label={p.trim()} size="small" variant="outlined" />
                        ))}
                      </Stack>
                    </TableCell>
                    <TableCell>{item.qualified_position || '-'}</TableCell>
                    <TableCell>
                      <Typography variant="body2" fontWeight="bold" color="success.main">
                        {item.validity || '-'}
                      </Typography>
                    </TableCell>
                    {isAdmin() && (
                      <TableCell>
                        <Button 
                          variant="outlined" 
                          size="small" 
                          onClick={() => openEdit(item)}
                        >
                          Edit
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabPanel>

        <TabPanel value={tabValue} index={2}>
          {items.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography variant="h6" color="text.secondary">
                No pipe welders found
              </Typography>
            </Box>
          ) : (
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell><strong>Welder No</strong></TableCell>
                  <TableCell><strong>Name</strong></TableCell>
                  <TableCell><strong>Material</strong></TableCell>
                  <TableCell><strong>Thickness Range</strong></TableCell>
                  <TableCell><strong>Process</strong></TableCell>
                  <TableCell><strong>Position</strong></TableCell>
                  <TableCell><strong>Validity</strong></TableCell>
                  <TableCell><strong>Status</strong></TableCell>
                  {isAdmin() && <TableCell><strong>Actions</strong></TableCell>}
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((item) => (
                  <TableRow key={item.id} hover>
                    <TableCell>
                      <Typography variant="body2" fontWeight="bold">
                        {item.welder_no}
                      </Typography>
                    </TableCell>
                    <TableCell>{item.welder_name || '-'}</TableCell>
                    <TableCell>{item.qualified_material || '-'}</TableCell>
                    <TableCell>{item.thickness_range || '-'}</TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={0.5} flexWrap="wrap">
                        {item.weld_process?.split(',').map((p: string, idx: number) => (
                          <Chip key={idx} label={p.trim()} size="small" variant="outlined" />
                        ))}
                      </Stack>
                    </TableCell>
                    <TableCell>{item.qualified_position || '-'}</TableCell>
                    <TableCell>
                      <Typography 
                        variant="body2" 
                        color={item.status === 'invalid' ? 'error.main' : 'text.primary'}
                        fontWeight={item.status === 'active' ? 'bold' : 'normal'}
                      >
                        {item.validity || '-'}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Chip 
                        label={item.status || 'active'} 
                        size="small" 
                        color={getStatusColor(item.status)}
                        variant="filled"
                      />
                    </TableCell>
                    {isAdmin() && (
                      <TableCell>
                        <Button 
                          variant="outlined" 
                          size="small" 
                          onClick={() => openEdit(item)}
                        >
                          Edit
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabPanel>

        <TabPanel value={tabValue} index={3}>
          {items.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography variant="h6" color="text.secondary">
                No structure welders found
              </Typography>
            </Box>
          ) : (
            <Table>
              <TableHead>
                <TableRow>
                  <TableCell><strong>Welder No</strong></TableCell>
                  <TableCell><strong>Name</strong></TableCell>
                  <TableCell><strong>Material</strong></TableCell>
                  <TableCell><strong>Thickness Range</strong></TableCell>
                  <TableCell><strong>Process</strong></TableCell>
                  <TableCell><strong>Position</strong></TableCell>
                  <TableCell><strong>Validity</strong></TableCell>
                  <TableCell><strong>Status</strong></TableCell>
                  {isAdmin() && <TableCell><strong>Actions</strong></TableCell>}
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((item) => (
                  <TableRow key={item.id} hover>
                    <TableCell>
                      <Typography variant="body2" fontWeight="bold">
                        {item.welder_no}
                      </Typography>
                    </TableCell>
                    <TableCell>{item.welder_name || '-'}</TableCell>
                    <TableCell>{item.qualified_material || '-'}</TableCell>
                    <TableCell>{item.thickness_range || '-'}</TableCell>
                    <TableCell>
                      <Stack direction="row" spacing={0.5} flexWrap="wrap">
                        {item.weld_process?.split(',').map((p: string, idx: number) => (
                          <Chip key={idx} label={p.trim()} size="small" variant="outlined" />
                        ))}
                      </Stack>
                    </TableCell>
                    <TableCell>{item.qualified_position || '-'}</TableCell>
                    <TableCell>
                      <Typography 
                        variant="body2" 
                        color={item.status === 'invalid' ? 'error.main' : 'text.primary'}
                        fontWeight={item.status === 'active' ? 'bold' : 'normal'}
                      >
                        {item.validity || '-'}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <Chip 
                        label={item.status || 'active'} 
                        size="small" 
                        color={getStatusColor(item.status)}
                        variant="filled"
                      />
                    </TableCell>
                    {isAdmin() && (
                      <TableCell>
                        <Button 
                          variant="outlined" 
                          size="small" 
                          onClick={() => openEdit(item)}
                        >
                          Edit
                        </Button>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </TabPanel>

        <ServerPager
          page={page}
          rowsPerPage={rowsPerPage}
          hasNext={hasNextPage}
          onPageChange={setPage}
          onRowsPerPageChange={(nextRowsPerPage) => {
            setRowsPerPage(nextRowsPerPage);
            setPage(0);
          }}
        />
      </Paper>

      {/* Edit Dialog */}
      <Dialog open={editOpen} onClose={() => setEditOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>Edit Welder</DialogTitle>
        <DialogContent>
          <Grid container spacing={2} sx={{ mt: 1 }}>
            <Grid item xs={12} sm={6}>
              <TextField 
                label="Welder Number" 
                value={editForm.welder_no} 
                onChange={e => setEditForm({ ...editForm, welder_no: e.target.value })} 
                fullWidth 
                size="small"
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField 
                label="Welder Name" 
                value={editForm.welder_name} 
                onChange={e => setEditForm({ ...editForm, welder_name: e.target.value })} 
                fullWidth 
                size="small"
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <FormControl fullWidth size="small">
                <InputLabel>Qualification</InputLabel>
                <Select 
                  value={editForm.qualification} 
                  label="Qualification" 
                  onChange={e => setEditForm({ ...editForm, qualification: String(e.target.value) })}
                >
                  <MenuItem value="PIPE">PIPE</MenuItem>
                  <MenuItem value="Structure">Structure</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField 
                label="Qualified Material" 
                value={editForm.qualified_material} 
                onChange={e => setEditForm({ ...editForm, qualified_material: e.target.value })} 
                fullWidth 
                size="small"
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField 
                label="Thickness Range" 
                value={editForm.thickness_range} 
                onChange={e => setEditForm({ ...editForm, thickness_range: e.target.value })} 
                fullWidth 
                size="small"
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField 
                label="Production Test Date" 
                type="date" 
                value={editForm.production_test_date} 
                onChange={e => setEditForm({ ...editForm, production_test_date: e.target.value })} 
                fullWidth 
                size="small"
                InputLabelProps={{ shrink: true }}
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <FormControl fullWidth size="small">
                <InputLabel>Weld Process</InputLabel>
                <Select 
                  multiple 
                  value={editForm.weld_process} 
                  label="Weld Process" 
                  onChange={e => setEditForm({ ...editForm, weld_process: e.target.value })}
                  renderValue={(selected) => (
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                      {(selected as string[]).map((value) => (
                        <Chip key={value} label={value} size="small" />
                      ))}
                    </Box>
                  )}
                >
                  {processOptions.map(p => (
                    <MenuItem key={p} value={p}>{p}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6}>
              <FormControl fullWidth size="small">
                <InputLabel>Qualified Position</InputLabel>
                <Select 
                  value={editForm.qualified_position} 
                  label="Qualified Position" 
                  onChange={e => setEditForm({ ...editForm, qualified_position: String(e.target.value) })}
                >
                  {positionOptions.map(p => (
                    <MenuItem key={p} value={p}>{p}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField 
                label="Validity (dd/mm/yy)" 
                value={editForm.validity} 
                fullWidth 
                size="small"
                disabled
                placeholder="Auto-calculated"
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <FormControl fullWidth size="small">
                <InputLabel>Status</InputLabel>
                <Select 
                  value={editForm.status} 
                  label="Status" 
                  onChange={e => setEditForm({ ...editForm, status: String(e.target.value) })}
                >
                  <MenuItem value="active">Active</MenuItem>
                  <MenuItem value="invalid">Invalid</MenuItem>
                </Select>
              </FormControl>
            </Grid>
          </Grid>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setEditOpen(false)}>Cancel</Button>
          <Button onClick={submitEdit} variant="contained">Save Changes</Button>
        </DialogActions>
      </Dialog>
    </Container>
  );
};

export default WelderRegister;
