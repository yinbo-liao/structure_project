import React, { useEffect, useState } from 'react';
import {
  Container,
  Paper,
  Typography,
  Button,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  Grid,
  Box,
  Alert,
  Chip,
  FormControl,
  InputLabel,
  Select,
  MenuItem
} from '@mui/material';
import { Add, Refresh, Search, Clear, Download } from '@mui/icons-material';
import { useAuth } from '../../contexts/AuthContext';
import EditableTable, { Column } from '../Common/EditableTable';
import { EmptyState, ErrorState, ReadOnlyBanner } from '../Common/AsyncState';
import UploadPreviewDialog from '../Common/UploadPreviewDialog';
import { useAsyncData } from '../../hooks/useAsyncData';
import { useDebouncedValue } from '../../hooks/useDebouncedValue';
import ApiService, { getApiErrorMessage, UploadPreviewResult } from '../../services/api';
import { MaterialRegister as MaterialRegisterType } from '../../types';

type ExportColumn = { key: keyof MaterialRegisterType; label: string; format?: (value: any) => string };

const EXPORT_COLUMNS: ExportColumn[] = [
  { key: 'block_no', label: 'Block no' },
  { key: 'drawing_no', label: 'Drawing No' },
  { key: 'piece_mark_no', label: 'Piece Mark No' },
  { key: 'material_type', label: 'Material Type' },
  { key: 'grade', label: 'Grade' },
  { key: 'thickness', label: 'Thickness' },
  { key: 'structure_spec', label: 'Spec' },
  { key: 'heat_no', label: 'Heat No' },
  { key: 'material_report_no', label: 'Material Report No' },
  { key: 'structure_category', label: 'Structure Category' },
  {
    key: 'inspection_status',
    label: 'Status',
    format: (value: any) => {
      if (value === 'pending') return 'Pending';
      if (value === 'accepted' || value === 'inspected') return 'Accepted';
      if (value === 'rejected') return 'Rejected';
      return value || '';
    },
  },
  {
    key: 'created_at',
    label: 'Created',
    format: (value: any) => (value ? String(value).slice(0, 10) : ''),
  },
];

const csvCell = (value: any) => `"${String(value ?? '').replace(/"/g, '""')}"`;

