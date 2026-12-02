import React, { useState, useEffect } from 'react';
import {
  RotateCcw,
  Download,
  Brain,
  AlertTriangle,
  Info,
  Activity,
  HeartPulse,
  ShieldCheck,
  User,
  ChevronDown,
  CheckCircle2,
  WifiOff,
  Compass,
} from 'lucide-react';
import '../styles/digitalTwin.css';
import { usePatient } from '../context/PatientContext';
import useUploadStore from '../store/uploadStore';
import usePatientStore from '../store/patientStore';
import { useRecentUploads } from '../hooks/useUpload';
import TumorMeshViewer from '../components/TumorMeshViewer';
import SourceBadge, { resolveSourceLabel } from '../components/SourceBadge';
import useLiveTelemetry from '../hooks/useLiveTelemetry';
import api from '../api/client';
import TwinCard from '../components/twin/TwinCard';
import AsymmetryBar from '../components/twin/AsymmetryBar';

const LAYER_TOGGLES = [
  { id: 1, label: 'Necrotic Core (NCR)', color: '#a855f7' },
  { id: 2, label: 'Edema (ED)', color: '#ef4444' },
  { id: 3, label: 'Enhancing (ET)', color: '#facc15' },
];

const VIEW_PRESETS = ['Axial', 'Coronal', 'Sagittal'];

const LAYER_PRESETS = [
  { label: 'Whole Tumor', val: 'whole_tumor' },
  { label: 'Tumor Core', val: 'tumor_core' },
  { label: 'Enhancing Tumor', val: 'enhancing_tumor' },
];

