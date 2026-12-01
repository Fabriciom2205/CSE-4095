const fieldLabels: Record<string, string> = {
  start: 'Start date', end: 'End date', strategy: 'Strategy', symbols: 'Symbols',
  lookback_sessions: 'Lookback', top_n: 'Number of selections', initial_cash: 'Starting cash',
  allocation_fraction: 'Allocation', stop_loss_fraction: 'Stop loss', snapshot_id: 'Saved snapshot ID',
};

export function apiErrorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (!Array.isArray(detail)) return fallback;
  const messages = detail.flatMap(issue => {
    if (!issue || typeof issue.msg !== 'string') return [];
    const path = Array.isArray(issue.loc) ? issue.loc : [];
    const field = [...path].reverse().find(part => typeof part === 'string' && part !== 'body');
    const label = typeof field === 'string' ? fieldLabels[field] ?? field.replaceAll('_', ' ') : '';
    const message = issue.msg.replace(/^Value error, /, '');
    return [label ? `${label}: ${message}` : message];
  });
  return [...new Set(messages)].join(' · ') || fallback;
}
