import React from 'react';
import {
  Alert,
  AlertTitle,
  Box,
  Button,
  CircularProgress,
  Typography,
} from '@mui/material';
import {
  Block as BlockIcon,
  Inbox as InboxIcon,
  VisibilityOff as ReadOnlyIcon,
} from '@mui/icons-material';

/**
 * Shared loading / empty / error / forbidden / read-only states.
 *
 * Screens used to implement these ad hoc (or silently swallow fetch errors).
 * Using one component per state keeps the wording, roles, and retry behaviour
 * consistent and gives every screen an accessible announcement.
 */

const centered = {
  display: 'flex',
  flexDirection: 'column' as const,
  alignItems: 'center',
  justifyContent: 'center',
  textAlign: 'center' as const,
  gap: 1,
  py: 6,
  px: 2,
};

export interface LoadingStateProps {
  /** Screen-reader and visible label, e.g. "Loading materials…". */
  label?: string;
  minHeight?: number | string;
}

export const LoadingState: React.FC<LoadingStateProps> = ({
  label = 'Loading…',
  minHeight = 200,
}) => (
  <Box sx={{ ...centered, minHeight }} role="status" aria-live="polite">
    <CircularProgress aria-label={label} />
    <Typography variant="body2" color="text.secondary">
      {label}
    </Typography>
  </Box>
);

export interface EmptyStateProps {
  title?: string;
  message?: React.ReactNode;
  action?: React.ReactNode;
  icon?: React.ReactNode;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  title = 'Nothing to show yet',
  message,
  action,
  icon,
}) => (
  <Box sx={centered} role="status">
    <Box sx={{ color: 'text.secondary', fontSize: 48, lineHeight: 1 }}>
      {icon ?? <InboxIcon fontSize="inherit" aria-hidden />}
    </Box>
    <Typography variant="h6" component="p">
      {title}
    </Typography>
    {message && (
      <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 480 }}>
        {message}
      </Typography>
    )}
    {action}
  </Box>
);

export interface ErrorStateProps {
  title?: string;
  message?: React.ReactNode;
  onRetry?: () => void;
  retryLabel?: string;
}

export const ErrorState: React.FC<ErrorStateProps> = ({
  title = 'Something went wrong',
  message = 'The data could not be loaded. Please try again.',
  onRetry,
  retryLabel = 'Retry',
}) => (
  <Box sx={{ py: 4 }}>
    <Alert
      severity="error"
      role="alert"
      action={
        onRetry ? (
          <Button color="inherit" size="small" onClick={onRetry}>
            {retryLabel}
          </Button>
        ) : undefined
      }
    >
      <AlertTitle>{title}</AlertTitle>
      {message}
    </Alert>
  </Box>
);

export interface ForbiddenStateProps {
  title?: string;
  message?: React.ReactNode;
}

export const ForbiddenState: React.FC<ForbiddenStateProps> = ({
  title = 'Access denied',
  message = 'You do not have access to this project. Ask an administrator to assign it to you.',
}) => (
  <Box sx={centered} role="alert">
    <BlockIcon color="error" sx={{ fontSize: 48 }} aria-hidden />
    <Typography variant="h6" component="p">
      {title}
    </Typography>
    <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 480 }}>
      {message}
    </Typography>
  </Box>
);

export interface ReadOnlyBannerProps {
  message?: React.ReactNode;
}

export const ReadOnlyBanner: React.FC<ReadOnlyBannerProps> = ({
  message = 'Viewer access: you can browse this data but not change it.',
}) => (
  <Alert severity="info" icon={<ReadOnlyIcon aria-hidden />} sx={{ mb: 2 }}>
    {message}
  </Alert>
);
