import React from 'react';
import GlassCard from './ui/GlassCard';
import { Heart, Thermometer, Activity, Droplets } from 'lucide-react';

/**
 * VitalsCards.jsx
 * Displays live Heart Rate (MAX30105, hr=0 -> no finger), Temperature (DS18B20),
 * and AD8232 electrode lead contact status.
 */
export default function VitalsCards({
  hr,
  temp,
  spo2 = null,
  off1 = 0,
  off2 = 0,
  deviceActive = false,
  fallbackActive = false,
  source = null,
}) {
  const isReplay = Boolean(source && ['replay', 'synthetic_replay', 'simulated'].includes(source));
  const active = (deviceActive || fallbackActive) && !isReplay;

  const hrNoFinger = active && typeof hr === 'number' && hr === 0;
  const hrOutRange = active && typeof hr === 'number' && hr > 0 && (hr < 40 || hr > 130);
  const hrDisplay = isReplay || !active || hr == null ? '—' : hrNoFinger ? '0' : `${Math.round(hr)}`;
  const hrBadge = isReplay
    ? 'Not measured (replay)'
    : !active
    ? 'Offline'
    : hrNoFinger
    ? 'No finger'
    : hrOutRange
    ? 'Out of range'
    : 'Normal';
  const hrColor = isReplay || !active
    ? '#94a3b8'
    : hrNoFinger
    ? '#f59e0b'
    : hrOutRange
    ? '#FF6B6B'
    : '#2ECC71';

  const hasTemp = active && typeof temp === 'number';
  const hasSpo2 = active && typeof spo2 === 'number' && spo2 > 0;
  const spo2Display = isReplay ? '—' : hasSpo2 ? `${Math.round(spo2)}` : '—';
  const spo2Badge = isReplay
    ? 'Not measured (replay)'
    : !active
    ? 'Offline'
    : hasSpo2
    ? (spo2 < 92 ? 'Low' : 'Normal')
    : hrNoFinger
    ? 'No finger'
    : 'Measuring…';
  const spo2Color = isReplay || !active || !hasSpo2 ? '#94a3b8' : spo2 < 92 ? '#FF6B6B' : '#2ECC71';
  const tempOutRange = hasTemp && (temp < 30 || temp > 39);
  const tempDisplay = isReplay ? '—' : hasTemp ? temp.toFixed(1) : '—';
  const tempBadge = isReplay
    ? 'Not measured (replay)'
    : !active
    ? 'Offline'
    : !hasTemp
    ? 'Awaiting 1Hz'
    : tempOutRange
    ? 'Out of range'
    : 'Normal';
  const tempColor = isReplay || !active || !hasTemp ? '#94a3b8' : tempOutRange ? '#FF6B6B' : '#46f1c5';

  const anyOff = active && (Number(off1) === 1 || Number(off2) === 1);
  const leadColor = isReplay || !active ? '#94a3b8' : anyOff ? '#FF6B6B' : '#2ECC71';

  return (
    <div className="vitals-grid" data-testid="vitals-cards">
      <GlassCard className="vital-card">
        <div className="vital-header">
          <Heart size={18} style={{ color: hrColor }} />
          <span
            className="vital-status-badge"
            style={{
              color: hrColor,
              background: `${hrColor}18`,
              border: `1px solid ${hrColor}44`,
            }}
          >
            {hrBadge}
          </span>
        </div>
        <div className="vital-value" style={{ color: hrColor }} data-testid="vital-hr-value">
          {hrDisplay}
          <span className="vital-unit">BPM</span>
        </div>
        <div className="vital-label">Heart Rate (MAX30105 IR)</div>
      </GlassCard>

      <GlassCard className="vital-card">
        <div className="vital-header">
          <Droplets size={18} style={{ color: spo2Color }} />
          <span
            className="vital-status-badge"
            style={{
              color: spo2Color,
              background: `${spo2Color}18`,
              border: `1px solid ${spo2Color}44`,
            }}
          >
            {spo2Badge}
          </span>
        </div>
        <div className="vital-value" style={{ color: spo2Color }} data-testid="vital-spo2-value">
          {spo2Display}
          <span className="vital-unit">%</span>
        </div>
        <div className="vital-label">SpO2 (MAX30105 red+IR, experimental)</div>
      </GlassCard>

      <GlassCard className="vital-card">
        <div className="vital-header">
          <Thermometer size={18} style={{ color: tempColor }} />
          <span
            className="vital-status-badge"
            style={{
              color: tempColor,
              background: `${tempColor}18`,
              border: `1px solid ${tempColor}44`,
            }}
          >
            {tempBadge}
          </span>
        </div>
        <div className="vital-value" style={{ color: tempColor }} data-testid="vital-temp-value">
          {tempDisplay}
          <span className="vital-unit">°C</span>
        </div>
        <div className="vital-label">Skin / Probe Temp (DS18B20)</div>
      </GlassCard>

      <GlassCard className="vital-card">
        <div className="vital-header">
          <Activity size={18} style={{ color: leadColor }} />
          <span
            className="vital-status-badge"
            style={{
              color: leadColor,
              background: `${leadColor}18`,
              border: `1px solid ${leadColor}44`,
            }}
          >
            {isReplay ? 'n/a (replay)' : !active ? 'Offline' : anyOff ? 'Leads Off' : 'Contact OK'}
          </span>
        </div>
        <div
          style={{
            display: 'flex',
            gap: '12px',
            marginTop: '6px',
            fontFamily: 'Roboto Mono, monospace',
            fontSize: '12px',
          }}
        >
          <span style={{ color: isReplay || !active ? '#94a3b8' : Number(off1) === 1 ? '#FF6B6B' : '#2ECC71' }}>
            CH1: {isReplay ? 'n/a' : !active ? '—' : Number(off1) === 1 ? 'electrode off' : 'OK'}
          </span>
          <span style={{ color: isReplay || !active ? '#94a3b8' : Number(off2) === 1 ? '#FF6B6B' : '#2ECC71' }}>
            CH2: {isReplay ? 'n/a' : !active ? '—' : Number(off2) === 1 ? 'electrode off' : 'OK'}
          </span>
        </div>
        <div className="vital-label" style={{ marginTop: '8px' }}>
          Electrode Contact (LO+ / LO-)
        </div>
      </GlassCard>
    </div>
  );
}