const MaterialRegister: React.FC = () => {
  const searchParams = new URLSearchParams(window.location.search);
  const { selectedProject, canEdit, canDelete } = useAuth();
  const [exporting, setExporting] = useState(false);
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState('');
  const [messageSeverity, setMessageSeverity] = useState<'success' | 'warning' | 'error'>('success');
  const [uploading, setUploading] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [preview, setPreview] = useState<UploadPreviewResult | null>(null);
  const [previewFile, setPreviewFile] = useState<File | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  // Search states
  const [searchPieceMarkNo, setSearchPieceMarkNo] = useState(searchParams.get('piece_mark_no') || '');
  const [searchMaterialType, setSearchMaterialType] = useState(searchParams.get('material_type') || '');
  const [searchHeatNo, setSearchHeatNo] = useState(searchParams.get('heat_no') || '');
  const [searchStatus, setSearchStatus] = useState(searchParams.get('inspection_status') || '');
  const [page, setPage] = useState(0);
  const [rowsPerPage, setRowsPerPage] = useState(50);

  const debouncedFilters = useDebouncedValue({
    piece_mark_no: searchPieceMarkNo.trim(),
    material_type: searchMaterialType.trim(),
    heat_no: searchHeatNo.trim(),
    inspection_status: searchStatus,
  }, 300);

  type NewMaterial = Omit<MaterialRegisterType, 'id' | 'project_id' | 'created_at'>;
  const [formData, setFormData] = useState<NewMaterial>({
    piece_mark_no: '',
    material_type: '',
    grade: '',
    thickness: '',
    heat_no: '',
    block_no: '',
    drawing_no: '',
    structure_category: '',
    drawing_rev: '',
    material_report_no: '',
    inspection_status: 'pending'
  });

  const filterOptions = {
    ...(debouncedFilters.piece_mark_no ? { piece_mark_no: debouncedFilters.piece_mark_no } : {}),
    ...(debouncedFilters.material_type ? { material_type: debouncedFilters.material_type } : {}),
    ...(debouncedFilters.heat_no ? { heat_no: debouncedFilters.heat_no } : {}),
    ...(debouncedFilters.inspection_status ? { inspection_status: debouncedFilters.inspection_status } : {}),
  };

  useEffect(() => {
    setPage(0);
  }, [
    selectedProject?.id,
    debouncedFilters.piece_mark_no,
    debouncedFilters.material_type,
    debouncedFilters.heat_no,
    debouncedFilters.inspection_status,
  ]);

  const {
    data: materialRows,
    loading,
    error: loadError,
    reload: fetchMaterials,
  } = useAsyncData<MaterialRegisterType[]>(
    () =>
      selectedProject
        ? ApiService.getMaterialRegister(selectedProject.id, {
            skip: page * rowsPerPage,
            limit: rowsPerPage,
            ...filterOptions,
          })
        : Promise.resolve([]),
    [
      selectedProject?.id,
      page,
      rowsPerPage,
      debouncedFilters.piece_mark_no,
      debouncedFilters.material_type,
      debouncedFilters.heat_no,
      debouncedFilters.inspection_status,
    ],
    { enabled: Boolean(selectedProject), initialData: [] }
  );
  const materials = materialRows ?? [];
  const hasNextPage = materials.length === rowsPerPage;

  // Download every material record for the project (the list endpoint caps at
  // 100 per call, so page through until a short page comes back).
  const handleExportRecords = async () => {
    if (!selectedProject) return;

    try {
      setExporting(true);
      const pageSize = 1000;
      const allRecords: MaterialRegisterType[] = [];
      let skip = 0;

      while (true) {
        const pageRows = await ApiService.getMaterialRegister(selectedProject.id, {
          skip,
          limit: pageSize,
          ...filterOptions,
        });
        allRecords.push(...pageRows);
        if (pageRows.length < pageSize) break;
        skip += pageSize;
      }

      if (allRecords.length === 0) {
        setMessage('No material records to export');
        setMessageSeverity('warning');
        return;
      }

      const header = EXPORT_COLUMNS.map((column) => csvCell(column.label)).join(',');
      const rows = allRecords.map((record) =>
        EXPORT_COLUMNS.map((column) => {
          const raw = record[column.key];
          return csvCell(column.format ? column.format(raw) : raw);
        }).join(',')
      );
      // BOM keeps Excel from mangling non-ASCII characters.
      const csvContent = '\uFEFF' + [header, ...rows].join('\r\n');

      const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${selectedProject.code || 'structure'}_material_register.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);

      setMessage(`Downloaded ${allRecords.length} material records`);
      setMessageSeverity('success');
    } catch (error: any) {
      setMessage(getErrorMessage(error, 'Failed to download material records'));
      setMessageSeverity('error');
    } finally {
      setExporting(false);
    }
  };

  // Filtering/pagination are executed by the API; the current page already matches.
  const filteredMaterials = materials;

  const clearSearch = () => {
    setSearchPieceMarkNo('');
    setSearchMaterialType('');
    setSearchHeatNo('');
    setSearchStatus('');
  };

  const getErrorMessage = (error: any, fallback: string) => {
    if (!error || !error.response) return fallback;
    
    const detail = error.response.data?.detail;
    
    // If it's a simple string
    if (typeof detail === 'string') return detail;
    
    // If it's an array of validation errors
    if (Array.isArray(detail)) {
      return detail.map(err => err.msg || JSON.stringify(err)).join('; ');
    }
    
    // If it's an object with a message
    if (detail && typeof detail === 'object' && detail.msg) {
      return detail.msg;
    }
    
    // Fallback to stringifying the entire object
    try {
      return JSON.stringify(detail) || fallback;
    } catch {
      return fallback;
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedProject) return;

    try {
      await ApiService.createMaterialRegister(selectedProject!.id, {
        ...formData,
        project_id: selectedProject.id
      });
      setOpen(false);
      setFormData({
        piece_mark_no: '',
        material_type: '',
        grade: '',
        thickness: '',
        heat_no: '',
        block_no: '',
        drawing_no: '',
        structure_category: '',
        drawing_rev: '',
        material_report_no: '',
        inspection_status: 'pending'
      });
      fetchMaterials();
      setMessage('Material record created successfully');
      setMessageSeverity('success');
    } catch (error: any) {
      const errorMessage = getErrorMessage(error, 'Error creating material record');
      setMessage(errorMessage);
      setMessageSeverity('error');
    }
  };

  const handlePreviewMaterialFile = async (file: File) => {
    if (!selectedProject) return;
    try {
      setPreviewing(true);
      setPreviewError(null);
      const result = await ApiService.previewMaterialRegisterUpload(selectedProject.id, file);
      setPreview(result);
      setPreviewFile(file);
      setPreviewOpen(true);
    } catch (err: any) {
      setMessage(getApiErrorMessage(err, 'Preview failed'));
      setMessageSeverity('error');
    } finally {
      setPreviewing(false);
    }
  };

  const handleCommitMaterialPreview = async () => {
    if (!selectedProject || !previewFile) return;
    try {
      setUploading(true);
      setPreviewError(null);
      const res = await ApiService.uploadMaterialRegister(selectedProject.id, previewFile);
      const created = res.created || 0;
      const updated = res.updated || 0;
      const errors = Array.isArray(res.errors) ? res.errors : [];
      if (errors.length > 0) {
        setMessage(`Processed: created ${created}, updated ${updated} • errors ${errors.length} (e.g., ${errors.slice(0, 3).join(' | ')})`);
        setMessageSeverity('warning');
      } else {
        setMessage(`Processed: created ${created}, updated ${updated}`);
        setMessageSeverity('success');
      }
      setPreviewOpen(false);
      setPreview(null);
      setPreviewFile(null);
      fetchMaterials();
    } catch (err: any) {
      setPreviewError(getApiErrorMessage(err, 'Upload failed'));
    } finally {
      setUploading(false);
    }
  };

  const handleUpdate = async (id: number, data: any) => {
    await ApiService.updateMaterialRegister(selectedProject!.id, id, data);
    fetchMaterials();
  };

  const handleDelete = async (id: number) => {
    await ApiService.deleteMaterialRegister(selectedProject!.id, id);
    fetchMaterials();
  };

  const columns: Column[] = [
    // Structure project columns with optimized widths for better screen fit
    { field: 'block_no', headerName: 'Block no', width: 140, editable: true },
    { field: 'drawing_no', headerName: 'Drawing No', width: 140, editable: true },
    { field: 'piece_mark_no', headerName: 'Piece Mark No', width: 180, editable: true },
    { field: 'material_type', headerName: 'Material Type', width: 140, editable: true },
    { field: 'grade', headerName: 'Grade', width: 120, editable: true },
    { field: 'thickness', headerName: 'Thickness', width: 120, editable: true },
    { field: 'structure_spec', headerName: 'Spec', width: 120, editable: true },
    { field: 'heat_no', headerName: 'Heat No', width: 140, editable: true },
    { field: 'material_report_no', headerName: 'Material Report No', width: 180, editable: true },
    { field: 'structure_category', headerName: 'Structure Category', width: 160, editable: true },
    { field: 'inspection_status', headerName: 'Status', width: 140, editable: true, type: 'select', 
      options: [
        { value: 'pending', label: 'Pending' },
        { value: 'accepted', label: 'Accepted' },
        { value: 'rejected', label: 'Rejected' }
      ],
      formatValue: (row: any) => {
        const value = row.inspection_status || '';
        if (value === 'pending') return 'Pending';
        if (value === 'accepted') return 'Accepted';
        if (value === 'rejected') return 'Rejected';
        // Handle legacy 'inspected' values
        if (value === 'inspected') return 'Accepted';
        return value || '-';
      }
    },
    { field: 'created_at', headerName: 'Created', width: 140, type: 'date' }
  ];

  if (!selectedProject) {
    return (
      <Container>
        <EmptyState
          title="No project selected"
          message="Choose a project from the header to view its material register."
        />
      </Container>
    );
  }

  return (
    <Container maxWidth={false} sx={{ mt: 4, px: 2 }}>
      {!canEdit() && <ReadOnlyBanner />}
      {loadError && <ErrorState message={loadError} onRetry={fetchMaterials} />}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
        <Typography variant="h4" component="h1">
          Structure Material Register
        </Typography>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <Button
            variant="outlined"
            startIcon={<Refresh />}
            onClick={fetchMaterials}
            disabled={loading}
          >
            Refresh
          </Button>
          <Button
            variant="outlined"
            startIcon={<Download />}
            disabled={exporting}
            onClick={handleExportRecords}
            aria-label="Download all material records"
          >
            {exporting ? 'Downloading...' : 'Download All Records (CSV)'}
          </Button>
          {canEdit() && (
            <Button
              variant="outlined"
              component="label"
              disabled={uploading || previewing}
            >
              {previewing ? 'Preparing preview...' : 'Upload CSV/XLSX'}
              <input
                hidden
                type="file"
                accept=".csv,.xlsx,.xls"
                aria-label="Upload material register CSV or Excel file"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  e.target.value = '';
                  if (!file) return;
                  await handlePreviewMaterialFile(file);
                }}
              />
            </Button>
          )}
          {canEdit() && (
            <Button
              variant="contained"
              startIcon={<Add />}
              onClick={() => setOpen(true)}
            >
              Add Material
            </Button>
          )}
        </Box>
      </Box>

      {message && (
        <Alert severity={messageSeverity} sx={{ mb: 2 }} onClose={() => setMessage('')}>
          {message}
        </Alert>
      )}

      {/* Search Section */}
      <Paper sx={{ p: 2, mb: 3 }}>
        <Typography variant="h6" gutterBottom>
          <Search sx={{ verticalAlign: 'middle', mr: 1 }} />
          Search Materials
        </Typography>
        <Grid container spacing={2} alignItems="center">
          <Grid item xs={12} sm={6} md={3}>
            <TextField
              fullWidth
              size="small"
              label="Piece Mark No"
              value={searchPieceMarkNo}
              onChange={(e) => setSearchPieceMarkNo(e.target.value)}
              placeholder="Search by piece mark..."
            />
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <TextField
              fullWidth
              size="small"
              label="Material Type"
              value={searchMaterialType}
              onChange={(e) => setSearchMaterialType(e.target.value)}
              placeholder="Search by material type..."
            />
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <TextField
              fullWidth
              size="small"
              label="Heat No"
              value={searchHeatNo}
              onChange={(e) => setSearchHeatNo(e.target.value)}
              placeholder="Search by heat no..."
            />
          </Grid>
          <Grid item xs={12} sm={6} md={2}>
            <FormControl fullWidth size="small">
              <InputLabel>Status</InputLabel>
              <Select
                value={searchStatus}
                label="Status"
                onChange={(e) => setSearchStatus(e.target.value)}
              >
                <MenuItem value="">All</MenuItem>
                <MenuItem value="pending">Pending</MenuItem>
                <MenuItem value="accepted">Accepted</MenuItem>
                <MenuItem value="rejected">Rejected</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} sm={6} md={1}>
            <Button
              fullWidth
              variant="outlined"
              startIcon={<Clear />}
              onClick={clearSearch}
              size="small"
            >
              Clear
            </Button>
          </Grid>
        </Grid>
        <Box sx={{ mt: 1, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Typography variant="body2" color="text.secondary">
            Showing {filteredMaterials.length} of {materials.length} materials
          </Typography>
          {searchPieceMarkNo || searchMaterialType || searchHeatNo || searchStatus ? (
            <Chip 
              label="Search Active" 
              color="primary" 
              size="small" 
              variant="outlined"
            />
          ) : null}
        </Box>
      </Paper>

      {/* Materials Table - Optimized for PC with better sizing */}
      <Paper sx={{ p: 3, boxShadow: 2, width: '100%', overflow: 'hidden' }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 3 }}>
          <Typography variant="h6" fontWeight="600">
            Material Records
          </Typography>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <Typography variant="body2" color="text.secondary">
              Page {page + 1}: <Typography component="span" variant="body2" fontWeight="bold" color="primary.main">{filteredMaterials.length}</Typography> materials
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Scroll horizontally to view all columns →
            </Typography>
          </Box>
        </Box>
        <Box sx={{ width: '100%', overflowX: 'auto' }}>
          <EditableTable
            data={filteredMaterials}
            columns={columns}
            onUpdate={handleUpdate}
            onDelete={canDelete() ? handleDelete : undefined}
            loading={loading}
            maxHeight={600}
            serverPagination={{
              page,
              rowsPerPage,
              hasNext: hasNextPage,
              onPageChange: setPage,
              onRowsPerPageChange: (nextRowsPerPage) => {
                setRowsPerPage(nextRowsPerPage);
                setPage(0);
              },
              rowsPerPageOptions: [25, 50, 100, 200],
            }}
          />
        </Box>
      </Paper>

      {/* Add Material Dialog */}
      <Dialog open={open} onClose={() => setOpen(false)} maxWidth="md" fullWidth>
        <DialogTitle>Add New Structure Material</DialogTitle>
        <form onSubmit={handleSubmit}>
          <DialogContent>
            <Grid container spacing={2} sx={{ mt: 1 }}>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Piece Mark No"
                  value={formData.piece_mark_no}
                  onChange={(e) => setFormData({ ...formData, piece_mark_no: e.target.value })}
                  required
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Material Type"
                  value={formData.material_type}
                  onChange={(e) => setFormData({ ...formData, material_type: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Grade"
                  value={formData.grade}
                  onChange={(e) => setFormData({ ...formData, grade: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Thickness"
                  value={formData.thickness}
                  onChange={(e) => setFormData({ ...formData, thickness: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Block no"
                  value={formData.block_no || ''}
                  onChange={(e) => setFormData({ ...formData, block_no: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Drawing Rev"
                  value={formData.drawing_rev || ''}
                  onChange={(e) => setFormData({ ...formData, drawing_rev: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Heat No"
                  value={formData.heat_no}
                  onChange={(e) => setFormData({ ...formData, heat_no: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Structure Category"
                  value={formData.structure_category || ''}
                  onChange={(e) => setFormData({ ...formData, structure_category: e.target.value })}
                  placeholder="Type-I, Type-II, Type-III or Special"
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Drawing No"
                  value={formData.drawing_no || ''}
                  onChange={(e) => setFormData({ ...formData, drawing_no: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <TextField
                  fullWidth
                  label="Material Report No"
                  value={formData.material_report_no || ''}
                  onChange={(e) => setFormData({ ...formData, material_report_no: e.target.value })}
                />
              </Grid>
              <Grid item xs={12} sm={6}>
                <FormControl fullWidth>
                  <InputLabel>Inspection Status</InputLabel>
                  <Select
                    value={formData.inspection_status}
                    label="Inspection Status"
                    onChange={(e) => setFormData({ ...formData, inspection_status: e.target.value as NewMaterial['inspection_status'] })}
                  >
                    <MenuItem value="pending">Pending</MenuItem>
                    <MenuItem value="accepted">Accepted</MenuItem>
                    <MenuItem value="rejected">Rejected</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
            </Grid>
          </DialogContent>
          <DialogActions>
            <Button onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" variant="contained">Add Material</Button>
          </DialogActions>
        </form>
      </Dialog>
      <UploadPreviewDialog
        open={previewOpen}
        preview={preview}
        committing={uploading}
        error={previewError}
        onClose={() => {
          if (!uploading) {
            setPreviewOpen(false);
            setPreviewError(null);
          }
        }}
        onCommit={handleCommitMaterialPreview}
      />
    </Container>
  );
};

export default MaterialRegister;