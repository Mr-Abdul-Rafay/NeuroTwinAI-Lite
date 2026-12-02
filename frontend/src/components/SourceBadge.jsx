import React from 'react';

const BADGE_STYLES = {
  LIVE: {
    color: '#4ADE80',
    bg: 'rgba(16, 185, 129, 0.14)',
    border: 'rgba(74, 222, 128, 0.36)',
    dot: '#4ADE80',
  },
  REPLAY: {
    color: '#60A5FA',
    bg: 'rgba(59, 130, 246, 0.14)',
    border: 'rgba(96, 165, 250, 0.38)',
    dot: '#60A5FA',
  },
  SYNTHETIC: {
    color: '#C4B5FD',
    bg: 'rgba(139, 92, 246, 0.15)',
    border: 'rgba(167, 139, 250, 0.38)',
    dot: '#A78BFA',
  },
  SIMULATED: {
    color: '#FCD34D',
    bg: 'rgba(245, 158, 11, 0.14)',
    border: 'rgba(251, 191, 36, 0.38)',
    dot: '#F59E0B',
  },
  'NO DEVICE': {
    color: '#CBD5E1',
    bg: 'rgba(148, 163, 184, 0.11)',
    border: 'rgba(148, 163, 184, 0.28)',
    dot: '#EF4444',
  },
};

export function resolveSourceLabel({
  source,
  lastSeen,
  deviceOnline = true,
  fallbackSimulated = false,
  nowMs,
}) {
  const refNow = typeof nowMs === 'number' ? nowMs : Date.now();
  const hasRecentFrame = Boolean(
    deviceOnline !== false &&
      typeof lastSeen === 'number' &&
      refNow - lastSeen <= 3000
  );

  if (!hasRecentFrame) {
    return fallbackSimulated ? 'SIMULATED' : 'NO DEVICE';
  }

  if (source === 'live') return 'LIVE';
  if (source === 'replay') return 'REPLAY';
  if (source === 'synthetic_replay' || source === 'synthetic') return 'SYNTHETIC';
  if (source === 'simulated') return 'SIMULATED';
  return 'NO DEVICE';
}

export default function SourceBadge({
  source,
  lastSeen,
  deviceOnline = true,
  fallbackSimulated = false,
  nowMs,
}) {
  const label = resolveSourceLabel({
    source,
    lastSeen,
    deviceOnline,
    fallbackSimulated,
    nowMs,
  });
  const theme = BADGE_STYLES[label] || BADGE_STYLES['NO DEVICE'];
  const isStreaming = label !== 'NO DEVICE';

  return (
    <span
      data-testid="source-badge"
      data-source-label={label}
      role="status"
      aria-label={`Telemetry source: ${label}`}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '6px',
        padding: '4px 10px',
        borderRadius: '999px',
        fontFamily: "ui-monospace, 'Cascadia Code', 'SFMono-Regular', Menlo, Consolas, monospace",
        fontSize: '11px',
        fontWeight: 700,
        letterSpacing: '0.06em',
        color: theme.color,
        background: theme.bg,
        border: `1px solid ${theme.border}`,
        whiteSpace: 'nowrap',
      }}
    >
      <span
        className={isStreaming ? 'dt-badge-dot--pulse' : undefined}
        aria-hidden="true"
        style={{
          width: '7px',
          height: '7px',
          borderRadius: '50%',
          background: theme.dot,
          boxShadow: isStreaming ? `0 0 8px ${theme.dot}` : 'none',
        }}
      />
      {label}
    </span>
  );
}

