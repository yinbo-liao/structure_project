import React, { useCallback, useEffect, useState } from 'react';
import { 
  Container, Typography, Box, Paper, Button, Table, TableHead, TableRow, TableCell, TableBody, 
  Dialog, DialogTitle, DialogContent, DialogActions, Grid, TextField, Chip, MenuItem,
  IconButton, Alert, Snackbar, CircularProgress, Avatar, Tooltip
} from '@mui/material';
import { AccountTree, Add, Edit, Delete, Refresh, AddPhotoAlternate, Close } from '@mui/icons-material';
import { useAuth } from '../../contexts/AuthContext';
import ApiService from '../../services/api';

interface Project {
  id: number;
  name: string;
  code: string;
  description?: string;
  project_type: 'pipe' | 'structure';
  builder_name?: string | null;
  /** Image data URL (data:image/...) shown beside the builder name. */
  builder_logo?: string | null;
  client_name?: string | null;
  client_logo?: string | null;
  project_class?: string | null;
}

interface ProjectForm {
  id?: number;
  name: string;
  code: string;
  description: string;
  project_type: 'pipe' | 'structure';
  builder_name: string;
  builder_logo: string;
  client_name: string;
  client_logo: string;
  project_class: string;
}

const EMPTY_FORM: ProjectForm = {
  name: '',
  code: '',
  description: '',
  project_type: 'structure',
  builder_name: '',
  builder_logo: '',
  client_name: '',
  client_logo: '',
  project_class: '',
};

const MAX_LOGO_BYTES = 1.5 * 1024 * 1024;

