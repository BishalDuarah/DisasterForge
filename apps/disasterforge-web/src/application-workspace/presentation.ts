// Shared presentation helpers for the Application Workspace.
// Small utilities: formatting, status treatment, and HTTP error mapping.

// ---------------------------------------------------------------------------
// Status visual treatment (uses the backend status values verbatim)
// ---------------------------------------------------------------------------

const STATUS_TREATMENT: Record<string, string> = {
  GENERATED: 'bg-emerald-950/40 border-emerald-900/30 text-emerald-400',
  RUNNING: 'bg-blue-950/40 border-blue-900/30 text-blue-400',
  FAILED: 'bg-red-950/40 border-red-900/30 text-red-400',
  DRAFT: 'bg-slate-800 border-slate-700 text-slate-300',
  APPROVED: 'bg-emerald-950/40 border-emerald-900/30 text-emerald-400',
  REJECTED: 'bg-red-950/40 border-red-900/30 text-red-400',
};

const STATUS_DOT: Record<string, string> = {
  GENERATED: 'bg-emerald-500',
  RUNNING: 'bg-blue-500 animate-pulse',
  FAILED: 'bg-red-500',
  DRAFT: 'bg-slate-500',
  APPROVED: 'bg-emerald-500',
  REJECTED: 'bg-red-500',
};

export function statusClass(status: string): string {
  return STATUS_TREATMENT[status] ?? 'bg-slate-800 border-slate-700 text-slate-300';
}

export function statusDotClass(status: string): string {
  return STATUS_DOT[status] ?? 'bg-slate-500';
}

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return 'N/A';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'N/A';
  return date.toLocaleString();
}

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return 'N/A';
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}

export function shortId(value: string | null | undefined): string {
  if (!value) return '—';
  return value.length > 12 ? `${value.slice(0, 8)}…${value.slice(-4)}` : value;
}

export function pluralize(count: number, singular: string, plural?: string): string {
  return count === 1 ? singular : (plural ?? `${singular}s`);
}

// ---------------------------------------------------------------------------
// HTTP error mapping to user-safe messages (no backend detail leakage)
// ---------------------------------------------------------------------------

export const HTTP_ERROR_MESSAGES: Record<number, string> = {
  401: 'Your session has expired. Please sign in again.',
  403: 'You do not have access to this project.',
  404: 'The requested application or generation was not found.',
  409: 'The application cannot be generated with the current project state.',
  400: 'The generation request could not be processed.',
  413: 'This artifact is too large to inspect.',
  415: 'This artifact is not readable as text.',
  422: 'The generation request could not be processed.',
  502: 'The generation service is temporarily unavailable.',
  503: 'The generation service is temporarily unavailable.',
};

export function safeErrorMessage(status: number | undefined, fallback: string): string {
  return HTTP_ERROR_MESSAGES[status ?? 0] ?? fallback;
}