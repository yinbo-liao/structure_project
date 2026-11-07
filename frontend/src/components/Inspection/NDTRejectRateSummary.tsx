import React from 'react';
import { Box, Paper, Typography } from '@mui/material';

/** One method's reject-rate figures; joint- and length-based methods fill different fields. */
export interface NDTRejectStats {
  mode?: 'joint' | 'length';
  totalJoints?: number;
  rejectedJoints?: number;
  totalLength?: number;
  rejectedLength?: number;
  rejectRate?: number;
  measurement?: string;
}

export interface NDTRejectRateSummaryProps {
  rates: Record<string, NDTRejectStats>;
}

/**
 * Presentational reject-rate summary for the NDT status screen (split out of
 * NDTStatus.tsx). Renders nothing until at least one method has figures.
 */
export const NDTRejectRateSummary: React.FC<NDTRejectRateSummaryProps> = ({ rates }) => {
  if (Object.keys(rates).length === 0) return null;

  return (
    <Box sx={{ mb: 2 }}>
      <Paper sx={{ p: 2, bgcolor: 'info.light' }}>
        <Typography variant="h6" component="h2" gutterBottom>NDT Reject Rate Summary</Typography>
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 2 }}>
          {Object.entries(rates).map(([method, stats]) => {
            const isJointMethod = stats.mode === 'joint';
            const totalLabel = isJointMethod
              ? `Total Joints: ${stats.totalJoints || 0}`
              : `Total Length: ${Number(stats.totalLength || 0).toFixed(1)} mm`;
            const rejectedLabel = isJointMethod
              ? `Rejected: ${stats.rejectedJoints || 0} joints`
              : `Rejected: ${Number(stats.rejectedLength || 0).toFixed(1)} mm`;
            const rateValue = Number(stats.rejectRate || 0);
            const measurementUnit = stats.measurement || (isJointMethod ? 'joints' : 'mm');

            return (
              <Box key={method} sx={{
                p: 1.5,
                border: '1px solid',
                borderColor: 'divider',
                borderRadius: 1,
                minWidth: 160,
                backgroundColor: 'background.paper'
              }}>
                <Typography variant="subtitle1" fontWeight="bold">{method}</Typography>
                <Typography variant="caption" color="text.secondary">
                  {isJointMethod ? 'Joint-based' : 'Length-based'} ({measurementUnit})
                </Typography>
                <Typography variant="body2" sx={{ mt: 0.5 }}>{totalLabel}</Typography>
                <Typography variant="body2" color="error">{rejectedLabel}</Typography>
                <Typography variant="body2" color={rateValue > 5 ? 'error' : 'success'} fontWeight="bold">
                  Reject Rate: {rateValue.toFixed(1)}%
                </Typography>
              </Box>
            );
          })}
        </Box>
        <Typography variant="caption" sx={{ mt: 1, display: 'block' }}>
          Reject Rate Calculation: For length-based methods (RT, UT, MPI, PT) = (Rejected Length / Total Weld Length) × 100%
          <br />
          For joint-based methods (PMI, FT) = (Rejected Joints / Total Joints) × 100%
        </Typography>
      </Paper>
    </Box>
  );
};
