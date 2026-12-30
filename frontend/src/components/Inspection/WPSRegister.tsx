import React, { useEffect, useState } from 'react';
import { 
  Container, Typography, Box, Paper, Grid, TextField, Button, 
  FormControl, InputLabel, Select, MenuItem, Chip, 
  Table, TableHead, TableRow, TableCell, TableBody,
  Tabs, Tab, Stack, Dialog, DialogTitle, DialogContent, DialogActions,
  TableContainer, Alert
} from '@mui/material';
import { Upload } from '@mui/icons-material';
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
      id={`wps-tabpanel-${index}`}
      aria-labelledby={`wps-tab-${index}`}
      {...other}
    >
      {value === index && <Box sx={{ py: 3 }}>{children}</Box>}
    </div>
  );
}

const WPSRegister: React.FC = () => {
  const { selectedProject, isAdmin } = useAuth();
  const isStructureProject = selectedProject?.project_type === 'structure';
  const [form, setForm] = useState<any>({
    wps_no: '', 
    job_trade: 'structure', 
    position: '', 
    process: [], 
    material_group: '', 
    thickness_range: '', 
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

  const positionOptions = (trade: string) => trade === 'pipe'
    ? ['6G', '5F']
    : ['2G', '3G', '4G', '2F', '3F', '6GR'];

  const processOptions = ['GTAW', 'FCAW', 'SAW', 'SMAW', 'FCAW-Oribit.'];

  const jobTradeFilter = tabValue === 1 ? 'structure' : tabValue === 2 ? 'pipe' : undefined;

  useEffect(() => {
    setPage(0);
  }, [selectedProject?.id, tabValue]);

  const {
    data: wpsRows,
    loading,
    error: loadError,
    reload: load,
  } = useAsyncData<any[]>(
    () =>
      selectedProject
        ? ApiService.getWPSRegister(selectedProject.id, {
            skip: page * rowsPerPage,
            limit: rowsPerPage,
            ...(jobTradeFilter ? { job_trade: jobTradeFilter } : {}),
          })
        : Promise.resolve([]),
    [selectedProject?.id, page, rowsPerPage, tabValue],
    { enabled: Boolean(selectedProject), initialData: [] }
  );
  const items = wpsRows ?? [];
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
      const res = await ApiService.uploadWPSRegister(selectedProject.id, file);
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
      process: Array.isArray(form.process) ? (form.process as string[]).join(',') : form.process
    };
    await ApiService.createWPSRegister(selectedProject!.id, payload);
    setForm({ 
      wps_no: '', 
      job_trade: 'structure', 
      position: '', 
      process: [], 
      material_group: '', 
      thickness_range: '', 
      status: 'active' 
    });
    load();
  };

  const openEdit = (item: any) => {
    setEditItem(item);
    setEditForm({
      wps_no: item.wps_no || '',
      job_trade: item.job_trade || 'structure',
      position: item.position || '',
      process: item.process ? item.process.split(',') : [],
      material_group: item.material_group || '',
      thickness_range: item.thickness_range || '',
      status: item.status || 'active'
    });
    setEditOpen(true);
  };

  const submitEdit = async () => {
    if (!editItem) return;
    const payload = {
      ...editForm,
      process: Array.isArray(editForm.process) ? (editForm.process as string[]).join(',') : editForm.process
    };
    await ApiService.updateWPSRegister(selectedProject!.id, editItem.id, payload);
    setEditOpen(false);
    load();
  };

  const getStatusColor = (status: string) => {
    switch (status?.toLowerCase()) {
      case 'active': return 'success';
      case 'inactive': return 'default';
      case 'pending': return 'warning';
      case 'expired': return 'error';
      default: return 'default';
    }
  };

  return (
    <Container maxWidth="xl" sx={{ mt: 4 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 2, mb: 3 }}>
        <Typography variant="h4">{isStructureProject ? 'Structure WPS Register' : 'Pipe WPS Register'}</Typography>
        <Stack direction="row" spacing={2} alignItems="center">
          <Typography variant="subtitle1" color="text.secondary">
            Page {page + 1}: {items.length} WPS
          </Typography>
          {isAdmin() && (
            <Button
              variant="outlined"
              startIcon={<Upload />}
              component="label"
              disabled={uploading || !selectedProject}
              aria-label="Upload WPS CSV or Excel"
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
        <LoadingState label="Loading WPS records…" />
      )}

      {message && (
        <Alert severity={messageSeverity} sx={{ mb: 2 }} onClose={() => setMessage('')}>
          {message}
        </Alert>
      )}

      {isAdmin() && (
        <Paper sx={{ p: 3, mb: 4, bgcolor: 'background.default' }}>
          <Typography variant="h6" gutterBottom sx={{ color: 'primary.main' }}>
            Add New WPS
          </Typography>
          <Grid container spacing={3}>
            <Grid item xs={12} sm={6} md={3}>
              <TextField 
                label="WPS Number" 
                value={form.wps_no} 
                onChange={e => setForm({ ...form, wps_no: e.target.value })} 
                fullWidth 
                size="small"
                placeholder="e.g., WPS-001"
              />
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Job Trade</InputLabel>
                <Select 
                  value={form.job_trade} 
                  label="Job Trade" 
                  onChange={e => {
                    const jt = String(e.target.value);
                    const pos = positionOptions(jt);
                    setForm({ ...form, job_trade: jt, position: pos.includes(form.position) ? form.position : '' });
                  }}
                >
                  <MenuItem value="structure">Structure</MenuItem>
                  <MenuItem value="pipe">Pipe</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Position</InputLabel>
                <Select 
                  value={form.position} 
                  label="Position" 
                  onChange={e => setForm({ ...form, position: String(e.target.value) })}
                >
                  {positionOptions(form.job_trade).map(p => (
                    <MenuItem key={p} value={p}>{p}</MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <FormControl fullWidth size="small">
                <InputLabel>Process</InputLabel>
                <Select 
                  multiple 
                  value={form.process} 
                  label="Process" 
                  onChange={e => setForm({ ...form, process: e.target.value })}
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
              <TextField 
                label="Material Group" 
                value={form.material_group} 
                onChange={e => setForm({ ...form, material_group: e.target.value })} 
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
              <FormControl fullWidth size="small">
                <InputLabel>Status</InputLabel>
                <Select 
                  value={form.status} 
                  label="Status" 
                  onChange={e => setForm({ ...form, status: String(e.target.value) })}
                >
                  <MenuItem value="active">Active</MenuItem>
                  <MenuItem value="inactive">Inactive</MenuItem>
                  <MenuItem value="pending">Pending</MenuItem>
                  <MenuItem value="expired">Expired</MenuItem>
                </Select>
              </FormControl>
            </Grid>
            <Grid item xs={12} sm={6} md={3}>
              <Button 
                variant="contained" 
                onClick={submit} 
                fullWidth 
                sx={{ height: '40px' }}
                disabled={!form.wps_no.trim()}
              >
                Add WPS
              </Button>
            </Grid>
          </Grid>
        </Paper>
      )}

      <Paper sx={{ width: '100%', overflow: 'hidden' }}>
        <Box sx={{ borderBottom: 1, borderColor: 'divider' }}>
          <Tabs value={tabValue} onChange={(e, newValue) => setTabValue(newValue)}>
            <Tab label="All WPS" />
            <Tab label="Structure" />
            <Tab label="Pipe" />
          </Tabs>
        </Box>

        <TabPanel value={tabValue} index={0}>
          {!loading && items.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography variant="h6" color="text.secondary">
                No WPS records found
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                Add your first WPS using the form above
              </Typography>
            </Box>
          ) : (
            <TableContainer sx={{ maxHeight: 600, overflow: 'auto' }}>
              <Table stickyHeader sx={{ tableLayout: 'fixed', minWidth: '100%' }}>
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ width: '12%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>WPS No</strong></TableCell>
                    <TableCell sx={{ width: '10%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Job Trade</strong></TableCell>
                    <TableCell sx={{ width: '9%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Position</strong></TableCell>
                    <TableCell sx={{ width: '24%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Process</strong></TableCell>
                    <TableCell sx={{ width: '11%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Material Group</strong></TableCell>
                    <TableCell sx={{ width: '12%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Thickness Range</strong></TableCell>
                    <TableCell sx={{ width: '8%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Status</strong></TableCell>
                    {isAdmin() && <TableCell sx={{ width: '6%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Actions</strong></TableCell>}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {items.map((item) => (
                    <TableRow key={item.id} hover>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Typography variant="body2" fontWeight="bold">
                          {item.wps_no}
                        </Typography>
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Chip 
                          label={item.job_trade || '-'} 
                          size="small" 
                          color={item.job_trade === 'pipe' ? 'primary' : 'secondary'}
                          variant="outlined"
                        />
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.position || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Stack direction="row" spacing={0.5} flexWrap="wrap">
                          {item.process?.split(',').map((p: string, idx: number) => (
                            <Chip key={idx} label={p.trim()} size="small" variant="outlined" />
                          ))}
                        </Stack>
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.material_group || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.thickness_range || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Chip 
                          label={item.status || 'active'} 
                          size="small" 
                          color={getStatusColor(item.status)}
                          variant="filled"
                        />
                      </TableCell>
                      {isAdmin() && (
                        <TableCell sx={{ padding: '12px 8px' }}>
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
            </TableContainer>
          )}
        </TabPanel>

        <TabPanel value={tabValue} index={1}>
          {items.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography variant="h6" color="text.secondary">
                No Structure WPS records found
              </Typography>
            </Box>
          ) : (
            <TableContainer sx={{ maxHeight: 600, overflow: 'auto' }}>
              <Table stickyHeader sx={{ tableLayout: 'fixed', minWidth: '100%' }}>
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ width: '15%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>WPS No</strong></TableCell>
                    <TableCell sx={{ width: '10%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Position</strong></TableCell>
                    <TableCell sx={{ width: '25%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Process</strong></TableCell>
                    <TableCell sx={{ width: '15%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Material Group</strong></TableCell>
                    <TableCell sx={{ width: '15%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Thickness Range</strong></TableCell>
                    <TableCell sx={{ width: '10%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Status</strong></TableCell>
                    {isAdmin() && <TableCell sx={{ width: '10%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Actions</strong></TableCell>}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {items.map((item) => (
                    <TableRow key={item.id} hover>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Typography variant="body2" fontWeight="bold">
                          {item.wps_no}
                        </Typography>
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.position || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Stack direction="row" spacing={0.5} flexWrap="wrap">
                          {item.process?.split(',').map((p: string, idx: number) => (
                            <Chip key={idx} label={p.trim()} size="small" variant="outlined" />
                          ))}
                        </Stack>
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.material_group || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.thickness_range || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Chip 
                          label={item.status || 'active'} 
                          size="small" 
                          color={getStatusColor(item.status)}
                          variant="filled"
                        />
                      </TableCell>
                      {isAdmin() && (
                        <TableCell sx={{ padding: '12px 8px' }}>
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
            </TableContainer>
          )}
        </TabPanel>

        <TabPanel value={tabValue} index={2}>
          {items.length === 0 ? (
            <Box sx={{ textAlign: 'center', py: 4 }}>
              <Typography variant="h6" color="text.secondary">
                No Pipe WPS records found
              </Typography>
            </Box>
          ) : (
            <TableContainer sx={{ maxHeight: 600, overflow: 'auto' }}>
              <Table stickyHeader sx={{ tableLayout: 'fixed', minWidth: '100%' }}>
                <TableHead>
                  <TableRow>
                    <TableCell sx={{ width: '15%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>WPS No</strong></TableCell>
                    <TableCell sx={{ width: '10%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Job Trade</strong></TableCell>
                    <TableCell sx={{ width: '20%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Process</strong></TableCell>
                    <TableCell sx={{ width: '15%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Material Group</strong></TableCell>
                    <TableCell sx={{ width: '12%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Thickness Range</strong></TableCell>
                    <TableCell sx={{ width: '10%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Status</strong></TableCell>
                    {isAdmin() && <TableCell sx={{ width: '6%', fontWeight: 600, backgroundColor: 'grey.100' }}><strong>Actions</strong></TableCell>}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {items.map((item) => (
                    <TableRow key={item.id} hover>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Typography variant="body2" fontWeight="bold">
                          {item.wps_no}
                        </Typography>
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Chip 
                          label={item.job_trade || '-'} 
                          size="small" 
                          color="primary"
                          variant="outlined"
                        />
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Stack direction="row" spacing={0.5} flexWrap="wrap">
                          {item.process?.split(',').map((p: string, idx: number) => (
                            <Chip key={idx} label={p.trim()} size="small" variant="outlined" />
                          ))}
                        </Stack>
                      </TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.material_group || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>{item.thickness_range || '-'}</TableCell>
                      <TableCell sx={{ padding: '12px 8px' }}>
                        <Chip 
                          label={item.status || 'active'} 
                          size="small" 
                          color={getStatusColor(item.status)}
                          variant="filled"
                        />
                      </TableCell>
                      {isAdmin() && (
                        <TableCell sx={{ padding: '12px 8px' }}>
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
            </TableContainer>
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
                       setEditForm({ ...editForm, job_trade: jt, position: pos.includes(editForm.position) ? editForm.position : '' });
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
                    onChange={e => setEditForm({ ...editForm, position: String(e.target.value) })}
                  >
                    {positionOptions(editForm.job_trade || 'structure').map(p => (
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
                    onChange={e => setEditForm({ ...editForm, process: typeof e.target.value === 'string' ? e.target.value.split(',') : e.target.value })}
                    renderValue={(selected) => (
                      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                        {(Array.isArray(selected) ? selected : []).map((value: any) => (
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
          <Button onClick={() => setEditOpen(false)}>Cancel</Button>
          <Button onClick={submitEdit} variant="contained">
            Update
          </Button>
        </DialogActions>
      </Dialog>
    </Container>
  );
};

export default WPSRegister;