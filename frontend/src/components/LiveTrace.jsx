import React, { useEffect, useRef, useState } from 'react';

/**
 * LiveTrace.jsx
 * Canvas-based auto-scaled waveform trace reading from a 4-second Float32Array ring buffer ref.
 * Shows "electrode off" instead of a signal line whenever off === 1.
 */
export default function LiveTrace({
  channelKey = 'ch1',
  label = 'Channel 1',
  color = '#46f1c5',
  off = 0,
  buffersRef,
  deviceActive = false,
  fallbackActive = false,
}) {
  const canvasRef = useRef(null);
  const [scaleLabel, setScaleLabel] = useState('— mV');
  const isElectrodeOff = Number(off) === 1;

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const canvas = canvasRef.current;
    if (!canvas) return undefined;

    let rafId = null;
    let frameCounter = 0;

    const renderFrame = () => {
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const dpr = window.devicePixelRatio || 1;
      const rect = canvas.getBoundingClientRect();
      const width = Math.max(200, Math.floor(rect.width || 560));
      const height = Math.max(90, Math.floor(rect.height || 130));

      if (canvas.width !== width * dpr || canvas.height !== height * dpr) {
        canvas.width = width * dpr;
        canvas.height = height * dpr;
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, width, height);

      // Subtle background grid
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.04)';
      ctx.lineWidth = 1;
      for (let gy = 1; gy < 4; gy += 1) {
        const y = (height / 4) * gy;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(width, y);
        ctx.stroke();
      }
      for (let gx = 1; gx < 8; gx += 1) {
        const x = (width / 8) * gx;
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, height);
        ctx.stroke();
      }

      // Baseline
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.09)';
      ctx.beginPath();
      ctx.moveTo(0, height / 2);
      ctx.lineTo(width, height / 2);
      ctx.stroke();

      // Do not draw waveform line if electrode off or inactive
      if (isElectrodeOff || (!deviceActive && !fallbackActive)) {
        ctx.restore();
        rafId = window.requestAnimationFrame(renderFrame);
        return;
      }

      const ring = buffersRef?.current;
      const arr = ring ? ring[channelKey] : null;
      const count = ring ? ring.count : 0;
      const cap = ring ? ring.capacity : 0;
      const writeIdx = ring ? ring.writeIdx : 0;

      if (!arr || count < 2 || cap < 2) {
        ctx.restore();
        rafId = window.requestAnimationFrame(renderFrame);
        return;
      }

      const startIdx = (writeIdx - count + cap) % cap;
      let sum = 0;
      for (let i = 0; i < count; i += 1) {
        sum += arr[(startIdx + i) % cap];
      }
      const mean = sum / count;

      let maxAbs = 0.01;
      for (let i = 0; i < count; i += 1) {
        const centered = Math.abs(arr[(startIdx + i) % cap] - mean);
        if (centered > maxAbs) maxAbs = centered;
      }
      const halfSpan = maxAbs * 1.18;

      frameCounter += 1;
      if (frameCounter % 15 === 0) {
        setScaleLabel(`±${halfSpan.toFixed(2)} mV`);
      }

      ctx.strokeStyle = color;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      const padY = 10;
      const plotH = height - padY * 2;
      for (let i = 0; i < count; i += 1) {
        const val = arr[(startIdx + i) % cap] - mean;
        const x = (i / (count - 1)) * width;
        const norm = (val / halfSpan) * 0.5;
        const y = height / 2 - norm * plotH;
        if (i === 0) {
          ctx.moveTo(x, y);
        } else {
          ctx.lineTo(x, y);
        }
      }
      ctx.stroke();

      ctx.restore();
      rafId = window.requestAnimationFrame(renderFrame);
    };

    rafId = window.requestAnimationFrame(renderFrame);
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [channelKey, color, isElectrodeOff, deviceActive, fallbackActive, buffersRef]);

  return (
    <div
      data-testid={`live-trace-${channelKey}`}
      style={{
        background: 'rgba(10, 10, 18, 0.65)',
        border: '1px solid rgba(255, 255, 255, 0.07)',
        borderRadius: '10px',
        padding: '10px 12px',
        display: 'flex',
        flexDirection: 'column',
        gap: '6px',
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          fontSize: '12px',
        }}
      >
        <span style={{ fontWeight: 600, color }}>
          {label}
        </span>
        <span
          style={{
            fontFamily: 'Roboto Mono, monospace',
            fontSize: '11px',
            color: isElectrodeOff ? '#FF6B6B' : 'rgba(255,255,255,0.45)',
          }}
        >
          {isElectrodeOff ? 'LO+ / LO- HIGH' : deviceActive || fallbackActive ? `4s · ${scaleLabel}` : 'Idle'}
        </span>
      </div>

      <div style={{ position: 'relative', width: '100%', height: '130px' }}>
        <canvas
          ref={canvasRef}
          style={{ width: '100%', height: '100%', display: 'block', borderRadius: '6px' }}
        />

        {isElectrodeOff && (
          <div
            data-testid={`electrode-off-${channelKey}`}
            style={{
              position: 'absolute',
              inset: 0,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              background: 'rgba(239, 68, 68, 0.08)',
              border: '1px dashed rgba(239, 68, 68, 0.35)',
              borderRadius: '6px',
              color: '#f87171',
              fontFamily: 'Roboto Mono, monospace',
              fontSize: '13px',
              fontWeight: 700,
              letterSpacing: '0.04em',
              textTransform: 'lowercase',
            }}
          >
            electrode off
          </div>
        )}

        {!isElectrodeOff && !deviceActive && !fallbackActive && (
          <div
            style={{
              position: 'absolute',
              inset: 0,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: 'rgba(255, 255, 255, 0.32)',
              fontFamily: 'Roboto Mono, monospace',
              fontSize: '12px',
            }}
          >
            No active telemetry stream
          </div>
        )}
      </div>
    </div>
  );
}