const ProjectManagement: React.FC = () => {
  const { user } = useAuth();
  const [projects, setProjects] = useState<Project[]>([]);
  const [openDialog, setOpenDialog] = useState(false);
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [form, setForm] = useState<ProjectForm>(EMPTY_FORM);
  const [projectToDelete, setProjectToDelete] = useState<Project | null>(null);
  const [snackbar, setSnackbar] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info' | 'warning';
  }>({
    open: false,
    message: '',
    severity: 'info'
  });

  const showSnackbar = useCallback((message: string, severity: 'success' | 'error' | 'info' | 'warning') => {
    setSnackbar({
      open: true,
      message,
      severity
    });
  }, []);

  const load = useCallback(async () => {
    if (!user || user.role !== 'admin') return;
    setLoading(true);
    try {
      const list = await ApiService.getProjects();
      setProjects(list || []);
    } catch (error: any) {
      showSnackbar(`Failed to load projects: ${error.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [user, showSnackbar]);

  useEffect(() => {
    load();
  }, [load]);

  const handleOpenCreate = () => {
    setForm(EMPTY_FORM);
    setOpenDialog(true);
  };

  const handleOpenEdit = (project: Project) => {
    setForm({
      id: project.id,
      name: project.name,
      code: project.code,
      description: project.description || '',
      project_type: project.project_type,
      builder_name: project.builder_name || '',
      builder_logo: project.builder_logo || '',
      client_name: project.client_name || '',
      client_logo: project.client_logo || '',
      project_class: project.project_class || '',
    });
    setOpenDialog(true);
  };

  const readLogo = (file: File | null, onDone: (dataUrl: string) => void) => {
    if (!file) return;
    if (!file.type.startsWith('image/')) {
      showSnackbar('Logo must be an image file', 'error');
      return;
    }
    if (file.size > MAX_LOGO_BYTES) {
      showSnackbar('Logo must be smaller than 1.5 MB', 'error');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => onDone(String(reader.result || ''));
    reader.onerror = () => showSnackbar('Could not read the selected image', 'error');
    reader.readAsDataURL(file);
  };

  const handleOpenDelete = (project: Project) => {
    setProjectToDelete(project);
    setDeleteDialogOpen(true);
  };

  const handleSubmit = async () => {
    if (!form.name.trim() || !form.code.trim()) {
      showSnackbar('Project name and code are required', 'error');
      return;
    }

    try {
      const profile = {
        builder_name: form.builder_name.trim() || null,
        builder_logo: form.builder_logo || null,
        client_name: form.client_name.trim() || null,
        client_logo: form.client_logo || null,
        project_class: form.project_class.trim() || null,
      };

      if (form.id) {
        // project_type is not allowed for updates per backend validation
        await ApiService.updateProject(form.id, {
          name: form.name,
          code: form.code,
          description: form.description,
          ...profile,
        });
        showSnackbar('Project updated successfully', 'success');
      } else {
        // Create new project - all fields allowed
        await ApiService.createProject({
          name: form.name,
          code: form.code,
          description: form.description,
          project_type: form.project_type,
          ...profile,
        });
        showSnackbar('Project created successfully', 'success');
      }

      setOpenDialog(false);
      setForm(EMPTY_FORM);
      await load();
    } catch (error: any) {
      const errorMessage = error.response?.data?.detail || error.message || 'Operation failed';
      showSnackbar(`Failed to save project: ${errorMessage}`, 'error');
    }
  };

  const handleDelete = async () => {
    if (!projectToDelete) return;

    try {
      await ApiService.deleteProject(projectToDelete.id);
      showSnackbar('Project deleted successfully', 'success');
      setDeleteDialogOpen(false);
      setProjectToDelete(null);
      await load();
    } catch (error: any) {
      const errorMessage = error.response?.data?.detail || error.message || 'Delete failed';
      showSnackbar(`Failed to delete project: ${errorMessage}`, 'error');
    }
  };

  const renderParty = (name?: string | null, logo?: string | null) => (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
      {logo ? <Avatar src={logo} alt="" sx={{ width: 28, height: 28 }} /> : null}
      <Typography variant="body2">{name || '-'}</Typography>
    </Box>
  );

  if (!user || user.role !== 'admin') {
    return (
      <Container>
        <Typography>Access denied. Admin role required.</Typography>
      </Container>
    );
  }

  return (
    <Container maxWidth="xl" sx={{ mt: 4 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 4 }}>
        <Box sx={{ display: 'flex', alignItems: 'center' }}>
          <AccountTree sx={{ fontSize: 40, mr: 2, color: 'primary.main' }} />
          <Box>
            <Typography variant="h4" component="h1" gutterBottom>
              Project Management
            </Typography>
            <Typography variant="subtitle1" color="textSecondary">
              Create, edit, and manage projects across the organization
            </Typography>
          </Box>
        </Box>
        <Box>
          <Chip 
            label={user.email === 'admin@mpdms.com' ? 'Super Admin' : 'Admin'} 
            color="secondary" 
            sx={{ mr: 2 }} 
          />
          <Button 
            variant="contained" 
            startIcon={<Add />} 
            onClick={handleOpenCreate} 
            sx={{ mr: 1 }}
          >
            New Project
          </Button>
          <Button 
            variant="outlined" 
            startIcon={<Refresh />}
            onClick={load} 
            disabled={loading}
          >
            Refresh
          </Button>
        </Box>
      </Box>

      <Paper sx={{ p: 0, position: 'relative' }}>
        {loading && (
          <Box sx={{ 
            position: 'absolute', 
            top: 0, 
            left: 0, 
            right: 0, 
            bottom: 0, 
            display: 'flex', 
            alignItems: 'center', 
            justifyContent: 'center',
            backgroundColor: 'rgba(255, 255, 255, 0.7)',
            zIndex: 1
          }}>
            <CircularProgress />
          </Box>
        )}
        <Table>
          <TableHead>
            <TableRow>
              <TableCell><strong>Name</strong></TableCell>
              <TableCell><strong>Code</strong></TableCell>
              <TableCell><strong>Description</strong></TableCell>
              <TableCell><strong>Type</strong></TableCell>
              <TableCell><strong>Builder</strong></TableCell>
              <TableCell><strong>Client</strong></TableCell>
              <TableCell><strong>Class</strong></TableCell>
              <TableCell><strong>Actions</strong></TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {projects.length === 0 ? (
              <TableRow>
                <TableCell colSpan={8} align="center" sx={{ py: 3 }}>
                  <Typography color="textSecondary">
                    No projects found. Create your first project.
                  </Typography>
                </TableCell>
              </TableRow>
            ) : (
              projects.map(project => (
                <TableRow key={project.id} hover>
                  <TableCell>{project.name}</TableCell>
                  <TableCell>{project.code}</TableCell>
                  <TableCell>{project.description || '-'}</TableCell>
                  <TableCell>
                    <Chip 
                      label={project.project_type === 'pipe' ? 'Pipe Fabrication' : 'Structure Fabrication'}
                      color={project.project_type === 'pipe' ? 'primary' : 'secondary'}
                      size="small"
                    />
                  </TableCell>
                  <TableCell>{renderParty(project.builder_name, project.builder_logo)}</TableCell>
                  <TableCell>{renderParty(project.client_name, project.client_logo)}</TableCell>
                  <TableCell>{project.project_class || '-'}</TableCell>
                  <TableCell>
                    <Box sx={{ display: 'flex', gap: 1 }}>
                      <IconButton 
                        size="small" 
                        color="primary"
                        onClick={() => handleOpenEdit(project)}
                        title="Edit project"
                      >
                        <Edit fontSize="small" />
                      </IconButton>
                      <IconButton 
                        size="small" 
                        color="error"
                        onClick={() => handleOpenDelete(project)}
                        title="Delete project"
                      >
                        <Delete fontSize="small" />
                      </IconButton>
                    </Box>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </Paper>

      {/* Create/Edit Dialog */}
      <Dialog open={openDialog} onClose={() => setOpenDialog(false)} maxWidth="sm" fullWidth>
        <DialogTitle>
          {form.id ? 'Edit Project' : 'Create New Project'}
        </DialogTitle>
        <DialogContent>
          <Grid container spacing={2} sx={{ mt: 1 }}>
            <Grid item xs={12}>
              <TextField 
                label="Project Name" 
                value={form.name} 
                onChange={e => setForm({ ...form, name: e.target.value })} 
                fullWidth 
                required
              />
            </Grid>
            <Grid item xs={12}>
              <TextField 
                label="Project Code" 
                value={form.code} 
                onChange={e => setForm({ ...form, code: e.target.value })} 
                fullWidth 
                required
              />
            </Grid>
            <Grid item xs={12}>
              <TextField 
                label="Description" 
                value={form.description} 
                onChange={e => setForm({ ...form, description: e.target.value })} 
                fullWidth 
                multiline 
                minRows={2} 
              />
            </Grid>
            <Grid item xs={12}>
              <TextField
                select
                label="Project Type"
                value={form.project_type}
                onChange={e => setForm({ ...form, project_type: e.target.value as 'pipe' | 'structure' })}
                fullWidth
              >
                <MenuItem value="pipe">Pipe Fabrication</MenuItem>
                <MenuItem value="structure">Structure Fabrication</MenuItem>
              </TextField>
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField
                label="Builder Name"
                value={form.builder_name}
                onChange={e => setForm({ ...form, builder_name: e.target.value })}
                fullWidth
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minHeight: 56 }}>
                <Avatar src={form.builder_logo || undefined} alt="" sx={{ width: 40, height: 40 }} />
                <Button component="label" variant="outlined" size="small" startIcon={<AddPhotoAlternate />}>
                  {form.builder_logo ? 'Change builder logo' : 'Upload builder logo'}
                  <input
                    type="file"
                    accept="image/*"
                    hidden
                    onChange={e => {
                      readLogo(e.target.files?.[0] || null, dataUrl => setForm(prev => ({ ...prev, builder_logo: dataUrl })));
                      e.target.value = '';
                    }}
                  />
                </Button>
                {form.builder_logo && (
                  <Tooltip title="Remove logo">
                    <IconButton
                      size="small"
                      aria-label="Remove builder logo"
                      onClick={() => setForm(prev => ({ ...prev, builder_logo: '' }))}
                    >
                      <Close fontSize="small" />
                    </IconButton>
                  </Tooltip>
                )}
              </Box>
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField
                label="Client Name"
                value={form.client_name}
                onChange={e => setForm({ ...form, client_name: e.target.value })}
                fullWidth
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minHeight: 56 }}>
                <Avatar src={form.client_logo || undefined} alt="" sx={{ width: 40, height: 40 }} />
                <Button component="label" variant="outlined" size="small" startIcon={<AddPhotoAlternate />}>
                  {form.client_logo ? 'Change client logo' : 'Upload client logo'}
                  <input
                    type="file"
                    accept="image/*"
                    hidden
                    onChange={e => {
                      readLogo(e.target.files?.[0] || null, dataUrl => setForm(prev => ({ ...prev, client_logo: dataUrl })));
                      e.target.value = '';
                    }}
                  />
                </Button>
                {form.client_logo && (
                  <Tooltip title="Remove logo">
                    <IconButton
                      size="small"
                      aria-label="Remove client logo"
                      onClick={() => setForm(prev => ({ ...prev, client_logo: '' }))}
                    >
                      <Close fontSize="small" />
                    </IconButton>
                  </Tooltip>
                )}
              </Box>
            </Grid>
            <Grid item xs={12} sm={6}>
              <TextField
                label="Class"
                value={form.project_class}
                onChange={e => setForm({ ...form, project_class: e.target.value })}
                fullWidth
                placeholder="e.g. Class 1"
              />
            </Grid>
            <Grid item xs={12}>
              <Typography variant="caption" color="textSecondary">
                Projects are isolated by `project_id`. All modules (Master Joint List, Material Register, Fit-up, Final, NDT Requests/Status, WPS, Welder) will store and query data per selected project.
              </Typography>
            </Grid>
          </Grid>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpenDialog(false)}>Cancel</Button>
          <Button 
            variant="contained" 
            onClick={handleSubmit}
            disabled={!form.name.trim() || !form.code.trim()}
          >
            {form.id ? 'Update' : 'Create'}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Delete Confirmation Dialog */}
      <Dialog open={deleteDialogOpen} onClose={() => setDeleteDialogOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>Delete Project</DialogTitle>
        <DialogContent>
          {projectToDelete && (
            <>
              <Alert severity="warning" sx={{ mb: 2 }}>
                <Typography variant="subtitle2" fontWeight="bold">
                  Warning: This action cannot be undone!
                </Typography>
              </Alert>
              <Typography variant="body1" gutterBottom>
                Are you sure you want to delete the project <strong>"{projectToDelete.name}"</strong> (Code: {projectToDelete.code})?
              </Typography>
              <Typography variant="body2" color="textSecondary" sx={{ mt: 2 }}>
                This will permanently remove the project and all associated data including:
              </Typography>
              <Box component="ul" sx={{ pl: 2, mt: 1, color: 'text.secondary' }}>
                <li><Typography variant="body2">Master Joint List entries</Typography></li>
                <li><Typography variant="body2">Material Register records</Typography></li>
                <li><Typography variant="body2">Fit-up and Final inspections</Typography></li>
                <li><Typography variant="body2">NDT Requests and Status records</Typography></li>
                <li><Typography variant="body2">WPS and Welder registrations</Typography></li>
              </Box>
              <Typography variant="body2" color="error" sx={{ mt: 2, fontWeight: 'bold' }}>
                Please confirm this is an unused project before proceeding.
              </Typography>
            </>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDeleteDialogOpen(false)}>
            Cancel
          </Button>
          <Button 
            onClick={handleDelete} 
            variant="contained" 
            color="error"
            autoFocus
          >
            Delete Project
          </Button>
        </DialogActions>
      </Dialog>

      {/* Snackbar for notifications */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={() => setSnackbar({ ...snackbar, open: false })}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert 
          onClose={() => setSnackbar({ ...snackbar, open: false })} 
          severity={snackbar.severity}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Container>
  );
};

export default ProjectManagement;
