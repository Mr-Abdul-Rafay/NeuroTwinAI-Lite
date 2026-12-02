import React from 'react';

/**
 * OrientationGizmo.jsx
 * Tidy corner RAS+ reference gizmo card rendered over the 3D stage.
 * Keeps exact anatomical axis wording (L/R, A/P, S/I) without backdrop-filter blur.
 */
export default function OrientationGizmo() {
  return (
    <div
      data-testid="orientation-gizmo"
      className="dt-gizmo"
      aria-label="Canonical RAS+ anatomical orientation reference"
    >
      <svg
        width="38"
        height="38"
        viewBox="0 0 40 40"
        fill="none"
        aria-hidden="true"
        style={{ flexShrink: 0 }}
      >
        {/* Superior (+Z) vertical axis */}
        <line x1="20" y1="22" x2="20" y2="7" stroke="#2DD4BF" strokeWidth="1.6" strokeLinecap="round" />
        <text x="20" y="5.5" fill="#2DD4BF" fontSize="6.5" fontWeight="700" textAnchor="middle" fontFamily="monospace">
          S
        </text>
        {/* Left/Right (X) horizontal axis */}
        <line x1="7" y1="22" x2="33" y2="22" stroke="#22D3EE" strokeWidth="1.5" strokeLinecap="round" />
        <text x="3.5" y="24.2" fill="#CBD5E1" fontSize="6.5" fontWeight="700" textAnchor="middle" fontFamily="monospace">
          L
        </text>
        <text x="36.5" y="24.2" fill="#22D3EE" fontSize="6.5" fontWeight="700" textAnchor="middle" fontFamily="monospace">
          R
        </text>
        {/* Anterior/Posterior (Y) depth axis */}
        <line x1="20" y1="22" x2="12" y2="31" stroke="#C4B5FD" strokeWidth="1.5" strokeLinecap="round" />
        <text x="9.5" y="36.5" fill="#C4B5FD" fontSize="6.5" fontWeight="700" textAnchor="middle" fontFamily="monospace">
          A
        </text>
        <circle cx="20" cy="22" r="2.2" fill="#F1F5F9" />
      </svg>

      <div>
        <div className="dt-gizmo-title">ORIENTATION (RAS+)</div>
        <div className="dt-gizmo-grid">
          <span className="dt-gizmo-axis">X (L/R)</span>
          <span className="dt-gizmo-val">−Left / +Right</span>
          <span className="dt-gizmo-axis">Y (A/P)</span>
          <span className="dt-gizmo-val">−Post / +Ant</span>
          <span className="dt-gizmo-axis">Z (S/I)</span>
          <span className="dt-gizmo-val">−Inf / +Sup</span>
        </div>
      </div>
    </div>
  );
}
