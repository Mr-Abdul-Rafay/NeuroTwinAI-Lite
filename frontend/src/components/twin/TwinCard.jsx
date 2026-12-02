import React from 'react';

/**
 * TwinCard.jsx
 * Pure presentational glass card with consistent clinical header pattern:
 * icon pill, small-caps title, and optional right-hand chip/badge.
 */
export default function TwinCard({
  icon: Icon,
  iconTone = 'cyan',
  title,
  badge = null,
  muted = false,
  className = '',
  children,
  ...rest
}) {
  const iconClass =
    iconTone === 'violet'
      ? 'dt-card-icon dt-card-icon--violet'
      : iconTone === 'neutral'
      ? 'dt-card-icon dt-card-icon--neutral'
      : 'dt-card-icon';

  return (
    <section
      className={`dt-card ${muted ? 'dt-card--stale' : ''} ${className}`.trim()}
      {...rest}
    >
      {(title || badge) && (
        <header className="dt-card-header">
          <div className="dt-card-title-group">
            {Icon && (
              <span className={iconClass} aria-hidden="true">
                <Icon size={14} />
              </span>
            )}
            {title && <h2 className="dt-card-title">{title}</h2>}
          </div>
          {badge}
        </header>
      )}
      {children}
    </section>
  );
}