export default function TwinViewerPage() {
  const { selectedPatientId, selectedPatient } = usePatient();
  const patients = usePatientStore((state) => state.patients);
  const isInitialized = usePatientStore((state) => state.isInitialized);
  const fetchPatients = usePatientStore((state) => state.fetchPatients);
  const { uploadId: storeUploadId, segmentation } = useUploadStore();
  const { data: recentUploads = [] } = useRecentUploads(20);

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

  const [activeLayers, setActiveLayers] = useState([1, 2, 3]);
  const [showBrainOutline, setShowBrainOutline] = useState(true);
  const [viewPreset, setViewPreset] = useState('reset');
  const [twinState, setTwinState] = useState(null);

  const patientCompletedUpload = recentUploads?.find(
    (u) => u.patient_id === selectedPatientId && u.status === 'Completed'
  );
  const activeUploadId =
    storeUploadId ||
    twinState?.tumour?.upload_id ||
    patientCompletedUpload?.upload_id ||
    (recentUploads?.[0]?.status === 'Completed' ? recentUploads[0].upload_id : null);

  const {
    deviceOnline,
    source: wsSource,
    dataset: wsDataset,
    hr: wsHr,
    temp: wsTemp,
    bands: wsBands,
    off1: wsOff1,
    off2: wsOff2,
    quality: wsQuality,
    lastSeen,
  } = useLiveTelemetry(selectedPatientId);

  useEffect(() => {
    if (!selectedPatientId || typeof window === 'undefined') {
      setTwinState(null);
      return undefined;
    }

    let cancelled = false;
    const fetchTwinState = () => {
      api
        .get(`/twin/state/${encodeURIComponent(selectedPatientId)}`)
        .then((res) => {
          if (!cancelled && res.data) {
            setTwinState(res.data);
          }
        })
        .catch(() => {
          // Keep previous snapshot on transient error
        });
    };

    fetchTwinState();
    const timer = window.setInterval(fetchTwinState, 2500);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [selectedPatientId]);

  if (patients.length === 0 || !selectedPatientId || !selectedPatient) {
    return (
      <div className="dt-page">
        <div className="dt-stage-state" style={{ minHeight: '62vh' }}>
          <div className="dt-state-icon" aria-hidden="true">
            <Brain size={24} />
          </div>
          <h3 className="dt-state-title">No Patient Data</h3>
          <p className="dt-state-desc">
            Please add a patient in the Patient Directory or select a patient to view the 3D Digital
            Twin.
          </p>
        </div>
      </div>
    );
  }

  const toggleClass = (cls) => {
    setActiveLayers((prev) =>
      prev.includes(cls) ? prev.filter((c) => c !== cls) : [...prev, cls]
    );
  };

  const setPresetCombination = (combination) => {
    switch (combination) {
      case 'whole_tumor':
        setActiveLayers([1, 2, 3]);
        break;
      case 'tumor_core':
        setActiveLayers([1, 3]);
        break;
      case 'enhancing_tumor':
        setActiveLayers([3]);
        break;
      default:
        setActiveLayers([1, 2, 3]);
        break;
    }
  };

  const activeUpload = recentUploads?.find((u) => u.upload_id === activeUploadId);
  const effectiveSeg = segmentation || activeUpload?.segmentation || null;
  const localOrientationVer =
    effectiveSeg?.orientation_version ?? activeUpload?.orientation_version;
  const serverOutdated =
    twinState?.tumour_reason === 're-upload required' ||
    (twinState?.latest_orientation_version != null && twinState.latest_orientation_version < 2);
  const isOrientationOutdated =
    serverOutdated || (localOrientationVer != null && localOrientationVer < 2);

  const tumorDetected = twinState?.tumour
    ? true
    : effectiveSeg
      ? effectiveSeg.tumor_detected
      : !selectedPatient.isNormal;

  const tumorVolume =
    twinState?.tumour?.volume_cm3 != null
      ? `${Number(twinState.tumour.volume_cm3).toFixed(2)} cm³`
      : effectiveSeg?.tumor_volume_cm3 != null
        ? `${Number(effectiveSeg.tumor_volume_cm3).toFixed(2)} cm³`
        : selectedPatient.volume;

  const confidencePct =
    effectiveSeg?.confidence != null
      ? effectiveSeg.confidence <= 1
        ? (effectiveSeg.confidence * 100).toFixed(1)
        : Number(effectiveSeg.confidence).toFixed(1)
      : selectedPatient.confidence;

  const twinHemisphereLabel = isOrientationOutdated
    ? 're-upload required'
    : twinState?.tumour?.hemisphere ||
      effectiveSeg?.hemisphere ||
      activeUpload?.hemisphere ||
      (twinState?.tumour_reason ? `None (${twinState.tumour_reason})` : 'N/A');

  // Alpha asymmetry comparison (left ch1 vs right ch2) — unchanged computation
  const eegSourceObj = wsBands || twinState?.eeg || null;
  const effectiveOff1 = wsOff1 ?? twinState?.vitals?.off1 ?? 0;
  const effectiveOff2 = wsOff2 ?? twinState?.vitals?.off2 ?? 0;
  const ch1Obj = eegSourceObj?.ch1 || null;
  const ch2Obj = eegSourceObj?.ch2 || null;
  const asymObj = wsBands?.asym || twinState?.eeg?.asymmetry || null;

  const ALPHA_POWER_FLOOR = 1e-4;
  const rawCh1Alpha = typeof ch1Obj?.alpha === 'number' ? ch1Obj.alpha : 0;
  const rawCh2Alpha = typeof ch2Obj?.alpha === 'number' ? ch2Obj.alpha : 0;
  const ch1Artifact = ch1Obj?.good === false;
  const ch2Artifact = ch2Obj?.good === false;
  const ch1Excluded = Number(effectiveOff1) === 1 || ch1Artifact || rawCh1Alpha < ALPHA_POWER_FLOOR;
  const ch2Excluded = Number(effectiveOff2) === 1 || ch2Artifact || rawCh2Alpha < ALPHA_POWER_FLOOR;

  const rawAlphaAsym =
    typeof asymObj?.alpha_asym === 'number'
      ? asymObj.alpha_asym
      : typeof asymObj?.alpha === 'number'
        ? asymObj.alpha
        : null;

  const hasCleanDualChannel =
    Boolean(eegSourceObj) &&
    !ch1Excluded &&
    !ch2Excluded &&
    rawAlphaAsym != null &&
    Math.abs(rawAlphaAsym) <= 5.0;

  const rawLatest =
    typeof asymObj?.alpha_asym_latest === 'number' ? asymObj.alpha_asym_latest : rawAlphaAsym;
  const rawSmoothed =
    typeof asymObj?.alpha_asym_smoothed === 'number' ? asymObj.alpha_asym_smoothed : rawAlphaAsym;
  const cleanWindowsCount =
    typeof asymObj?.n_clean_windows === 'number'
      ? asymObj.n_clean_windows
      : hasCleanDualChannel
        ? 1
        : 0;
  const latestAsym =
    hasCleanDualChannel && rawLatest != null && Math.abs(rawLatest) <= 5.0 ? rawLatest : null;
  const smoothedAsym =
    hasCleanDualChannel && rawSmoothed != null && Math.abs(rawSmoothed) <= 5.0 ? rawSmoothed : null;
  const displayAsym = smoothedAsym ?? latestAsym;
  const isDiffSmall = displayAsym != null && Math.abs(displayAsym) < 0.2;

  const effectiveSource = wsSource || twinState?.vitals?.source || null;
  const isLiveDevice = effectiveSource === 'live' && deviceOnline;
  const effectiveDataset = wsDataset || twinState?.dataset || null;
  const effectiveQuality =
    wsQuality ??
    (typeof wsBands?.quality === 'number'
      ? wsBands.quality
      : typeof twinState?.eeg?.quality === 'number'
        ? twinState.eeg.quality
        : null);
  const qualityPct = effectiveQuality != null ? `${Math.round(effectiveQuality * 100)}%` : '—';

  const ch1ContactOk = Number(effectiveOff1) === 0;
  const ch2ContactOk = Number(effectiveOff2) === 0;
  const qualityOk = effectiveQuality != null && effectiveQuality >= 0.6;
  const ch1Valid = ch1ContactOk && qualityOk && !ch1Artifact;
  const ch2Valid = ch2ContactOk && qualityOk && !ch2Artifact;

  const numericAge = Number(selectedPatient.age);
  const hasRecordedAge =
    selectedPatient.age != null &&
    selectedPatient.age !== '—' &&
    Number.isFinite(numericAge) &&
    numericAge > 0;
  const formattedAge = hasRecordedAge
    ? `${numericAge} years${selectedPatient.gender ? ` (${selectedPatient.gender})` : ''}`
    : 'not recorded';

  const liveHr = wsHr ?? twinState?.vitals?.hr ?? null;
  const liveTemp = wsTemp ?? twinState?.vitals?.temp ?? null;
  const alertsList = twinState?.alerts || [];

  // ── Pure presentation helpers derived strictly from existing values ──
  const sourceBadgeLabel = resolveSourceLabel({
    source: effectiveSource,
    lastSeen,
    deviceOnline,
  });
  const isStreamStale = sourceBadgeLabel === 'NO DEVICE';
  const lastSeenSecondsAgo =
    typeof lastSeen === 'number' ? Math.max(0, Math.round((Date.now() - lastSeen) / 1000)) : null;
  const staleStatusMessage =
    lastSeenSecondsAgo != null
      ? `No stream — last update ${lastSeenSecondsAgo}s ago`
      : 'No stream — no EEG data';

  const orientationVerVal =
    twinState?.tumour?.orientation_version ??
    twinState?.latest_orientation_version ??
    localOrientationVer ??
    null;

  // Format volume into number + unit purely for visual hierarchy
  const volText = tumorDetected ? String(tumorVolume ?? '—') : '0.0 cm³';
  const volMatch = volText.match(/^([\d.,-]+)\s*(.*)$/);
  const volNumber = volMatch ? volMatch[1] : volText;
  const volUnit = volMatch && volMatch[2] ? volMatch[2] : '';

  const sideGlyph = isOrientationOutdated
    ? '!'
    : /left/i.test(twinHemisphereLabel)
      ? 'L'
      : /right/i.test(twinHemisphereLabel)
        ? 'R'
        : '·';

  const activePresetKey =
    activeLayers.length === 3
      ? 'whole_tumor'
      : activeLayers.length === 2 && activeLayers.includes(1) && activeLayers.includes(3)
        ? 'tumor_core'
        : activeLayers.length === 1 && activeLayers[0] === 3
          ? 'enhancing_tumor'
          : '';

  const qualityBarPct =
    !isStreamStale && effectiveQuality != null
      ? Math.max(0, Math.min(100, Math.round(effectiveQuality * 100)))
      : 0;

  const cleanWindowsText = isStreamStale
    ? '—'
    : `${cleanWindowsCount} ${cleanWindowsCount === 1 ? 'clean window' : 'clean windows'}`;

  const centroidCentredText = twinState?.tumour?.centroid_centred_mm
    ? `[${twinState.tumour.centroid_centred_mm.join(', ')}]`
    : '—';
  const centroidOriginText = twinState?.tumour?.centroid_mm_from_volume_origin
    ? `[${twinState.tumour.centroid_mm_from_volume_origin.join(', ')}]`
    : '—';

  return (
    <div className="dt-page">
      {/* ── 1. Header Bar ── */}
      <header className="dt-header">
        <div className="dt-header-left">
          <h1 className="dt-title">Digital Twin</h1>
          <p className="dt-subtitle">
            <span>Patient</span>
            <span className="dt-subtitle-mono">{selectedPatientId}</span>
            <span className="dt-subtitle-sep" aria-hidden="true">·</span>
            <span>{activeUploadId ? `Upload ${activeUploadId}` : 'No upload'}</span>
            <span className="dt-subtitle-sep" aria-hidden="true">·</span>
            <span>Scan {selectedPatient.lastScan || '—'}</span>
          </p>
        </div>

        <div className="dt-header-cluster">
          <SourceBadge
            source={wsSource || twinState?.vitals?.source}
            lastSeen={lastSeen}
            deviceOnline={deviceOnline}
          />

          <span
            className={`dt-chip ${
              isOrientationOutdated
                ? 'dt-chip--red'
                : orientationVerVal != null
                  ? 'dt-chip--teal'
                  : 'dt-chip--neutral'
            }`}
            title="Anatomical coordinate frame orientation version"
            aria-label={
              isOrientationOutdated
                ? 'Orientation version legacy, re-upload required'
                : `Canonical RAS+ orientation version ${orientationVerVal ?? 2}`
            }
          >
            <Compass size={12} aria-hidden="true" />
            {isOrientationOutdated
              ? `Orientation v${orientationVerVal ?? 1} · re-upload required`
              : `RAS+ v${orientationVerVal ?? 2}`}
          </span>

          <div className="dt-segmented" role="group" aria-label="Export 3D mesh format">
            {['GLTF', 'OBJ', 'STL'].map((fmt) => (
              <button
                key={fmt}
                type="button"
                className="dt-segmented-btn"
                title={`Export 3D tumour mesh as ${fmt}`}
                aria-label={`Export mesh as ${fmt}`}
              >
                <Download size={12} aria-hidden="true" />
                <span>{fmt}</span>
              </button>
            ))}
          </div>
        </div>
      </header>

      {/* ── Demo Composite Info Strip ── */}
      <div data-testid="demo-composite-banner" className="dt-banner dt-banner--composite" role="note">
        <Info size={14} className="dt-banner-icon" aria-hidden="true" />
        <span>
          Demo composite: MRI from a public BraTS case; EEG from{' '}
          <strong>{effectiveDataset || (isLiveDevice ? 'live device' : 'replayed dataset')}</strong>.
          Not the same person.
        </span>
      </div>

      {/* ── Orientation Outdated Warning Strip ── */}
      {isOrientationOutdated && (
        <div className="dt-banner dt-banner--danger" role="alert" data-testid="orientation-outdated-banner">
          <AlertTriangle size={15} className="dt-banner-icon" aria-hidden="true" />
          <span>
            <strong>Orientation Outdated — re-upload required:</strong> Stored 3D meshes and
            coordinates reflect legacy orientation indexing. Please re-upload for canonical RAS+
            alignment.
          </span>
        </div>
      )}

      {/* ── Main Two-Column Clinical Workspace ── */}
      <div className="dt-workspace">
        {/* ── 2. Left Hero: 3D Stage ── */}
        <section className="dt-stage-card canvas-card" aria-label="3D Anatomical Twin Stage">
          {/* Thin Floating View & Preset Toolbar */}
          <div className="dt-stage-toolbar">
            <div className="dt-toolbar-group">
              <div className="dt-segmented" role="group" aria-label="Camera orientation presets">
                {VIEW_PRESETS.map((preset) => {
                  const key = preset.toLowerCase();
                  const active = viewPreset === key;
                  return (
                    <button
                      key={preset}
                      type="button"
                      onClick={() => setViewPreset(key)}
                      className={`dt-segmented-btn ${active ? 'dt-segmented-btn--active' : ''}`}
                      aria-pressed={active}
                    >
                      {preset}
                    </button>
                  );
                })}
              </div>

              <button
                type="button"
                onClick={() => setViewPreset('reset')}
                className="dt-icon-btn"
                title="Reset 3D camera view"
                aria-label="Reset 3D camera view"
              >
                <RotateCcw size={13} aria-hidden="true" />
                <span>Reset View</span>
              </button>
            </div>

            <div className="dt-toolbar-group">
              <span className="dt-toolbar-label">Presets</span>
              {LAYER_PRESETS.map(({ label, val }) => (
                <button
                  key={val}
                  type="button"
                  onClick={() => setPresetCombination(val)}
                  className={`dt-preset-pill ${activePresetKey === val ? 'dt-preset-pill--active' : ''}`}
                  aria-pressed={activePresetKey === val}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Layer Pill Toggles Row */}
          <div className="dt-layer-bar" role="group" aria-label="3D anatomical layer toggles">
            <div className="dt-toolbar-group">
              <button
                type="button"
                data-testid="toggle-brain-outline"
                onClick={() => setShowBrainOutline((prev) => !prev)}
                className={`dt-layer-pill ${showBrainOutline ? 'dt-layer-pill--active' : ''}`}
                aria-pressed={showBrainOutline}
                style={{
                  borderColor: showBrainOutline ? 'rgba(45, 212, 191, 0.45)' : undefined,
                }}
              >
                <span
                  className="dt-layer-dot"
                  style={{ background: '#2dd4bf' }}
                  aria-hidden="true"
                />
                <span>Brain Outline</span>
              </button>

              {LAYER_TOGGLES.map((t) => {
                const active = activeLayers.includes(t.id);
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => toggleClass(t.id)}
                    className={`dt-layer-pill ${active ? 'dt-layer-pill--active' : ''}`}
                    aria-pressed={active}
                    style={{
                      borderColor: active ? `${t.color}66` : undefined,
                    }}
                  >
                    <span
                      className="dt-layer-dot"
                      style={{ background: t.color }}
                      aria-hidden="true"
                    />
                    <span>{t.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* 3D WebGL Stage Canvas with Vignette & Subtle Horizon Backdrop */}
          <div className="dt-stage-backdrop three-canvas-wrap">
            {activeUploadId ? (
              <TumorMeshViewer
                uploadId={activeUploadId}
                activeLayers={activeLayers}
                viewPreset={viewPreset}
                showBrainOutline={showBrainOutline}
              />
            ) : (
              <div className="dt-stage-state">
                <div className="dt-state-icon" aria-hidden="true">
                  <Brain size={24} />
                </div>
                <h3 className="dt-state-title">No Active 3D Mesh</h3>
                <p className="dt-state-desc">No active scan uploaded for 3D visualization.</p>
              </div>
            )}
          </div>

          {/* Compact Bottom Legend Bar inside Stage */}
          <div className="dt-stage-legend" aria-label="Anatomical segmentation colour legend">
            <div className="dt-legend-items">
              <span className="dt-legend-item">
                <span
                  className="dt-legend-swatch"
                  style={{
                    background: 'rgba(13, 148, 136, 0.55)',
                    border: '1px solid #2dd4bf',
                  }}
                  aria-hidden="true"
                />
                <span>Brain Outline (Procedural)</span>
              </span>
              <span className="dt-legend-item">
                <span className="dt-legend-swatch" style={{ background: '#a855f7' }} aria-hidden="true" />
                <span>Necrotic Core (NCR)</span>
              </span>
              <span className="dt-legend-item">
                <span className="dt-legend-swatch" style={{ background: '#ef4444' }} aria-hidden="true" />
                <span>Peritumoral Edema (ED)</span>
              </span>
              <span className="dt-legend-item">
                <span className="dt-legend-swatch" style={{ background: '#facc15' }} aria-hidden="true" />
                <span>Enhancing Tumor (ET)</span>
              </span>
            </div>
          </div>
        </section>

        {/* ── 3. Right Column: Scrollable Clinical Inspector Cards ── */}
        <aside className="dt-rail twin-info-panel" data-testid="twin-live-panel" aria-label="Digital Twin Metrics and Telemetry">
          {/* (a) Tumour Anatomy Card */}
          <TwinCard
            icon={Brain}
            iconTone="cyan"
            title="Tumour anatomy"
            badge={
              <span
                data-testid="twin-hemisphere-value"
                className={`dt-hemisphere-pill ${isOrientationOutdated ? 'dt-hemisphere-pill--danger' : ''}`}
              >
                <span className="dt-side-indicator" aria-hidden="true">
                  {sideGlyph}
                </span>
                <span>{twinHemisphereLabel}</span>
              </span>
            }
          >
            <div className="dt-caption">
              MRI case {activeUploadId || 'UP-58424'}, BraTS2021
              {!tumorDetected ? ' · No Tumour Detected' : ''}
            </div>

            <div className="dt-metric-grid">
              <div className="dt-metric-tile">
                <span className="dt-metric-label">Volume</span>
                <div className="dt-metric-value">
                  <span>{volNumber}</span>
                  {volUnit && <span className="dt-metric-unit">{volUnit}</span>}
                </div>
              </div>

              <div className="dt-metric-tile">
                <span className="dt-metric-label">
                  <span>Mean tumour probability</span>
                  <button
                    type="button"
                    className="dt-tooltip-btn"
                    title="mean predicted probability over predicted tumour voxels"
                    aria-label="mean predicted probability over predicted tumour voxels"
                  >
                    <Info size={12} aria-hidden="true" />
                  </button>
                </span>
                <div className="dt-metric-value">
                  <span>{confidencePct}</span>
                  <span className="dt-metric-unit">%</span>
                </div>
              </div>
            </div>

            {/* Centroid coordinate frames — exact frame labels, collapsible disclosure */}
            <details className="dt-disclosure" open>
              <summary className="dt-disclosure-summary">
                <span>Coordinates</span>
                <ChevronDown size={14} className="dt-disclosure-chevron" aria-hidden="true" />
              </summary>
              <table className="dt-coords-table" data-testid="twin-centroid-frames">
                <tbody>
                  <tr>
                    <th scope="row">Centroid (centred mm)</th>
                    <td>{tumorDetected ? centroidCentredText : 'N/A'}</td>
                  </tr>
                  <tr>
                    <th scope="row">Centroid (mm from volume origin)</th>
                    <td>{tumorDetected ? centroidOriginText : 'N/A'}</td>
                  </tr>
                </tbody>
              </table>
            </details>
          </TwinCard>

          {/* (b) & (c) Frontal EEG Card (with Muted Stale / Offline State) */}
          <TwinCard
            icon={Activity}
            iconTone={isStreamStale ? 'neutral' : 'violet'}
            title="Frontal EEG"
            muted={isStreamStale}
            data-testid="twin-eeg-card"
            data-stale={isStreamStale ? 'true' : 'false'}
            badge={
              <SourceBadge
                source={wsSource || twinState?.vitals?.source}
                lastSeen={lastSeen}
                deviceOnline={deviceOnline}
              />
            }
          >
            {isStreamStale && (
              <div className="dt-stale-strip" role="status" data-testid="eeg-stale-notice">
                <WifiOff size={13} aria-hidden="true" style={{ flexShrink: 0 }} />
                <span>{staleStatusMessage}</span>
              </div>
            )}

            {!isStreamStale && isLiveDevice && (
              <div className="dt-live-note">LIVE = device connected, not a validated signal</div>
            )}

            {effectiveDataset && (
              <div className="dt-dataset-box">
                <div className="dt-dataset-name">{effectiveDataset}</div>
                <div className="dt-dataset-cite">
                  Goldberger et al. PhysioNet; Schalk et al. BCI2000
                </div>
              </div>
            )}

            {/* Per-channel forehead rows */}
            <div className="dt-channel-list">
              <div className="dt-channel-row">
                <span className="dt-channel-left">
                  <span
                    className={`dt-status-dot ${
                      isStreamStale
                        ? 'dt-status-dot--muted'
                        : ch1Valid
                          ? 'dt-status-dot--valid'
                          : 'dt-status-dot--invalid'
                    }`}
                    aria-hidden="true"
                  />
                  <span>CH1 = LEFT forehead</span>
                </span>
                <span
                  className={`dt-channel-status ${
                    isStreamStale
                      ? 'dt-channel-status--muted'
                      : ch1Valid
                        ? 'dt-channel-status--valid'
                        : 'dt-channel-status--invalid'
                  }`}
                >
                  {isStreamStale ? '—' : ch1Valid ? 'Signal: VALID' : 'Signal: INVALID'}
                </span>
              </div>

              <div className="dt-channel-row">
                <span className="dt-channel-left">
                  <span
                    className={`dt-status-dot ${
                      isStreamStale
                        ? 'dt-status-dot--muted'
                        : ch2Valid
                          ? 'dt-status-dot--valid'
                          : 'dt-status-dot--invalid'
                    }`}
                    aria-hidden="true"
                  />
                  <span>CH2 = RIGHT forehead</span>
                </span>
                <span
                  className={`dt-channel-status ${
                    isStreamStale
                      ? 'dt-channel-status--muted'
                      : ch2Valid
                        ? 'dt-channel-status--valid'
                        : 'dt-channel-status--invalid'
                  }`}
                >
                  {isStreamStale ? '—' : ch2Valid ? 'Signal: VALID' : 'Signal: INVALID'}
                </span>
              </div>
            </div>

            {/* Thin 30s Quality Progress Bar + Clean Windows Count */}
            <div className="dt-quality-block">
              <div className="dt-quality-meta">
                <span>
                  30s Quality:{' '}
                  <span className="dt-quality-pct">{isStreamStale ? '—' : qualityPct}</span>
                </span>
                <span>{cleanWindowsText}</span>
              </div>
              <div
                className="dt-quality-track"
                role="progressbar"
                aria-label="30-second EEG signal quality"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={qualityBarPct}
              >
                <div className="dt-quality-fill" style={{ width: `${qualityBarPct}%` }} />
              </div>
            </div>

            {/* Refined Diverging Asymmetry Bar */}
            <AsymmetryBar
              hasCleanDualChannel={hasCleanDualChannel}
              isStale={isStreamStale}
              displayAsym={displayAsym}
              latestAsym={latestAsym}
              smoothedAsym={smoothedAsym}
              isDiffSmall={isDiffSmall}
            />
          </TwinCard>

          {/* (d) Auxiliary Sensors (Collapsed Card) */}
          <details data-testid="twin-auxiliary-sensors" className="dt-aux-details">
            <summary className="dt-aux-summary">
              <div className="dt-card-title-group">
                <span className="dt-card-icon dt-card-icon--neutral" aria-hidden="true">
                  <HeartPulse size={14} />
                </span>
                <span className="dt-card-title">Auxiliary sensors (Heart Rate &amp; Temperature)</span>
              </div>
              <ChevronDown size={14} className="dt-disclosure-chevron" aria-hidden="true" />
            </summary>
            <div className="dt-aux-body">
              {isLiveDevice ? (
                <div className="dt-metric-grid">
                  <div className="dt-metric-tile">
                    <span className="dt-metric-label">Heart Rate</span>
                    <div className="dt-metric-value" style={{ color: 'var(--dt-accent-emerald-text)' }}>
                      <span>{liveHr != null ? Math.round(liveHr) : '—'}</span>
                      {liveHr != null && <span className="dt-metric-unit">BPM</span>}
                    </div>
                  </div>
                  <div className="dt-metric-tile">
                    <span className="dt-metric-label">Temperature</span>
                    <div className="dt-metric-value" style={{ color: 'var(--dt-accent-teal-text)' }}>
                      <span>{liveTemp != null ? Number(liveTemp).toFixed(1) : '—'}</span>
                      {liveTemp != null && <span className="dt-metric-unit">°C</span>}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="dt-caption">Not measured (replay)</div>
              )}
            </div>
          </details>

          {/* (e) Telemetry Alerts Card */}
          <TwinCard
            icon={ShieldCheck}
            iconTone="neutral"
            title="Telemetry alerts"
            badge={
              alertsList.length > 0 ? (
                <span className="dt-chip dt-chip--amber">{alertsList.length}</span>
              ) : null
            }
          >
            {alertsList.length === 0 ? (
              <div className="dt-alert-empty">
                <CheckCircle2 size={14} aria-hidden="true" style={{ flexShrink: 0 }} />
                <span>No active telemetry alerts</span>
              </div>
            ) : (
              <div className="dt-alert-list">
                {alertsList.map((al, idx) => (
                  <div
                    key={`${al.code}-${idx}`}
                    className={`dt-alert-row ${al.severity === 'critical' ? 'dt-alert-row--critical' : ''}`}
                    role="alert"
                  >
                    <AlertTriangle size={13} aria-hidden="true" style={{ flexShrink: 0, marginTop: '1px' }} />
                    <span>{al.message}</span>
                  </div>
                ))}
              </div>
            )}
          </TwinCard>

          {/* (f) Patient Info Card (Definition List) */}
          <TwinCard icon={User} iconTone="neutral" title="Patient info">
            <dl className="dt-dl">
              {[
                ['Patient ID', selectedPatientId],
                ['Upload ID', activeUploadId || 'None'],
                ['Age', formattedAge],
                ['Sex', selectedPatient.gender || 'not recorded'],
                ['Scan Date', selectedPatient.lastScan || '—'],
                ['Institution', 'Neuro Medical Center'],
              ].map(([label, value]) => (
                <div key={label} className="dt-dl-row">
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          </TwinCard>
        </aside>
      </div>

      {/* ── 4. Quiet Always-Visible Footer Strip ── */}
      <footer className="dt-footer">
        <span className="dt-footer-proto">Research prototype - not for clinical use</span>
        <p data-testid="twin-pipeline-disclaimer" className="dt-footer-disclaimer">
          Asymmetry shown demonstrates the pipeline; it is not evidence that the tumour affects this
          subject&apos;s EEG.
        </p>
      </footer>
    </div>
  );
}
