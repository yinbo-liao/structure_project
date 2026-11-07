import React, { useEffect, useMemo, useState } from 'react';
import { Container, Typography, Box, Paper, Chip, Button, TextField, MenuItem, Snackbar, Alert } from '@mui/material';
import { DeleteNDTRequestDialog, NDTRequestFormDialog } from './NDTRequestDialogs';
import { NDTDraft, NDTRequiredEntry, NDTRequestsTable } from './NDTRequestsTable';
import { RequestQuote } from '@mui/icons-material';
import { useAuth } from '../../contexts/AuthContext';
import { ErrorState, LoadingState } from '../Common/AsyncState';
import ApiService from '../../services/api';
import { downloadCsv } from '../../utils/csv';
import { canonicalNdtMethod, findDuplicateRequestGroups, ndtRequestKey } from '../../utils/ndtRequests';
import { NDTRequest, FinalInspection } from '../../types';

const NDTRequests: React.FC = () => {
  const { selectedProject, canEdit } = useAuth();
  // Always Structure
  const [rows, setRows] = useState<NDTRequest[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<Partial<NDTRequest>>({ department: 'structure', contractor: 'GW', status: 'pending', requirement: 'full joint', weld_process: 'GTAW', inspection_category: 'type-I' });
  const [editingId, setEditingId] = useState<number | null>(null);
  const [finals, setFinals] = useState<FinalInspection[]>([]);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [deleteRow, setDeleteRow] = useState<NDTRequest | null>(null);
  const [snackOpen, setSnackOpen] = useState(false);
  const [snackMsg, setSnackMsg] = useState('');
  const [snackSeverity, setSnackSeverity] = useState<'success' | 'error'>('success');
  const [methodFilter, setMethodFilter] = useState<string>('All');
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [bulk, setBulk] = useState<{ contractor: string; department: string; requirement: string; weld_process: string }>({ contractor: 'GW', department: 'structure', requirement: 'full joint', weld_process: 'GTAW' });
  const contractorOptions = useMemo(() => ['Merlion', 'Renu-ndt', 'Jasscan NDT', 'A start NDT', 'GW', 'TOM'], []);
  const methodOrder = ['RT','UT','PT','MPI','FT','PMI'];
  const [requiredMethods, setRequiredMethods] = useState<Set<string>>(new Set());
  const [drafts, setDrafts] = useState<Record<string, NDTDraft>>({});
  const setDraft = (key: string, field: keyof NDTDraft, value: string) =>
    setDrafts(prev => ({ ...prev, [key]: { ...prev[key], [field]: value } }));
  const keyOf = (r: any) => ndtRequestKey(selectedProject?.id, r);
  const finalOptions = useMemo(() => finals.map(fi => ({
    id: fi.id,
    label: `${fi.line_no || '-'}-${fi.spool_no || '-'}-${fi.joint_no || '-'}`,
    fi
  })), [finals]);

  // Always call hooks; render fallback inside JSX when no project is selected

  const load = async () => {
    if (!selectedProject) return;
    setLoading(true);
    setLoadError(null);
    try {
      const results = await Promise.allSettled([
        ApiService.getStructureNDTRequests(selectedProject!.id),
        ApiService.getFinalInspections(selectedProject!.id),
        ApiService.getNDTRequirements(selectedProject!.id)
      ]);
      if (results[0].status === 'rejected') {
        const reason: any = results[0].reason;
        setLoadError(
          reason?.response?.data?.detail ||
            reason?.message ||
            'Failed to load NDT requests. Please try again.'
        );
      }
      if (results[0].status === 'fulfilled') {
        const fetched: any[] = Array.isArray(results[0].value) ? results[0].value as any[] : [];
        setRows(prev => {
          const map = new Map<string, any>();
          // prefer fetched over prev
          fetched.forEach(r => map.set(keyOf(r), r));
          prev.forEach(r => {
            const k = keyOf(r);
            if (!map.has(k)) map.set(k, r);
          });
          return Array.from(map.values());
        });
      }
      if (results[1].status === 'fulfilled') {
        const finalsAll = results[1].value as any[];
        setFinals(finalsAll.filter(f => (f.final_result || '').toLowerCase() === 'accepted'));
      } else {
        setFinals([]);
      }
      if (results[2].status === 'fulfilled') {
        const reqs = results[2].value as any[];
        const set = new Set<string>();
        (reqs || []).forEach((r: any) => { if (r.required && r.method) set.add(canonicalNdtMethod(r.method)); });
        setRequiredMethods(set);
      } else {
        setRequiredMethods(new Set());
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [selectedProject]);

  // Single source of truth: load() handles finals fetching with error tolerance

  const existingKeys = useMemo(() => new Set(rows.map(keyOf)), [rows, selectedProject]);

  const existingMap = useMemo(() => {
    const m = new Map<string, any>();
    rows.forEach(r => m.set(keyOf(r), r));
    return m;
  }, [rows, selectedProject]);

  const duplicateGroups = useMemo(
    () => findDuplicateRequestGroups(rows as any[], selectedProject?.id),
    [rows, selectedProject]
  );

  const existingByFinalMethod = useMemo(() => {
    const m = new Map<string, any>();
    rows.forEach(r => {
      const k = `${(r as any).final_id || 0}-${canonicalNdtMethod(r.ndt_type || '')}`;
      if (!m.has(k)) m.set(k, r);
    });
    return m;
  }, [rows]);

  const requiredFromFinals = useMemo(() => {
    const out: NDTRequiredEntry[] = [];
    finals.forEach(fi => {
      const methods = (fi.ndt_type || '')
        .split(',')
        .map(s => canonicalNdtMethod(s))
        .filter(Boolean)
        .filter(m => m !== 'NA');
      const allow = requiredMethods.size ? methods.filter(m => requiredMethods.has(m)) : methods;
      allow.forEach(m => {
        const key = `${selectedProject?.id || 0}-${fi.system_no || ''}-${fi.line_no || ''}-${fi.spool_no || ''}-${fi.joint_no || ''}-${m}`;
        const exists = existingKeys.has(key) || existingByFinalMethod.has(`${fi.id}-${m}`);
        out.push({ key, final: fi, method: m, exists });
      });
    });
    return out;
  }, [finals, selectedProject, existingKeys, requiredMethods, existingByFinalMethod]);

  const missingRequired = useMemo(() => requiredFromFinals.filter(e => !e.exists), [requiredFromFinals]);
  const methodOptions = useMemo(() => {
    const set = new Set<string>();
    requiredFromFinals.forEach(e => set.add(e.method));
    rows.forEach(r => { if (r.ndt_type) set.add(canonicalNdtMethod(r.ndt_type)); });
    const opts = Array.from(set);
    opts.sort((a,b) => methodOrder.indexOf(a) - methodOrder.indexOf(b));
    return ['All', ...opts];
  }, [requiredFromFinals, rows]);
  const filteredRequired = useMemo(() => {
    const base = requiredFromFinals.filter(e => !e.exists);
    const list = methodFilter === 'All' ? base : base.filter(e => e.method === methodFilter);
    const idx = (m: string) => {
      const i = methodOrder.indexOf(m);
      return i === -1 ? Number.MAX_SAFE_INTEGER : i;
    };
    return [...list].sort((a,b) => {
      const ai = idx(a.method);
      const bi = idx(b.method);
      if (ai !== bi) return ai - bi;
      const aj = `${a.final.system_no || ''}-${a.final.line_no || ''}-${a.final.spool_no || ''}-${a.final.joint_no || ''}`;
      const bj = `${b.final.system_no || ''}-${b.final.line_no || ''}-${b.final.spool_no || ''}-${b.final.joint_no || ''}`;
      return aj.localeCompare(bj);
    });
  }, [requiredFromFinals, methodFilter]);

  const downloadCSV = () => {
    const headers = [
          'NDT-Contractor',
          'Dept',
          'Drawing No',
          'Structure Category',
          'Page No',
          'Joint No',
          'Weld Type',
          'Inspection Category',
          'Welder No',
          'Size',
          'Weld Length',
          'Weld Process',
          'Requirement',
          'NDT Method',
          'Request Status',
          'Request Date',
          'RFI No'
        ];
    const csvRows = filteredRequired.map(e => {
      const existing = existingMap.get(e.key);
      const status = e.exists ? 'RFI Raised' : 'pending';
      const reqDate = e.exists
        ? (existing?.request_time ? new Date(existing.request_time).toLocaleDateString() : '')
        : (selectedKeys.has(e.key) ? (drafts[e.key]?.request_time || '') : '');
      const rfiNo = e.exists
        ? (existing?.ndt_report_no || '')
        : (selectedKeys.has(e.key) ? (drafts[e.key]?.rfi_no || '') : '');
      const final = e.final as any;
      return [
        bulk.contractor || '',
        bulk.department || '',
        final.draw_no || final.system_no || '',
        final.structure_category || final.line_no || '',
        final.page_no || final.spool_no || '',
        final.joint_no || '',
        final.weld_type || '',
        final.inspection_category || 'type-I',
        final.welder_no || '',
        final.pipe_dia || final.size || '',
        final.weld_length != null ? String(final.weld_length) : '',
        bulk.weld_process || 'GTAW',
        bulk.requirement || '',
        e.method || '',
        status,
        reqDate,
        rfiNo
      ];
    });
    downloadCsv(
      `ndt_requests_${selectedProject?.code || 'project'}_${new Date().toISOString().slice(0,10)}.csv`,
      headers,
      csvRows
    );
  };

  const requestsViewRows = useMemo(() => {
    const base = methodFilter === 'All' ? rows : rows.filter(r => canonicalNdtMethod(r.ndt_type || '') === methodFilter);
    const idx = (m: string) => {
      const i = methodOrder.indexOf(m);
      return i === -1 ? Number.MAX_SAFE_INTEGER : i;
    };
    return [...base].sort((a,b) => {
      const ai = idx(canonicalNdtMethod(a.ndt_type || ''));
      const bi = idx(canonicalNdtMethod(b.ndt_type || ''));
      if (ai !== bi) return ai - bi;
      const aj = `${a.block_no || ''}-${a.joint_no || ''}`;
      const bj = `${b.block_no || ''}-${b.joint_no || ''}`;
      return aj.localeCompare(bj);
    });
  }, [rows, methodFilter]);

  const createFromFinal = async (e: { final: FinalInspection; method: string }) => {
    if (!selectedProject) return;
    const fi = e.final;
    const key = `${selectedProject?.id || 0}-${fi.block_no || ''}-${fi.joint_no || ''}-${e.method}`;
    const draft = drafts[key] || {};
    if (!draft.request_time || !draft.rfi_no) {
      setSnackMsg('Please fill Request Date and RFI No for this row');
      setSnackSeverity('error');
      setSnackOpen(true);
      return;
    }
    const payload = {
      project_id: selectedProject.id,
      project_name: selectedProject.name,
      project_code: selectedProject.code,
      department: bulk.department,
      incharge_person: 'QA',
      contact: '',
      request_time: new Date(`${draft.request_time}T00:00:00`).toISOString(),
      contractor: bulk.contractor,
      job_location: '',
      test_time: new Date().toISOString(),
      requirement: bulk.requirement,
      detail_description: '',
      status: 'RFI Raised', // Set status directly to RFI Raised
      ndt_type: e.method,
      ndt_report_no: draft.rfi_no,
      final_id: fi.id
    } as any;
    try {
      const created = await ApiService.createStructureNDTRequest(selectedProject!.id, payload);
      const createdRow = { ...created, ...payload } as any;
      setSnackMsg('NDT request created');
      setSnackSeverity('success');
      setSnackOpen(true);
      setRows(prev => [createdRow, ...prev]);
      setSelectedKeys(prev => {
        const next = new Set(prev);
        next.delete(`${selectedProject?.id || 0}-${fi.system_no || ''}-${fi.line_no || ''}-${fi.spool_no || ''}-${fi.joint_no || ''}-${e.method}`);
        return next;
      });
      setDrafts(prev => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
      // keep UI responsive; background refresh to sync server state
      load();
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      let msg = '';
      if (typeof detail === 'string') {
        msg = detail;
      } else if (Array.isArray(detail)) {
        msg = detail.map(d => d.msg || JSON.stringify(d)).join(', ');
      } else if (detail && typeof detail === 'object') {
        msg = JSON.stringify(detail);
      } else if (err?.message) {
        msg = err.message;
      }
      if (typeof msg === 'string' && msg.toLowerCase().includes('duplicate')) {
        setSnackMsg('NDT request already exists for this joint and method');
        setSnackSeverity('success');
        setSnackOpen(true);
        setSelectedKeys(prev => {
          const next = new Set(prev);
          next.delete(`${selectedProject?.id || 0}-${fi.system_no || ''}-${fi.line_no || ''}-${fi.spool_no || ''}-${fi.joint_no || ''}-${e.method}`);
          return next;
        });
        setDrafts(prev => {
          const next = { ...prev };
          delete next[key];
          return next;
        });
        load();
      } else {
        setSnackMsg(msg || 'Failed to create NDT request');
        setSnackSeverity('error');
        setSnackOpen(true);
      }
    }
  };

  const generateMissing = async () => {
    if (!selectedProject) return;
    try {
      for (const e of missingRequired) {
        try {
          await createFromFinal(e);
        } catch (err) {}
      }
      setSnackMsg('Generated missing NDT requests');
      setSnackSeverity('success');
      setSnackOpen(true);
      await load();
    } catch (e: any) {
      setSnackMsg(e?.response?.data?.detail || 'Failed to generate requests');
      setSnackSeverity('error');
      setSnackOpen(true);
    }
  };

  const toggleSelected = (key: string) => {
    setSelectedKeys(prev => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key); else next.add(key);
      return next;
    });
  };

  const createSelected = async () => {
    if (!selectedProject) return;
    const toCreate = filteredRequired.filter(e => selectedKeys.has(e.key));
    if (!toCreate.length) {
      setSnackMsg('No rows selected');
      setSnackSeverity('error');
      setSnackOpen(true);
      return;
    }
    const createdList: any[] = [];
    let missingCount = 0;
    const errors: string[] = [];
    for (const e of toCreate) {
      const fi = e.final;
      const key = e.key;
      const draft = drafts[key] || {};
      if (!draft.request_time || !draft.rfi_no) {
        missingCount++;
        continue;
      }
        try {
          const payload = {
            project_id: selectedProject.id,
            project_name: selectedProject.name,
            project_code: selectedProject.code,
            department: bulk.department,
            incharge_person: 'QA',
            contact: '',
            request_time: new Date(`${draft.request_time}T00:00:00`).toISOString(),
            contractor: bulk.contractor,
            job_location: '',
            test_time: new Date().toISOString(),
            requirement: bulk.requirement,
            detail_description: '',
            status: 'RFI Raised', // Set status directly to RFI Raised
            ndt_type: e.method,
            ndt_report_no: draft.rfi_no,
            final_id: fi.id
          } as any;
          const created = await ApiService.createStructureNDTRequest(selectedProject!.id, payload);
          const createdRow = { ...created, ...payload } as any;
          createdList.push(createdRow);
          // Ensure NDT status record exists for this final inspection
          try {
            await ApiService.ensureNDTStatusRecord(selectedProject!.id, fi.id);
          } catch (err) {
            // Silently ignore; status record may already exist
          }
        } catch (err: any) {
          const detail = err?.response?.data?.detail;
          let msg = 'Unknown error';
          if (typeof detail === 'string') {
            msg = detail;
          } else if (Array.isArray(detail)) {
            msg = detail.map(d => d.msg || JSON.stringify(d)).join(', ');
          } else if (detail && typeof detail === 'object') {
            msg = JSON.stringify(detail);
          } else if (err?.message) {
            msg = err.message;
          }
          errors.push(`${e.method} for joint ${fi.joint_no}: ${msg}`);
        }
    }
    if (createdList.length) {
      setRows(prev => [...createdList, ...prev]);
    }
    let snackMsg = '';
    let snackSeverity: 'success' | 'error' = 'success';
    if (createdList.length === 0 && missingCount === 0 && errors.length === 0) {
      snackMsg = 'No rows created (unknown error)';
      snackSeverity = 'error';
    } else if (createdList.length === 0 && missingCount > 0) {
      snackMsg = 'Please fill Request Date and RFI No for selected rows';
      snackSeverity = 'error';
    } else if (createdList.length === 0 && errors.length > 0) {
      snackMsg = `Failed to create: ${errors[0]}`;
      snackSeverity = 'error';
    } else {
      snackMsg = `Created ${createdList.length} selected NDT requests`;
      if (missingCount) snackMsg += ` • ${missingCount} missing date/RFI`;
      if (errors.length) snackMsg += ` • ${errors.length} errors`;
    }
    setSnackMsg(snackMsg);
    setSnackSeverity(snackSeverity);
    setSnackOpen(true);
    if (createdList.length > 0) {
      setSelectedKeys(new Set());
      setDrafts(prev => {
        const next = { ...prev };
        toCreate.forEach(e => { delete next[e.key]; });
        return next;
      });
      load();
    }
  };

  const updateStatus = async (id: number, status: string) => {
    await ApiService.updateStructureNDTStatus(selectedProject!.id, id, status);
    load();
  };

  const submit = async () => {
    if (!selectedProject) return;
    if (!form.final_id) {
      alert('Please select an accepted final inspection');
      return;
    }
    try {
      const payload = {
        project_id: selectedProject.id,
        project_name: selectedProject.name,
        project_code: selectedProject.code,
        department: form.department || 'structure',
        incharge_person: form.incharge_person || 'QA',
        contact: form.contact || '',
        request_time: form.request_time || new Date().toISOString(),
        contractor: form.contractor || 'GW',
        job_location: form.job_location || '',
        test_time: form.test_time || new Date().toISOString(),
        requirement: form.requirement || '',
        detail_description: form.detail_description || '',
        status: form.status || 'pending',
        ndt_type: form.ndt_type || 'UT',
        ndt_report_no: form.ndt_report_no,
        ndt_result: form.ndt_result,
        final_id: form.final_id as number
      } as any;
      if (editingId) {
        await ApiService.updateStructureNDTRequest(selectedProject!.id, editingId, payload);
      } else {
        try {
          const created = await ApiService.createStructureNDTRequest(selectedProject!.id, payload);
        } catch (err: any) {
          const detail = err?.response?.data?.detail;
          let msg = '';
          if (typeof detail === 'string') {
            msg = detail;
          } else if (Array.isArray(detail)) {
            msg = detail.map(d => d.msg || JSON.stringify(d)).join(', ');
          } else if (detail && typeof detail === 'object') {
            msg = JSON.stringify(detail);
          } else if (err?.message) {
            msg = err.message;
          }
          if (typeof msg === 'string' && msg.toLowerCase().includes('duplicate')) {
            setSnackMsg('NDT request already exists for this joint and method');
            setSnackSeverity('success');
            setSnackOpen(true);
          } else {
            throw err;
          }
        }
      }
      setOpen(false);
      setEditingId(null);
      load();
    } catch (e: any) {
      alert(e?.response?.data?.detail || 'Failed to create NDT request');
    }
  };

  const deleteDuplicateRequests = async () => {
    const extras: number[] = [];
    duplicateGroups.forEach(g => {
      g.ids.forEach(id => { if (id !== g.keepId) extras.push(id); });
    });
    if (!extras.length) return;
    try {
      for (const id of extras) {
        try { await ApiService.deleteStructureNDTRequest(selectedProject!.id, id); } catch {}
      }
      setSnackMsg(`Deleted ${extras.length} duplicate request${extras.length > 1 ? 's' : ''}`);
      setSnackSeverity('success');
      setSnackOpen(true);
      await load();
    } catch (e: any) {
      setSnackMsg(e?.response?.data?.detail || 'Failed to delete duplicates');
      setSnackSeverity('error');
      setSnackOpen(true);
    }
  };

  const onEdit = (r: NDTRequest) => {
    setForm({
      final_id: (r as any).final_id,
      contractor: r.contractor,
      department: r.department,
      requirement: r.requirement,
      ndt_type: r.ndt_type,
      ndt_report_no: (r as any).ndt_report_no,
      ndt_result: (r as any).ndt_result,
      request_time: r.request_time,
      test_time: r.test_time,
      system_no: r.system_no,
      line_no: r.line_no,
      spool_no: r.spool_no,
      joint_no: r.joint_no,
      weld_type: r.weld_type,
      welder_no: r.welder_no,
      weld_process: r.weld_process as any,
      weld_size: r.weld_size,
      detail_description: r.detail_description,
      status: r.status,
      inspection_category: r.inspection_category || 'type-I'
    });
    setEditingId(r.id);
    setOpen(true);
  };

  const onDelete = async (id: number) => {
    try {
      await ApiService.deleteStructureNDTRequest(selectedProject!.id, id);
      setSnackMsg('NDT request deleted');
      setSnackSeverity('success');
      setSnackOpen(true);
      load();
    } catch (e: any) {
      setSnackMsg(e?.response?.data?.detail || 'Failed to delete NDT request');
      setSnackSeverity('error');
      setSnackOpen(true);
    }
  };

  const openDeleteDialog = (row: NDTRequest) => {
    setDeleteRow(row);
    setDeleteOpen(true);
  };

  const confirmDelete = async () => {
    if (!deleteRow) return;
    setDeleteOpen(false);
    await onDelete(deleteRow.id);
    setDeleteRow(null);
  };

  const cancelDelete = () => {
    setDeleteOpen(false);
    setDeleteRow(null);
  };

  return (
    <Container maxWidth={false} sx={{ mt: 4, px: 2 }}>
      {!selectedProject ? (
        <Box sx={{ py: 6, textAlign: 'center' }}>
          <Typography>Please select a project first.</Typography>
        </Box>
      ) : (
        <>
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 4 }}>
            <Box sx={{ display: 'flex', alignItems: 'center' }}>
              <RequestQuote sx={{ fontSize: 40, mr: 2, color: 'primary.main' }} />
              <Box>
                <Typography variant="h4" component="h1" gutterBottom>
                  Structure NDT Requests
                </Typography>
                <Typography variant="subtitle1" component="p" color="textSecondary">
                  {selectedProject.name} ({selectedProject.code})
                </Typography>
              </Box>
            </Box>
            <Box>
              <Button variant="outlined" onClick={load} disabled={loading} sx={{ mr: 1 }}>Refresh</Button>
              {canEdit() && <Button variant="contained" onClick={() => setOpen(true)} sx={{ mr: 1 }}>New Request</Button>}
            </Box>
          </Box>

          {loadError && <ErrorState message={loadError} onRetry={load} />}
          {loading && rows.length === 0 && <LoadingState label="Loading NDT requests…" />}

          <Paper sx={{ mb: 3, boxShadow: 2 }}>
            <Box sx={{ px: 3, py: 2, display: 'flex', alignItems: 'center', gap: 2, flexWrap: 'wrap', borderBottom: '1px solid', borderBottomColor: 'grey.200' }}>
              <Typography variant="subtitle1" fontWeight="600" sx={{ mr: 2 }}>
                NDT Method Filter:
              </Typography>
              {methodOptions.map(m => (
                <Chip 
                  key={m} 
                  label={m} 
                  color={methodFilter === m ? 'primary' : 'default'} 
                  onClick={() => setMethodFilter(m)}
                  size="medium"
                  sx={{ fontWeight: methodFilter === m ? 600 : 400 }}
                />
              ))}
              <Box sx={{ flexGrow: 1 }} />
              <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
                <TextField select size="small" label="Contractor" value={bulk.contractor} onChange={e => setBulk({ ...bulk, contractor: e.target.value })} sx={{ minWidth: 180 }}>
                  {contractorOptions.map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
                </TextField>
                <TextField select size="small" label="Dept" value={bulk.department} onChange={e => setBulk({ ...bulk, department: e.target.value })} sx={{ minWidth: 130 }}>
                  {['structure','hull','ele','mech'].map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
                </TextField>
                <TextField select size="small" label="Requirement" value={bulk.requirement} onChange={e => setBulk({ ...bulk, requirement: e.target.value })} sx={{ minWidth: 170 }}>
                  {['full joint','partial'].map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
                </TextField>
                <TextField select size="small" label="Weld Process" value={bulk.weld_process} onChange={e => setBulk({ ...bulk, weld_process: e.target.value })} sx={{ minWidth: 170 }}>
                  {['GTAW','SMAW','FCAW'].map(v => (<MenuItem key={v} value={v}>{v}</MenuItem>))}
                </TextField>
                <Button variant="contained" onClick={downloadCSV} disabled={filteredRequired.length === 0} sx={{ minWidth: 140 }}>Download CSV</Button>
                {canEdit() && <Button variant="contained" onClick={createSelected} disabled={!filteredRequired.some(e => selectedKeys.has(e.key))} sx={{ minWidth: 160 }}>Create Selected</Button>}
                {duplicateGroups.length > 0 && canEdit() && (
                  <Button variant="outlined" color="warning" onClick={deleteDuplicateRequests} sx={{ minWidth: 200 }}>Delete Duplicate Requests</Button>
                )}
              </Box>
            </Box>
            <Box sx={{ width: '100%', overflowX: 'auto', p: 1 }}>
              <NDTRequestsTable
                rows={filteredRequired}
                existingMap={existingMap}
                selectedKeys={selectedKeys}
                drafts={drafts}
                bulk={bulk}
                canEdit={canEdit}
                onToggleSelected={toggleSelected}
                onCreateFromFinal={createFromFinal}
                onDraftChange={setDraft}
              />
            </Box>
          </Paper>

          

          <NDTRequestFormDialog
            open={open}
            editing={editingId !== null}
            form={form}
            finalOptions={finalOptions}
            contractorOptions={contractorOptions}
            onChange={setForm}
            onCancel={() => setOpen(false)}
            onSubmit={submit}
          />
          <DeleteNDTRequestDialog
            open={deleteOpen}
            row={deleteRow}
            onCancel={cancelDelete}
            onConfirm={confirmDelete}
          />

          <Snackbar open={snackOpen} autoHideDuration={3000} onClose={() => setSnackOpen(false)} anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}>
            <Alert onClose={() => setSnackOpen(false)} severity={snackSeverity} sx={{ width: '100%' }}>
              {snackMsg}
            </Alert>
          </Snackbar>
        </>
      )}
    </Container>
  );
};

export default NDTRequests;
