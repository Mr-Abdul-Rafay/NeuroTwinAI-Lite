import React from 'react';
import { Info } from 'lucide-react';

/**
 * AsymmetryBar.jsx
 * Pure presentational diverging bar for frontal alpha asymmetry: ln(CH2) - ln(CH1).
 * Centred zero tick, -1 / +1 end ticks labelled Left / Right, glowing position marker,
 * and calm neutral chip when |asym| < 0.2. Preserves exact data-testid and required texts.
 */
export default function AsymmetryBar({
  hasCleanDualChannel = false,
  isStale = false,
  displayAsym = null,
  latestAsym = null,
  smoothedAsym = null,
  isDiffSmall = false,
}) {
  const showActive = !isStale && hasCleanDualChannel && displayAsym != null;
  const clamped = showActive ? Math.max(-1, Math.min(1, displayAsym)) : 0;
  const pctFromCenter = Math.abs(clamped) * 50;
  const markerLeftPct = 50 + clamped * 50;
  const isRightStronger = showActive && displayAsym > 0;

  return (
    <div className="dt-asym-panel">
      <div className="dt-asym-top">
        <span className="dt-asym-heading">α asym (ln CH2 − ln CH1)</span>
        {showActive ? (
          <span
            className={`dt-asym-big ${isRightStronger ? 'dt-asym-big--right' : ''}`}
            aria-label={`Smoothed alpha asymmetry ${displayAsym >= 0 ? '+' : ''}${displayAsym.toFixed(3)} log units`}
          >
            {`${displayAsym >= 0 ? '+' : ''}${displayAsym.toFixed(3)}`}
            <span className="dt-asym-unit">ln</span>
          </span>
        ) : (
          <span className="dt-asym-big dt-asym-big--muted">—</span>
        )}
      </div>

      {showActive ? (
        <>
          <div className="dt-asym-track-wrap">
            <div
              data-testid="twin-alpha-asym-bar"
              role="meter"
              aria-label="Frontal alpha asymmetry diverging bar from -1 Left to +1 Right"
              aria-valuemin={-1}
              aria-valuemax={1}
              aria-valuenow={Number(displayAsym.toFixed(3))}
              className="dt-asym-track"
            >
              <span className="dt-asym-tick-end dt-asym-tick-end--left" aria-hidden="true" />
              <span className="dt-asym-tick-end dt-asym-tick-end--right" aria-hidden="true" />
              <span className="dt-asym-tick-center" aria-hidden="true" />
              {displayAsym < 0 ? (
                <span
                  className="dt-asym-fill-left"
                  style={{ width: `${pctFromCenter}%` }}
                  aria-hidden="true"
                />
              ) : (
                <span
                  className="dt-asym-fill-right"
                  style={{ width: `${pctFromCenter}%` }}
                  aria-hidden="true"
                />
              )}
              <span
                className={`dt-asym-marker ${isRightStronger ? 'dt-asym-marker--right' : ''}`}
                style={{ left: `${markerLeftPct}%` }}
                aria-hidden="true"
              />
            </div>
          </div>

          <div className="dt-asym-scale">
            <span>−1.0 Left</span>
            <span>0</span>
            <span>+1.0 Right</span>
          </div>

          <div className="dt-asym-subrow">
            <span>
              Latest:{' '}
              <strong>
                {latestAsym != null ? `${latestAsym >= 0 ? '+' : ''}${latestAsym.toFixed(3)}` : '—'}
              </strong>
            </span>
            <span>
              Smoothed:{' '}
              <strong>
                {smoothedAsym != null ? `${smoothedAsym >= 0 ? '+' : ''}${smoothedAsym.toFixed(3)}` : '—'}
              </strong>
            </span>
          </div>

          {isDiffSmall && (
            <div className="dt-neutral-chip" role="note">
              <Info size={12} style={{ flexShrink: 0 }} aria-hidden="true" />
              <span>difference small — no lateralisation claimed (display heuristic, |asym| &lt; 0.2)</span>
            </div>
          )}
        </>
      ) : (
        <div
          data-testid="twin-alpha-asym-bar"
          data-state="no-data"
          role="status"
          aria-label="Alpha asymmetry excluded, awaiting clean dual-channel window"
          className="dt-asym-nodata"
        >
          <span>Excluded (awaiting clean dual-channel window)</span>
        </div>
      )}

      <div className="dt-sign-note">
        Sign convention: negative = left stronger, positive = right stronger
      </div>
    </div>
  );
}
