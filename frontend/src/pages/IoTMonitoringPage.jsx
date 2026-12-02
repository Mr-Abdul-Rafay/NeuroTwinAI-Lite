import React, { useState, useEffect, useRef } from 'react';
import GlassCard from '../components/ui/GlassCard';
import LiveTrace from '../components/LiveTrace';
import VitalsCards from '../components/VitalsCards';
import BandPowerPanel from '../components/BandPowerPanel';
import SourceBadge from '../components/SourceBadge';
import useLiveTelemetry from '../hooks/useLiveTelemetry';
import { usePatient } from '../context/PatientContext';
import usePatientStore from '../store/patientStore';
import api from '../api/client';
import { AlertTriangle, Cpu, Play, Square } from 'lucide-react';
import { toast } from 'react-hot-toast';

const MODE_OPTIONS = [
  { id: 'ecg_check', label: 'ECG check' },
  { id: 'eeg_attempt', label: 'EEG attempt' },
  { id: 'replay', label: 'Replay' },
];

export default function IoTMonitoringPage() {
  const { selectedPatientId, setSelectedPatientId, selectedPatient } = usePatient();
  const patients = usePatientStore((state) => state.patients);
  const isInitialized = usePatientStore((state) => state.isInitialized);
  const fetchPatients = usePatientStore((state) => state.fetchPatients);

  useEffect(() => {
    if (
      !isInitialized &&
      typeof window !== 'undefined' &&
      typeof localStorage !== 'undefined' &&
      localStorage.getItem('neuro_token')
    ) {
      fetchPatients();
    }
  }, [isInitialized, fetchPatients]);

  const {
    connected,
    deviceOnline,
    source,
    dataset,
    mode,
    setMode,
    hr,
    temp,
    spo2,
    off1,
    off2,
    bands,
    quality,
    lastSeen,
    buffersRef,
  } = useLiveTelemetry(selectedPatientId);

  // Explicit opt-in browser fallback simulator (OFF by default so NO DEVICE shows truthfully)
  const [fallbackSimEnabled, setFallbackSimEnabled] = useState(false);
  const [simHr, setSimHr] = useState(75);
  const [simTemp, setSimTemp] = useState(36.5);
  const fallbackBuffersRef = useRef({
    fs: 250,
    capacity: 1000,
    ch1: new Float32Array(1000),
    ch2: new Float32Array(1000),
    writeIdx: 0,
    count: 0,
  });
  const simSampleCursorRef = useRef(0);

  // Force periodic re-evaluation of staleness badge (every 500 ms)
  const [nowTick, setNowTick] = useState(() => Date.now());
  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const id = window.setInterval(() => setNowTick(Date.now()), 500);
    return () => window.clearInterval(id);
  }, []);

  // Diagnostics connection status state
  const [diagnostics, setDiagnostics] = useState(null);
  const userChosenModeSessionRef = useRef(false);

  // Poll diagnostics every 2 s so user sees why nothing is showing or gets live fps
  useEffect(() => {
    if (!selectedPatientId || typeof window === 'undefined') {
      setDiagnostics(null);
      return undefined;
    }
    let cancelled = false;
    const fetchDiag = () => {
      api
        .get(`/live/diagnostics/${encodeURIComponent(selectedPatientId)}`)
        .then((res) => {
          if (!cancelled && res.data) {
            setDiagnostics(res.data);
          }
        })
        .catch(() => {
          // Keep prior snapshot on transient network error
        });
    };
    fetchDiag();
    const interval = window.setInterval(fetchDiag, 2000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, [selectedPatientId]);

  // Auto-select mode "EEG attempt" for source "live" when device connects,
  // unless the clinician already explicitly chose a mode this session
  useEffect(() => {
    if (deviceOnline && source === 'live' && !userChosenModeSessionRef.current) {
      if (mode !== 'eeg_attempt') {
        setMode('eeg_attempt');
        if (selectedPatientId) {
          api.post('/live/mode', { patient_id: selectedPatientId, mode: 'eeg_attempt' }).catch(() => {});
        }
      }
    }
  }, [deviceOnline, source, mode, selectedPatientId, setMode]);

  // Sync initial server mode when patient changes
  useEffect(() => {
    if (!selectedPatientId || typeof window === 'undefined') return undefined;
    let cancelled = false;
    api
      .get(`/live/status/${encodeURIComponent(selectedPatientId)}`)
      .then((res) => {
        if (!cancelled && res.data?.mode) {
          setMode(res.data.mode);
        }
      })
      .catch(() => {
        // Non-fatal on initial load
      });
    return () => {
      cancelled = true;
    };
  }, [selectedPatientId, setMode]);

  // Local browser simulator loop (runs ONLY when explicitly enabled AND no live/replay device is online)
  const usingFallbackSim = fallbackSimEnabled && !deviceOnline;
  useEffect(() => {
    if (!usingFallbackSim || typeof window === 'undefined') return undefined;
    const interval = window.setInterval(() => {
      const buf = fallbackBuffersRef.current;
      const fs = 250;
      const n = 25;
      for (let i = 0; i < n; i += 1) {
        const t = (simSampleCursorRef.current + i) / fs;
        buf.ch1[buf.writeIdx] =
          0.12 * Math.sin(2 * Math.PI * 10 * t) + (Math.random() - 0.5) * 0.03;
        buf.ch2[buf.writeIdx] =
          0.18 * Math.sin(2 * Math.PI * 10 * t + 0.4) + (Math.random() - 0.5) * 0.03;
        buf.writeIdx = (buf.writeIdx + 1) % buf.capacity;
      }
      buf.count = Math.min(buf.capacity, buf.count + n);
      simSampleCursorRef.current += n;
      setSimHr(Math.round(74 + Math.sin(simSampleCursorRef.current / 300) * 3));
      setSimTemp(Number((36.5 + Math.sin(simSampleCursorRef.current / 600) * 0.1).toFixed(1)));
    }, 100);
    return () => window.clearInterval(interval);
  }, [usingFallbackSim]);

  const handleModeChange = async (nextMode) => {
    userChosenModeSessionRef.current = true;
    setMode(nextMode);
    if (!selectedPatientId) return;
    try {
      await api.post('/live/mode', {
        patient_id: selectedPatientId,
        mode: nextMode,
      });
    } catch (err) {
      toast.error(err?.displayMessage || 'Could not update telemetry mode');
    }
  };

  const isReplaySource = source === 'replay' || source === 'synthetic_replay' || mode === 'replay';
  const effectiveMode = isReplaySource ? 'replay' : mode;
  const isEcgCheck = !isReplaySource && effectiveMode === 'ecg_check';
  const isEegAttempt = !isReplaySource && effectiveMode === 'eeg_attempt';

  const diagLine = (() => {
    if (!diagnostics) {
      return deviceOnline
        ? 'Device connection: Connected'
        : 'Device connection: Disconnected (waiting for device stream)';
    }
    const isConn = Boolean(diagnostics.device_connected || deviceOnline);
    if (isConn) {
      const fps = diagnostics.frames_per_second != null ? `${diagnostics.frames_per_second.toFixed(1)} fps` : 'streaming';
      const age = diagnostics.last_frame_age_s != null ? `${diagnostics.last_frame_age_s.toFixed(1)} s ago` : 'just now';
      return `Device connection: Connected · ${fps} · Last frame: ${age} · Source: ${diagnostics.source || source || 'live'}`;
    }
    const reason = diagnostics.last_close_reason ? ` (${diagnostics.last_close_reason})` : '';
    const age = diagnostics.last_frame_age_s != null ? ` · Last frame: ${diagnostics.last_frame_age_s.toFixed(1)} s ago` : '';
    return `Device connection: Disconnected${reason}${age}`;
  })();

  const trace1Label = isReplaySource
    ? 'Channel 1 = LEFT forehead / Fp1 (Replay)'
    : isEcgCheck
    ? 'Channel 1 — ECG check (AD8232 #1 · GPIO34)'
    : 'Channel 1 = LEFT forehead (AD8232 #1 · GPIO34)';

  const trace2Label = isReplaySource
    ? 'Channel 2 = RIGHT forehead / Fp2 (Replay)'
    : isEcgCheck
    ? 'Channel 2 — ECG check (AD8232 #2 · GPIO35)'
    : 'Channel 2 = RIGHT forehead (AD8232 #2 · GPIO35)';

  const waveformHeading = isReplaySource
    ? 'Two-Channel EEG Replay (Fp1 / Fp2)'
    : isEcgCheck
    ? 'Two-Channel Biopotential Stream — ECG check'
    : 'Two-Channel Forehead Biopotential Stream (250 Hz)';

  const activeBuffersRef = usingFallbackSim ? fallbackBuffersRef : buffersRef;
  const displayHr = usingFallbackSim ? simHr : hr;
  const displayTemp = usingFallbackSim ? simTemp : temp;

  return (
    <div className="page-content fade-in" style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
      {/* Standing Research Prototype Notice */}
      <div
        data-testid="research-prototype-notice"
        style={{
          background: 'rgba(245, 158, 11, 0.09)',
          border: '1px solid rgba(245, 158, 11, 0.30)',
          borderRadius: '10px',
          padding: '10px 16px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '10px',
          fontSize: '12px',
          color: '#fbbf24',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <AlertTriangle size={16} style={{ flexShrink: 0 }} />
          <strong>Research prototype - not for clinical use</strong>
        </div>
        <span style={{ fontFamily: 'Roboto Mono, monospace', fontSize: '11px', color: 'rgba(255,255,255,0.65)' }}>
          ESP32 250 Hz ADC · AD8232 ×2 · MAX30105 · DS18B20
        </span>
      </div>

      {/* One-line Forehead Channel Setup Reminder */}
      {!isReplaySource && (
        <div
          data-testid="channel-setup-reminder"
          style={{
            background: 'rgba(70, 241, 197, 0.06)',
            border: '1px solid rgba(70, 241, 197, 0.22)',
            borderRadius: '8px',
            padding: '8px 14px',
            fontSize: '12px',
            color: '#cbd5e1',
            fontFamily: 'Roboto Mono, monospace',
          }}
        >
          Setup reminder: For forehead placement, connect <strong>channel 1 = LEFT forehead</strong> (AD8232 #1 · GPIO34) and <strong>channel 2 = RIGHT forehead</strong> (AD8232 #2 · GPIO35); keep mode on &ldquo;ECG check&rdquo; when testing chest leads.
        </div>
      )}

      {/* Experimental note when in EEG-attempt mode */}
      {isEegAttempt && (
        <div
          data-testid="eeg-experimental-note"
          style={{
            background: 'rgba(74, 144, 217, 0.10)',
            border: '1px solid rgba(74, 144, 217, 0.32)',
            borderRadius: '10px',
            padding: '10px 16px',
            display: 'flex',
            alignItems: 'center',
            gap: '10px',
            fontSize: '12px',
            color: '#93c5fd',
          }}
        >
          <Cpu size={16} style={{ flexShrink: 0 }} />
          <span>
            <strong>Forehead Acquisition Notice:</strong> Signal path is{' '}
            <strong>experimental, consumer ECG chip</strong> hardware (AD8232 single-lead front-end,
            internal 12-bit ESP32 ADC). Intended strictly to exercise the streaming DSP pipeline.
          </span>
        </div>
      )}

      {/* Explicit Banner when Browser Fallback Simulator is enabled */}
      {usingFallbackSim && (
        <div
          data-testid="simulated-fallback-banner"
          style={{
            background: 'rgba(168, 85, 247, 0.12)',
            border: '1px solid rgba(168, 85, 247, 0.35)',
            borderRadius: '10px',
            padding: '9px 16px',
            fontSize: '12px',
            color: '#d8b4fe',
            fontFamily: 'Roboto Mono, monospace',
          }}
        >
          SIMULATED BROWSER FALLBACK ACTIVE — Synthetic client-side waveform (no ESP32 / replay stream connected).
        </div>
      )}

      {/* One-line Device Connection Status Bar */}
      <div
        data-testid="device-connection-status"
        style={{
          background: deviceOnline ? 'rgba(46, 204, 113, 0.08)' : 'rgba(148, 163, 184, 0.08)',
          border: deviceOnline ? '1px solid rgba(46, 204, 113, 0.28)' : '1px solid rgba(148, 163, 184, 0.20)',
          borderRadius: '8px',
          padding: '7px 14px',
          fontSize: '11px',
          color: deviceOnline ? '#4ade80' : '#94a3b8',
          fontFamily: 'Roboto Mono, monospace',
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
        }}
      >
        <span
          style={{
            display: 'inline-block',
            width: '8px',
            height: '8px',
            borderRadius: '50%',
            background: deviceOnline ? '#22c55e' : '#64748b',
          }}
        />
        <span>{diagLine}</span>
      </div>

      {/* Header + Patient Selector + Source Badge + Mode Selector */}
      <div
        className="page-header"
        style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '14px' }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
            <h1 className="page-title gradient-text" style={{ margin: 0 }}>
              IoT Telemetry Monitor
            </h1>
            <SourceBadge
              source={source}
              lastSeen={lastSeen}
              deviceOnline={deviceOnline}
              fallbackSimulated={usingFallbackSim}
              nowMs={nowTick}
            />
          </div>
          {dataset && (
            <div
              data-testid="replay-dataset-info"
              style={{
                marginTop: '6px',
                padding: '4px 10px',
                borderRadius: '6px',
                background: 'rgba(56, 189, 248, 0.08)',
                border: '1px solid rgba(56, 189, 248, 0.2)',
                display: 'inline-block',
                fontFamily: 'Roboto Mono, monospace',
                fontSize: '11px',
                color: '#7dd3fc',
              }}
            >
              <div>Dataset: {dataset}</div>
              <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', marginTop: '2px' }}>
                Citation: Goldberger et al. PhysioNet; Schalk et al. BCI2000
              </div>
            </div>
          )}
          <p className="page-subtitle" style={{ marginTop: '4px' }}>
            {selectedPatient
              ? `Subject: ${selectedPatient.name} (${selectedPatientId})`
              : 'Select or register a patient in Patient Directory to attach live telemetry'}
            {connected ? ' · WS Transport Connected' : ' · WS Connecting / Idle'}
          </p>
        </div>

        <div style={{ display: 'flex', gap: '10px', alignItems: 'center', flexWrap: 'wrap' }}>
          {/* Patient selector bound to PatientContext */}
          {patients.length > 0 && (
            <select
              aria-label="Select patient"
              className="input-field"
              style={{ width: 'auto', padding: '7px 12px', fontSize: '12px' }}
              value={selectedPatientId}
              onChange={(e) => setSelectedPatientId(e.target.value)}
            >
              {patients.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.id} — {p.first_name} {p.last_name}
                </option>
              ))}
            </select>
          )}

          {/* Mode Selector (POST /api/live/mode) */}
          <div
            role="group"
            aria-label="Acquisition mode"
            style={{
              display: 'inline-flex',
              background: 'rgba(255,255,255,0.03)',
              border: '1px solid rgba(255,255,255,0.1)',
              borderRadius: '8px',
              padding: '3px',
              gap: '4px',
            }}
          >
            {MODE_OPTIONS.map((opt) => {
              const active = effectiveMode === opt.id;
              const disabled = isReplaySource && opt.id !== 'replay';
              return (
                <button
                  key={opt.id}
                  type="button"
                  data-testid={`mode-btn-${opt.id}`}
                  disabled={disabled}
                  title={disabled ? 'not applicable to replayed data' : undefined}
                  onClick={() => !disabled && handleModeChange(opt.id)}
                  style={{
                    padding: '5px 11px',
                    borderRadius: '6px',
                    fontSize: '11px',
                    fontFamily: 'Roboto Mono, monospace',
                    fontWeight: active ? 700 : 500,
                    cursor: disabled ? 'not-allowed' : 'pointer',
                    opacity: disabled ? 0.4 : 1,
                    border: active ? '1px solid rgba(70,241,197,0.4)' : '1px solid transparent',
                    background: active ? 'rgba(70,241,197,0.16)' : 'transparent',
                    color: active ? '#46f1c5' : 'rgba(255,255,255,0.6)',
                  }}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

          {/* Opt-in SIMULATED fallback button */}
          <button
            type="button"
            data-testid="toggle-sim-fallback"
            className="btn-secondary btn-sm"
            onClick={() => setFallbackSimEnabled((v) => !v)}
            title="Toggle client-side SIMULATED fallback waveform when no hardware/replay stream is active"
          >
            {fallbackSimEnabled ? <Square size={12} /> : <Play size={12} />}
            {fallbackSimEnabled ? 'Stop SIMULATED Fallback' : 'SIMULATED Fallback'}
          </button>
        </div>
      </div>

      {/* Traces + Spectral Band Power Panel (Brain Layer First) */}
      <div className="iot-bottom-grid">
        <GlassCard className="eeg-card" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <div className="eeg-header">
            <div>
              <h3 className="section-heading" style={{ margin: 0 }} data-testid="waveform-heading">
                {waveformHeading}
              </h3>
              <p style={{ fontSize: '12px', color: 'rgba(255,255,255,0.45)', marginTop: '3px' }}>
                Auto-scaled 4 s ring buffer · 25 samples / 100 ms frame
              </p>
            </div>
            <span
              style={{
                fontFamily: 'Roboto Mono, monospace',
                fontSize: '11px',
                color: 'rgba(255,255,255,0.5)',
              }}
            >
              MODE: {isEcgCheck ? 'ECG check' : effectiveMode}
            </span>
          </div>

          <LiveTrace
            channelKey="ch1"
            label={trace1Label}
            color="#46f1c5"
            off={off1}
            buffersRef={activeBuffersRef}
            deviceActive={deviceOnline}
            fallbackActive={usingFallbackSim}
          />

          <LiveTrace
            channelKey="ch2"
            label={trace2Label}
            color="#4A90D9"
            off={off2}
            buffersRef={activeBuffersRef}
            deviceActive={deviceOnline}
            fallbackActive={usingFallbackSim}
          />
        </GlassCard>

        <BandPowerPanel
          bands={bands}
          quality={quality}
          mode={effectiveMode}
          source={source}
          off1={off1}
          off2={off2}
        />
      </div>

      {/* Auxiliary Sensors Section (Heart Rate & Temperature — Collapsed by Default) */}
      <details
        data-testid="auxiliary-sensors-section"
        style={{
          background: 'rgba(255,255,255,0.02)',
          border: '1px solid rgba(255,255,255,0.07)',
          borderRadius: '10px',
          padding: '10px 14px',
        }}
      >
        <summary
          style={{
            fontSize: '12px',
            color: 'rgba(255,255,255,0.7)',
            fontWeight: 600,
            cursor: 'pointer',
            outline: 'none',
            userSelect: 'none',
          }}
        >
          Auxiliary sensors (Heart Rate, SpO2 &amp; Temperature)
        </summary>
        <div style={{ marginTop: '12px' }}>
          <VitalsCards
            hr={displayHr}
            temp={displayTemp}
            spo2={usingFallbackSim ? null : spo2}
            off1={off1}
            off2={off2}
            deviceActive={deviceOnline}
            fallbackActive={usingFallbackSim}
            source={source}
          />
        </div>
      </details>
    </div>
  );
}
