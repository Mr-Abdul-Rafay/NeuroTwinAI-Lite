import React from 'react';
import GlassCard from './ui/GlassCard';

const BAND_META = [
  { key: 'delta', name: 'Delta', range: '1–4 Hz' },
  { key: 'theta', name: 'Theta', range: '4–8 Hz' },
  { key: 'alpha', name: 'Alpha', range: '8–12 Hz' },
  { key: 'beta', name: 'Beta', range: '13–30 Hz' },
];

/**
 * BandPowerPanel.jsx
 * Side-by-side left (ch1) vs right (ch2) spectral band power bars + 30 s window quality.
 * Strictly avoids labelling chest ECG as EEG when mode === 'ecg_check'.
 */
export default function BandPowerPanel({
  bands,
  quality,
  mode = 'ecg_check',
  off1 = 0,
  off2 = 0,
  source = null,
}) {
  const isReplay = mode === 'replay' || ['replay', 'synthetic_replay'].includes(source);
  const isEcgCheck = !isReplay && mode === 'ecg_check';
  const heading = isReplay
    ? 'Frontal Band Power — Replay'
    : isEcgCheck
    ? 'Spectral Band Power — ECG check'
    : 'Frontal Band Power (Left vs Right)';
  const subtitle = isReplay
    ? '2 s Welch PSD windows · Frontal EEG replay (Fp1 / Fp2)'
    : isEcgCheck
    ? '2 s Welch PSD windows · ECG check verification mode'
    : '2 s Welch PSD windows · channel 1 = LEFT forehead vs channel 2 = RIGHT forehead';

  const ch1 = bands?.ch1 || null;
  const ch2 = bands?.ch2 || null;
  const asym = bands?.asym || null;
  const effectiveQuality =
    typeof quality === 'number'
      ? quality
      : typeof bands?.quality === 'number'
      ? bands.quality
      : null;

  const maxPower = Math.max(
    1e-6,
    ...BAND_META.flatMap(({ key }) => [
      typeof ch1?.[key] === 'number' ? ch1[key] : 0,
      typeof ch2?.[key] === 'number' ? ch2[key] : 0,
    ])
  );

  const ALPHA_POWER_FLOOR = 1e-4;
  const ch1Alpha = typeof ch1?.alpha === 'number' ? ch1.alpha : 0;
  const ch2Alpha = typeof ch2?.alpha === 'number' ? ch2.alpha : 0;
  const ch1Artifact = ch1?.good === false;
  const ch2Artifact = ch2?.good === false;
  const ch1Excluded = Number(off1) === 1 || ch1Artifact || ch1Alpha < ALPHA_POWER_FLOOR;
  const ch2Excluded = Number(off2) === 1 || ch2Artifact || ch2Alpha < ALPHA_POWER_FLOOR;
  const rawAlphaAsym =
    typeof asym?.alpha_asym === 'number'
      ? asym.alpha_asym
      : typeof asym?.alpha === 'number'
      ? asym.alpha
      : null;
  const alphaAsym =
    !ch1Excluded &&
    !ch2Excluded &&
    rawAlphaAsym != null &&
    Math.abs(rawAlphaAsym) <= 5.0
      ? rawAlphaAsym
      : null;

  const rawLatest = typeof asym?.alpha_asym_latest === 'number' ? asym.alpha_asym_latest : rawAlphaAsym;
  const rawSmoothed = typeof asym?.alpha_asym_smoothed === 'number' ? asym.alpha_asym_smoothed : rawAlphaAsym;
  const cleanWindowsCount = typeof asym?.n_clean_windows === 'number' ? asym.n_clean_windows : (alphaAsym != null ? 1 : 0);
  const latestAsym = alphaAsym != null && rawLatest != null && Math.abs(rawLatest) <= 5.0 ? rawLatest : null;
  const smoothedAsym = alphaAsym != null && rawSmoothed != null && Math.abs(rawSmoothed) <= 5.0 ? rawSmoothed : null;
  const displayAsym = smoothedAsym ?? latestAsym;
  const isDiffSmall = displayAsym != null && Math.abs(displayAsym) < 0.2;

  const qualityPct =
    effectiveQuality != null ? `${Math.round(effectiveQuality * 100)}%` : '—';
  const qualityColor =
    effectiveQuality == null
      ? '#94a3b8'
      : effectiveQuality >= 0.8
      ? '#2ECC71'
      : effectiveQuality >= 0.5
      ? '#f59e0b'
      : '#FF6B6B';

  return (
    <GlassCard data-testid="band-power-panel">
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'flex-start',
          gap: '12px',
          flexWrap: 'wrap',
          marginBottom: '14px',
        }}
      >
        <div>
          <h3 className="section-heading" style={{ margin: 0 }}>
            {heading}
          </h3>
          <p style={{ fontSize: '12px', color: 'rgba(255,255,255,0.45)', marginTop: '3px' }}>
            {subtitle}
          </p>
        </div>

        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '8px',
            fontFamily: 'Roboto Mono, monospace',
            fontSize: '11px',
          }}
        >
          <span style={{ color: 'rgba(255,255,255,0.45)' }}>30s QUALITY:</span>
          <span
            data-testid="band-quality-badge"
            style={{
              padding: '3px 9px',
              borderRadius: '999px',
              color: qualityColor,
              background: `${qualityColor}18`,
              border: `1px solid ${qualityColor}44`,
              fontWeight: 700,
            }}
          >
            {qualityPct}
          </span>
        </div>
      </div>

      <div
        style={{
          display: 'flex',
          gap: '16px',
          marginBottom: '12px',
          fontSize: '11px',
          fontFamily: 'Roboto Mono, monospace',
        }}
      >
        <span style={{ color: '#46f1c5' }}>
          ■ {isReplay ? 'Channel 1 = LEFT forehead / Fp1 (Replay)' : isEcgCheck ? 'CH1 (ECG check)' : 'Channel 1 = LEFT forehead'}{' '}
          {Number(off1) === 1 ? '— electrode off' : ch1?.good === false ? `— ${ch1.reason}` : ''}
        </span>
        <span style={{ color: '#4A90D9' }}>
          ■ {isReplay ? 'Channel 2 = RIGHT forehead / Fp2 (Replay)' : isEcgCheck ? 'CH2 (ECG check)' : 'Channel 2 = RIGHT forehead'}{' '}
          {Number(off2) === 1 ? '— electrode off' : ch2?.good === false ? `— ${ch2.reason}` : ''}
        </span>
      </div>

      <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
        {BAND_META.map(({ key, name, range }) => {
          const v1 = !ch1Excluded && typeof ch1?.[key] === 'number' ? ch1[key] : null;
          const v2 = !ch2Excluded && typeof ch2?.[key] === 'number' ? ch2[key] : null;
          const pct1 = v1 != null ? Math.min(100, Math.max(2, (v1 / maxPower) * 100)) : 0;
          const pct2 = v2 != null ? Math.min(100, Math.max(2, (v2 / maxPower) * 100)) : 0;

          return (
            <div
              key={key}
              data-testid={`band-row-${key}`}
              style={{
                background: 'rgba(255,255,255,0.02)',
                border: '1px solid rgba(255,255,255,0.05)',
                borderRadius: '8px',
                padding: '8px 12px',
              }}
            >
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  fontSize: '12px',
                  marginBottom: '6px',
                }}
              >
                <span style={{ fontWeight: 600, color: '#e4e1e9' }}>
                  {name}{' '}
                  <span style={{ color: 'rgba(255,255,255,0.4)', fontWeight: 400 }}>
                    ({range})
                  </span>
                </span>
                <span
                  style={{
                    fontFamily: 'Roboto Mono, monospace',
                    fontSize: '11px',
                    color: 'rgba(255,255,255,0.6)',
                  }}
                >
                  L: {v1 != null ? v1.toExponential(2) : 'off/bad'} · R:{' '}
                  {v2 != null ? v2.toExponential(2) : 'off/bad'} mV²
                </span>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px' }}>
                <div
                  style={{
                    height: '8px',
                    background: 'rgba(255,255,255,0.05)',
                    borderRadius: '4px',
                    overflow: 'hidden',
                  }}
                >
                  <div
                    style={{
                      width: `${pct1}%`,
                      height: '100%',
                      background: '#46f1c5',
                      transition: 'width 0.25s ease',
                    }}
                  />
                </div>
                <div
                  style={{
                    height: '8px',
                    background: 'rgba(255,255,255,0.05)',
                    borderRadius: '4px',
                    overflow: 'hidden',
                  }}
                >
                  <div
                    style={{
                      width: `${pct2}%`,
                      height: '100%',
                      background: '#4A90D9',
                      transition: 'width 0.25s ease',
                    }}
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>

      <div
        data-testid="alpha-asymmetry-readout"
        style={{
          marginTop: '14px',
          paddingTop: '10px',
          borderTop: '1px solid rgba(255,255,255,0.06)',
          display: 'flex',
          flexDirection: 'column',
          gap: '8px',
          fontSize: '12px',
          fontFamily: 'Roboto Mono, monospace',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span style={{ color: 'rgba(255,255,255,0.6)' }}>
            Alpha Asymmetry ln(CH2) − ln(CH1):
          </span>
          <span style={{ color: displayAsym != null ? '#46f1c5' : '#f59e0b', fontWeight: 700 }}>
            {displayAsym != null
              ? `${displayAsym >= 0 ? '+' : ''}${displayAsym.toFixed(3)} (${
                  isDiffSmall ? 'Balanced' : displayAsym > 0 ? 'Right > Left' : 'Left > Right'
                })`
              : 'Excluded (awaiting clean dual-channel window)'}
          </span>
        </div>

        {displayAsym != null ? (
          <div>
            <div
              style={{
                position: 'relative',
                height: '10px',
                background: 'rgba(255,255,255,0.06)',
                borderRadius: '5px',
                overflow: 'hidden',
                margin: '4px 0',
              }}
            >
              <div
                style={{
                  position: 'absolute',
                  left: '50%',
                  top: 0,
                  bottom: 0,
                  width: '2px',
                  background: 'rgba(255,255,255,0.3)',
                  zIndex: 2,
                }}
              />
              {displayAsym < 0 ? (
                <div
                  style={{
                    position: 'absolute',
                    right: '50%',
                    top: 0,
                    bottom: 0,
                    width: `${Math.min(50, Math.abs(displayAsym) * 50)}%`,
                    background: '#46f1c5',
                    borderRadius: '4px 0 0 4px',
                    transition: 'width 0.25s ease',
                  }}
                />
              ) : (
                <div
                  style={{
                    position: 'absolute',
                    left: '50%',
                    top: 0,
                    bottom: 0,
                    width: `${Math.min(50, displayAsym * 50)}%`,
                    background: '#4A90D9',
                    borderRadius: '0 4px 4px 0',
                    transition: 'width 0.25s ease',
                  }}
                />
              )}
            </div>

            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                fontSize: '10px',
                color: 'rgba(255,255,255,0.4)',
              }}
            >
              <span>−1.0 (Left stronger)</span>
              <span>0 (Balanced)</span>
              <span>+1.0 (Right stronger)</span>
            </div>

            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                fontSize: '11px',
                color: 'rgba(255,255,255,0.55)',
                marginTop: '4px',
              }}
            >
              <span>
                Latest: {latestAsym != null ? `${latestAsym >= 0 ? '+' : ''}${latestAsym.toFixed(3)}` : '—'} · Smoothed: {smoothedAsym != null ? `${smoothedAsym >= 0 ? '+' : ''}${smoothedAsym.toFixed(3)}` : '—'} ({cleanWindowsCount} clean window{cleanWindowsCount === 1 ? '' : 's'})
              </span>
            </div>

            {isDiffSmall && (
              <div style={{ fontSize: '11px', color: '#fbbf24', marginTop: '2px' }}>
                difference small — no lateralisation claimed (display heuristic, |asym| &lt; 0.2)
              </div>
            )}
            <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.35)', marginTop: '2px' }}>
              Sign convention: negative = left stronger, positive = right stronger
            </div>
          </div>
        ) : (
          <div style={{ fontSize: '11px', color: '#f59e0b' }}>
            Excluded (awaiting clean dual-channel window)
          </div>
        )}
      </div>
    </GlassCard>
  );
}

