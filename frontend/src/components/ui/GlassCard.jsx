import React from 'react';

export default function GlassCard({ children, className = '', style = {}, onClick, ...rest }) {
  return (
    <div
      className={`glass-card ${className}`}
      style={style}
      onClick={onClick}
      {...rest}
    >
      {children}
    </div>
  );
}
