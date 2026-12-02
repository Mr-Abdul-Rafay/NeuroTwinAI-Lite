import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  ChevronLeft, ChevronRight, Sliders, Eye,
  Sparkles, FileText, Activity, Layers, Brain,
  Compass, ShieldCheck, AlertCircle, RefreshCw, Crosshair
} from 'lucide-react';
import api from '../api/client';

/* ─────────────────────────────────────────────────────────────────────────
   LayeredSliceView – stacks MRI + heatmap PNG with live CSS opacity
   Props:
     mriSrc      – data URI for grayscale MRI slice PNG
     heatmapSrc  – data URI for RGBA heatmap-only PNG (transparent bg)
     overlaySrc  – data URI for composite overlay with contour
     showContour – whether to prioritize overlaySrc with mask contour
     opacity     – 0..1, heatmap overlay opacity
     label       – corner label string
     size        – pixel size for square display (default 340)
───────────────────────────────────────────────────────────────────────── */
function LayeredSliceView({
  mriSrc,
  heatmapSrc,
  overlaySrc,
  showContour = false,
  opacity = 0.6,
  label,
  size = 340,
  aspectRatio = 1.0,
  isLoading = false,
  labelBelow = false
}) {
  const heightPx = Math.max(160, Math.round(size * aspectRatio));
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: '8px',
        margin: '0 auto',
      }}
    >
      <div
        style={{
          position: 'relative',
          width: `${size}px`,
          height: `${heightPx}px`,
          borderRadius: '12px',
          overflow: 'hidden',
          background: '#040408',
          boxShadow: 'inset 0 0 20px rgba(0,0,0,0.8), 0 4px 16px rgba(0,0,0,0.5)',
          border: '1px solid rgba(255,255,255,0.08)',
          flexShrink: 0,
        }}
      >
      {/* ── MRI background layer ── */}
      {mriSrc && (
        <img
          src={mriSrc}
          alt="MRI scan slice"
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'contain',
          }}
        />
      )}

      {/* ── Heatmap overlay layer (live CSS opacity) ── */}
      {heatmapSrc && !showContour && (
        <img
          src={heatmapSrc}
          alt="3D Grad-CAM attention heatmap"
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            opacity,
            mixBlendMode: 'screen',
            transition: 'opacity 0.05s linear',
          }}
        />
      )}

      {/* ── Mask contour composite layer ── */}
      {showContour && overlaySrc && (
        <img
          src={overlaySrc}
          alt="Grad-CAM overlay with predicted mask contour"
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            opacity: Math.max(opacity, 0.4),
            transition: 'opacity 0.05s linear',
          }}
        />
      )}

      {/* ── Loading indicator ── */}
      {isLoading && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: 'rgba(0,0,0,0.45)',
            backdropFilter: 'blur(2px)',
            zIndex: 4,
          }}
        >
          <div className="mini-spinner" style={{ width: '28px', height: '28px' }} />
        </div>
      )}

      {/* ── Placeholder when nothing is loaded ── */}
      {!mriSrc && !isLoading && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '8px',
            color: 'rgba(255,255,255,0.25)',
          }}
        >
          <Brain size={40} />
          <span style={{ fontSize: '11px', fontFamily: 'Roboto Mono' }}>No slice data available</span>
        </div>
      )}

      {/* ── Slice label badge (overlay for Axial) ── */}
      {label && !labelBelow && (
        <div
          style={{
            position: 'absolute',
            bottom: '10px',
            left: '10px',
            background: 'rgba(10, 10, 18, 0.85)',
            border: '1px solid rgba(70, 241, 197, 0.3)',
            padding: '4px 10px',
            borderRadius: '6px',
            fontSize: '11px',
            fontFamily: 'Roboto Mono, monospace',
            color: '#46f1c5',
            letterSpacing: '0.04em',
            zIndex: 5,
          }}
        >
          {label}
        </div>
      )}
      </div>

      {/* ── Slice caption below image (for Sagittal & Coronal) ── */}
      {label && labelBelow && (
        <div
          style={{
            background: 'rgba(10, 10, 18, 0.85)',
            border: '1px solid rgba(70, 241, 197, 0.3)',
            padding: '4px 12px',
            borderRadius: '6px',
            fontSize: '11px',
            fontFamily: 'Roboto Mono, monospace',
            color: '#46f1c5',
            letterSpacing: '0.04em',
            textAlign: 'center',
            maxWidth: `${size}px`,
          }}
        >
          {label}
        </div>
      )}
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────────────────
   Main SaliencyViewer component (Single Method: 3D Grad-CAM)
───────────────────────────────────────────────────────────────────────── */
export default function SaliencyViewer({ xaiData, uploadId, target = 'et' }) {
  // ── View mode state ───────────────────────────────────────────────────
  const [viewType, setViewType] = useState('axial'); // 'axial', 'sagittal', 'coronal', 'interactive'
  const [interactivePlane, setInteractivePlane] = useState('axial');
  const [opacity, setOpacity] = useState(0.60);
  const [showContour, setShowContour] = useState(false);
  const [activeExplanation, setActiveExplanation] = useState('clinical');

  // ── Per-plane slice scrubbing state ───────────────────────────────────
  const defaultSlices = xaiData?.default_slices || {
    axial: xaiData?.key_slices?.axial?.slice_idx ?? 64,
    sagittal: xaiData?.key_slices?.sagittal?.slice_idx ?? 64,
    coronal: xaiData?.key_slices?.coronal?.slice_idx ?? 64,
  };

  const [currentSlices, setCurrentSlices] = useState({
    axial: defaultSlices.axial,
    sagittal: defaultSlices.sagittal,
    coronal: defaultSlices.coronal,
  });

  // Dynamic slice cache: key `${plane}_${sliceIdx}` -> { mri_png, heatmap_png, overlay_png }
  const [sliceCache, setSliceCache] = useState({});
  const [isFetchingSlice, setIsFetchingSlice] = useState(false);

  // Initialize sliceCache with pre-rendered key slices
  useEffect(() => {
    if (xaiData?.key_slices) {
      const initCache = {};
      for (const [p, entry] of Object.entries(xaiData.key_slices)) {
        if (entry?.slice_idx != null) {
          initCache[`${p}_${entry.slice_idx}`] = {
            mri_png: entry.mri_png,
            heatmap_png: entry.heatmap_png,
            overlay_png: entry.overlay_png,
          };
        }
      }
      setSliceCache((prev) => ({ ...prev, ...initCache }));
      setCurrentSlices({
        axial: xaiData.key_slices.axial?.slice_idx ?? defaultSlices.axial,
        sagittal: xaiData.key_slices.sagittal?.slice_idx ?? defaultSlices.sagittal,
        coronal: xaiData.key_slices.coronal?.slice_idx ?? defaultSlices.coronal,
      });
    }
  }, [xaiData]);

  // Determine active plane and active slice index
  const activePlane = viewType === 'interactive' ? interactivePlane : viewType;
  const activeSliceIdx = currentSlices[activePlane] ?? 64;

  // Fetch slice on demand when scrubbing away from cached slices
  const fetchSliceOnDemand = useCallback(async (plane, sliceIdx) => {
    const cacheKey = `${plane}_${sliceIdx}`;
    if (sliceCache[cacheKey]) return;

    if (!uploadId) return;

    setIsFetchingSlice(true);
    try {
      const res = await api.get(`/xai/slice/${uploadId}?plane=${plane}&slice_idx=${sliceIdx}&target=${target}&threshold=0.20`);
      if (res.data?.mri_png) {
        setSliceCache((prev) => ({
          ...prev,
          [cacheKey]: {
            mri_png: res.data.mri_png,
            heatmap_png: res.data.heatmap_png,
            overlay_png: res.data.overlay_png,
          },
        }));
      }
    } catch (err) {
      console.warn(`Failed to fetch on-demand slice ${plane} [${sliceIdx}]:`, err);
    } finally {
      setIsFetchingSlice(false);
    }
  }, [sliceCache, uploadId, target]);

  const handleSliceChange = (plane, newIdx) => {
    const clamped = Math.max(0, Math.min(127, parseInt(newIdx, 10)));
    setCurrentSlices((prev) => ({ ...prev, [plane]: clamped }));
    fetchSliceOnDemand(plane, clamped);
  };

  const handleResetToPeak = (plane) => {
    const peakIdx = defaultSlices[plane] ?? 64;
    setCurrentSlices((prev) => ({ ...prev, [plane]: peakIdx }));
  };

  // Derive current image sources
  const currentCacheKey = `${activePlane}_${activeSliceIdx}`;
  const currentSliceData = sliceCache[currentCacheKey] || xaiData?.key_slices?.[activePlane] || {};

  // ── Metrics extraction ────────────────────────────────────────────────
  const peakVoxel = xaiData?.peak_voxel || [64, 64, 64];
  const peakRas = xaiData?.peak_voxel_ras_mm || [0.0, 0.0, 0.0];
  const hemisphere = xaiData?.hemisphere || 'Central';
  const rawPeak = typeof xaiData?.raw_peak === 'number' ? xaiData.raw_peak.toFixed(4) : '—';
  const tumorFraction = typeof xaiData?.fraction_in_tumor_mask === 'number'
    ? (xaiData.fraction_in_tumor_mask * 100).toFixed(1)
    : '0.0';
  const targetFraction = typeof xaiData?.fraction_in_target_class === 'number'
    ? (xaiData.fraction_in_target_class * 100).toFixed(1)
    : '0.0';

  const technical = xaiData?.technical || {};
  const meanProbability = typeof technical.mean_probability === 'number'
    ? (technical.mean_probability * 100).toFixed(1)
    : (typeof xaiData?.mean_probability === 'number' ? (xaiData.mean_probability * 100).toFixed(1) : '—');

  // Spacing handling: never default to 1.0 mm if missing; show re-upload required
  const hasValidSpacing = Array.isArray(technical.spacing_mm) && technical.spacing_mm.length === 3;
  const spacingMm = hasValidSpacing ? technical.spacing_mm : (Array.isArray(xaiData?.spacing_mm) ? xaiData.spacing_mm : null);

  const tumorVolume = typeof technical.tumor_volume_cm3 === 'number'
    ? technical.tumor_volume_cm3.toFixed(3)
    : (typeof xaiData?.tumor_volume_cm3 === 'number'
        ? xaiData.tumor_volume_cm3.toFixed(3)
        : (spacingMm ? '—' : 're-upload required'));

  // Calculate voxel aspect ratio for current active plane:
  // Coronal: height (Z) / width (X) = spacing_z / spacing_x
  // Sagittal: height (Z) / width (Y) = spacing_z / spacing_y
  // Axial: height (Y) / width (X) = spacing_y / spacing_x (usually 1.0)
  const planeAspect = activePlane === 'coronal'
    ? (spacingMm ? spacingMm[2] / spacingMm[0] : 0.6458)
    : activePlane === 'sagittal'
      ? (spacingMm ? spacingMm[2] / spacingMm[1] : 0.6458)
      : (spacingMm ? spacingMm[1] / spacingMm[0] : 1.0);

  const explanation = xaiData?.explanation || {};

  // ── Tab configuration ─────────────────────────────────────────────────
  const viewTabs = [
    { id: 'axial',       label: 'Axial',       title: 'Horizontal top-to-bottom plane (Axis 2)' },
    { id: 'sagittal',    label: 'Sagittal',     title: 'Vertical left-to-right plane (Axis 0)'   },
    { id: 'coronal',     label: 'Coronal',      title: 'Vertical frontal-occipital plane (Axis 1)' },
    { id: 'interactive', label: 'Interactive',  title: 'Multi-plane interactive volume scrubber' },
  ];

  const planeNames = {
    axial: 'Axial',
    sagittal: 'Sagittal',
    coronal: 'Coronal',
  };

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fit, minmax(380px, 1fr))',
        gap: '24px',
        width: '100%',
      }}
    >
      {/* ══════════════════════════════════════════════════════════════
          LEFT PANEL – Image Slice Viewer
      ══════════════════════════════════════════════════════════════ */}
      <div
        className="glass-card"
        style={{
          padding: '24px',
          background: 'rgba(15,15,25,0.75)',
          border: '1px solid rgba(255,255,255,0.06)',
          borderRadius: '16px',
          display: 'flex',
          flexDirection: 'column',
          gap: '18px',
        }}
      >
        {/* ── View Selection Tabs ── */}
        <div
          style={{
            display: 'flex',
            gap: '4px',
            background: 'rgba(255,255,255,0.03)',
            padding: '4px',
            borderRadius: '8px',
            border: '1px solid rgba(255,255,255,0.06)',
          }}
        >
          {viewTabs.map(({ id, label, title }) => (
            <button
              key={id}
              title={title}
              onClick={() => setViewType(id)}
              style={{
                flex: 1,
                background: viewType === id ? 'rgba(70,241,197,0.15)' : 'transparent',
                border: 'none',
                color: viewType === id ? '#46f1c5' : 'rgba(255,255,255,0.5)',
                padding: '8px 4px',
                borderRadius: '6px',
                fontSize: '11px',
                fontWeight: '600',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                cursor: 'pointer',
                transition: 'all 0.2s ease',
              }}
            >
              {label}
            </button>
          ))}
        </div>

        {/* ── Interactive plane picker (visible only in Interactive mode) ── */}
        {viewType === 'interactive' && (
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              background: 'rgba(255,255,255,0.02)',
              border: '1px solid rgba(255,255,255,0.05)',
              borderRadius: '8px',
              padding: '6px 12px',
            }}
          >
            <span style={{ fontSize: '11px', color: 'rgba(255,255,255,0.5)' }}>Interactive Plane:</span>
            <div style={{ display: 'flex', gap: '6px' }}>
              {['axial', 'sagittal', 'coronal'].map((p) => (
                <button
                  key={p}
                  onClick={() => setInteractivePlane(p)}
                  style={{
                    background: interactivePlane === p ? 'rgba(70,241,197,0.2)' : 'rgba(255,255,255,0.04)',
                    border: interactivePlane === p ? '1px solid rgba(70,241,197,0.4)' : '1px solid transparent',
                    color: interactivePlane === p ? '#46f1c5' : 'rgba(255,255,255,0.6)',
                    padding: '3px 10px',
                    borderRadius: '4px',
                    fontSize: '10px',
                    fontWeight: '600',
                    cursor: 'pointer',
                    textTransform: 'capitalize',
                  }}
                >
                  {p}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* ── Main display viewport ── */}
        <div
          style={{
            position: 'relative',
            display: 'flex',
            justifyContent: 'center',
            alignItems: 'center',
            background: '#040408',
            borderRadius: '12px',
            border: '1px solid rgba(255,255,255,0.06)',
            overflow: 'hidden',
            padding: '16px',
            minHeight: '360px',
          }}
        >
          <LayeredSliceView
            mriSrc={currentSliceData.mri_png}
            heatmapSrc={currentSliceData.heatmap_png}
            overlaySrc={currentSliceData.overlay_png}
            showContour={showContour}
            opacity={opacity}
            label={`${planeNames[activePlane]} · Slice ${activeSliceIdx + 1} / 128 ${activeSliceIdx === defaultSlices[activePlane] ? '★ (Peak Focus)' : ''}`}
            size={340}
            aspectRatio={planeAspect}
            isLoading={isFetchingSlice}
            labelBelow={activePlane === 'sagittal' || activePlane === 'coronal'}
          />

          {/* ── Colormap Legend ── */}
          <div
            style={{
              position: 'absolute',
              top: '12px',
              right: '12px',
              display: 'flex',
              flexDirection: 'column',
              gap: '4px',
              background: 'rgba(0,0,0,0.7)',
              padding: '8px 10px',
              borderRadius: '8px',
              fontSize: '10px',
              color: 'rgba(255,255,255,0.75)',
              border: '1px solid rgba(255,255,255,0.08)',
              backdropFilter: 'blur(4px)',
            }}
          >
            <div style={{ fontSize: '9px', color: 'rgba(255,255,255,0.4)', marginBottom: '2px', textTransform: 'uppercase', letterSpacing: '0.07em' }}>
              Attention (Jet)
            </div>
            {[
              { color: '#ff0000', label: 'Max Peak' },
              { color: '#ffff00', label: 'High' },
              { color: '#00ffff', label: 'Moderate' },
              { color: 'rgba(0,0,255,0.6)', label: 'Cutoff (<0.2)' },
            ].map(({ color, label }) => (
              <div key={label} style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                <div style={{ width: '8px', height: '8px', borderRadius: '50%', background: color, flexShrink: 0 }} />
                <span>{label}</span>
              </div>
            ))}
          </div>
        </div>

        {/* ── Slice Navigation Slider (All 128 slices) ── */}
        <div
          style={{
            background: 'rgba(255,255,255,0.02)',
            padding: '12px 14px',
            borderRadius: '10px',
            border: '1px solid rgba(255,255,255,0.04)',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px',
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              fontSize: '11px',
              color: 'rgba(255,255,255,0.6)',
              fontFamily: 'Roboto Mono, monospace',
            }}
          >
            <span>{planeNames[activePlane]} Slice Scrubbing</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{ color: '#46f1c5', fontWeight: 'bold' }}>
                {activeSliceIdx + 1} / 128
              </span>
              {activeSliceIdx !== defaultSlices[activePlane] && (
                <button
                  onClick={() => handleResetToPeak(activePlane)}
                  style={{
                    background: 'rgba(70,241,197,0.1)',
                    border: '1px solid rgba(70,241,197,0.25)',
                    borderRadius: '4px',
                    padding: '2px 6px',
                    fontSize: '9px',
                    color: '#46f1c5',
                    cursor: 'pointer',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '4px',
                  }}
                  title="Jump to Grad-CAM peak slice"
                >
                  <Crosshair size={10} /> Peak
                </button>
              )}
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <button
              onClick={() => handleSliceChange(activePlane, activeSliceIdx - 1)}
              style={{
                background: 'rgba(255,255,255,0.05)',
                border: 'none',
                borderRadius: '4px',
                width: '28px',
                height: '28px',
                color: 'white',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <ChevronLeft size={14} />
            </button>
            <input
              type="range"
              min={0}
              max={127}
              value={activeSliceIdx}
              onChange={(e) => handleSliceChange(activePlane, e.target.value)}
              style={{ flex: 1, accentColor: '#46f1c5', height: '4px', cursor: 'pointer' }}
            />
            <button
              onClick={() => handleSliceChange(activePlane, activeSliceIdx + 1)}
              style={{
                background: 'rgba(255,255,255,0.05)',
                border: 'none',
                borderRadius: '4px',
                width: '28px',
                height: '28px',
                color: 'white',
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <ChevronRight size={14} />
            </button>
          </div>
        </div>

        {/* ── Opacity and Overlay Controls ── */}
        <div
          style={{
            background: 'rgba(255,255,255,0.02)',
            padding: '14px 16px',
            borderRadius: '10px',
            border: '1px solid rgba(255,255,255,0.05)',
            display: 'flex',
            flexDirection: 'column',
            gap: '12px',
          }}
        >
          {/* Header row */}
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px', color: 'rgba(255,255,255,0.6)' }}>
              <Layers size={14} />
              <span>Heatmap Overlay Opacity</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
              <button
                type="button"
                onClick={() => setShowContour(!showContour)}
                style={{
                  background: showContour ? 'rgba(70,241,197,0.15)' : 'rgba(255,255,255,0.04)',
                  border: showContour ? '1px solid rgba(70,241,197,0.35)' : '1px solid rgba(255,255,255,0.08)',
                  padding: '3px 8px',
                  borderRadius: '6px',
                  fontSize: '10px',
                  color: showContour ? '#46f1c5' : 'rgba(255,255,255,0.6)',
                  cursor: 'pointer',
                }}
              >
                {showContour ? '✓ Tumour Mask Contour' : '+ Tumour Contour'}
              </button>
              <div
                style={{
                  background: 'rgba(70,241,197,0.1)',
                  border: '1px solid rgba(70,241,197,0.25)',
                  padding: '2px 8px',
                  borderRadius: '12px',
                  fontSize: '11px',
                  fontFamily: 'Roboto Mono, monospace',
                  color: '#46f1c5',
                  fontWeight: 'bold',
                }}
              >
                {Math.round(opacity * 100)}%
              </div>
            </div>
          </div>

          {/* Slider */}
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.35)' }}>MRI Only</span>
            <input
              type="range"
              min={0}
              max={1}
              step={0.02}
              value={opacity}
              onChange={(e) => setOpacity(parseFloat(e.target.value))}
              style={{ flex: 1, accentColor: '#46f1c5', height: '4px', cursor: 'pointer' }}
            />
            <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.35)' }}>Heatmap Only</span>
          </div>

          {/* Presets */}
          <div style={{ display: 'flex', gap: '6px' }}>
            {[
              { label: 'MRI Only', value: 0 },
              { label: '35%', value: 0.35 },
              { label: '60% ★', value: 0.60 },
              { label: '85%', value: 0.85 },
              { label: 'Heatmap Only', value: 1.0 },
            ].map(({ label, value }) => (
              <button
                key={label}
                onClick={() => setOpacity(value)}
                style={{
                  flex: 1,
                  background: Math.abs(opacity - value) < 0.02 ? 'rgba(70,241,197,0.2)' : 'rgba(255,255,255,0.03)',
                  border: Math.abs(opacity - value) < 0.02 ? '1px solid rgba(70,241,197,0.4)' : '1px solid rgba(255,255,255,0.05)',
                  color: Math.abs(opacity - value) < 0.02 ? '#46f1c5' : 'rgba(255,255,255,0.5)',
                  borderRadius: '6px',
                  padding: '4px 2px',
                  fontSize: '10px',
                  cursor: 'pointer',
                  fontWeight: '600',
                  whiteSpace: 'nowrap',
                }}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* ── 3-Plane Thumbnails Strip ── */}
        <div style={{ display: 'flex', gap: '10px' }}>
          {['axial', 'sagittal', 'coronal'].map((planeKey) => {
            const peakSlice = defaultSlices[planeKey] ?? 64;
            const thumbKey = `${planeKey}_${peakSlice}`;
            const thumbData = sliceCache[thumbKey] || xaiData?.key_slices?.[planeKey] || {};
            const isSelected = activePlane === planeKey;

            return (
              <button
                key={planeKey}
                onClick={() => {
                  setViewType(planeKey);
                  if (viewType === 'interactive') setInteractivePlane(planeKey);
                }}
                title={`View ${planeNames[planeKey]} peak slice`}
                style={{
                  flex: 1,
                  position: 'relative',
                  padding: 0,
                  border: isSelected ? '2px solid #46f1c5' : '2px solid rgba(255,255,255,0.08)',
                  borderRadius: '8px',
                  overflow: 'hidden',
                  cursor: 'pointer',
                  background: '#040408',
                  aspectRatio: '1',
                  transition: 'border-color 0.2s',
                }}
              >
                {thumbData.mri_png && (
                  <img
                    src={thumbData.mri_png}
                    alt={`${planeKey} mri`}
                    style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'contain' }}
                  />
                )}
                {thumbData.heatmap_png && (
                  <img
                    src={thumbData.heatmap_png}
                    alt={`${planeKey} heatmap`}
                    style={{
                      position: 'absolute',
                      inset: 0,
                      width: '100%',
                      height: '100%',
                      objectFit: 'contain',
                      opacity,
                      mixBlendMode: 'screen',
                    }}
                  />
                )}
                <div
                  style={{
                    position: 'absolute',
                    bottom: 0,
                    left: 0,
                    right: 0,
                    background: isSelected ? 'rgba(70,241,197,0.3)' : 'rgba(0,0,0,0.65)',
                    fontSize: '9px',
                    fontWeight: '700',
                    textTransform: 'uppercase',
                    color: isSelected ? '#46f1c5' : 'rgba(255,255,255,0.6)',
                    textAlign: 'center',
                    padding: '3px 0',
                    letterSpacing: '0.06em',
                  }}
                >
                  {planeKey} · S.{peakSlice + 1}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* ══════════════════════════════════════════════════════════════
          RIGHT PANEL – Objective Metrics & Honest Explanations
      ══════════════════════════════════════════════════════════════ */}
      <div style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
        
        {/* Quantitative Metrics Grid */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: '12px' }}>
          
          {/* Mean Predicted Probability */}
          <div
            className="glass-card"
            style={{
              padding: '16px',
              background: 'rgba(255,255,255,0.02)',
              border: '1px solid rgba(255,255,255,0.05)',
              borderRadius: '12px',
            }}
          >
            <div style={{ fontSize: '11px', color: 'rgba(255,255,255,0.45)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Mean Tumor Probability
            </div>
            <div style={{ fontSize: '22px', fontWeight: 'bold', color: '#46f1c5', marginTop: '4px' }}>
              {meanProbability}%
            </div>
            <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
              Softmax output over predicted lesion voxels
            </div>
          </div>

          {/* Spacing-Corrected Tumor Volume */}
          <div
            className="glass-card"
            style={{
              padding: '16px',
              background: 'rgba(255,255,255,0.02)',
              border: '1px solid rgba(255,255,255,0.05)',
              borderRadius: '12px',
            }}
          >
            <div style={{ fontSize: '11px', color: 'rgba(255,255,255,0.45)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Segmented Volume
            </div>
            <div style={{ fontSize: '22px', fontWeight: 'bold', color: '#f59e0b', marginTop: '4px' }}>
              {tumorVolume === 're-upload required' ? (
                <span style={{ fontSize: '13px', color: '#f59e0b', fontWeight: '500' }}>re-upload required</span>
              ) : (
                <>
                  {tumorVolume} <span style={{ fontSize: '12px', fontWeight: 'normal' }}>cm³</span>
                </>
              )}
            </div>
            <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
              {spacingMm ? `Spacing: ${spacingMm.map((s) => Number(s).toFixed(2)).join(' × ')} mm` : 're-upload required'}
            </div>
          </div>

          {/* Energy in Tumor Mask */}
          <div
            className="glass-card"
            style={{
              padding: '16px',
              background: 'rgba(255,255,255,0.02)',
              border: '1px solid rgba(255,255,255,0.05)',
              borderRadius: '12px',
            }}
          >
            <div style={{ fontSize: '11px', color: 'rgba(255,255,255,0.45)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              CAM Mass in Tumor
            </div>
            <div style={{ fontSize: '22px', fontWeight: 'bold', color: '#38bdf8', marginTop: '4px' }}>
              {tumorFraction}%
            </div>
            <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
              Fraction of Grad-CAM energy in predicted mask
            </div>
          </div>

          {/* Raw Un-Normalized Peak */}
          <div
            className="glass-card"
            style={{
              padding: '16px',
              background: 'rgba(255,255,255,0.02)',
              border: '1px solid rgba(255,255,255,0.05)',
              borderRadius: '12px',
            }}
          >
            <div style={{ fontSize: '11px', color: 'rgba(255,255,255,0.45)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Raw Unscaled Peak
            </div>
            <div style={{ fontSize: '22px', fontWeight: 'bold', color: '#a78bfa', marginTop: '4px', fontFamily: 'Roboto Mono' }}>
              {rawPeak}
            </div>
            <div style={{ fontSize: '10px', color: 'rgba(255,255,255,0.3)', marginTop: '2px' }}>
              Un-normalized peak gradient attribution
            </div>
          </div>
        </div>

        {/* Anatomical Localization Card */}
        <div
          className="glass-card"
          style={{
            padding: '16px 20px',
            background: 'rgba(255,255,255,0.02)',
            border: '1px solid rgba(255,255,255,0.05)',
            borderRadius: '12px',
            display: 'flex',
            flexDirection: 'column',
            gap: '8px',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: '12px', color: '#46f1c5', fontWeight: '600' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Compass size={15} />
              <span>Anatomical Localization & Brain Midline Analysis</span>
            </div>
            <span style={{ fontSize: '11px', padding: '3px 8px', borderRadius: '4px', background: 'rgba(70,241,197,0.1)', color: '#46f1c5' }}>
              Target Class: {xaiData?.target_class === 'wt' ? 'Whole Tumour (WT)' : 'Enhancing Tumour (ET)'}
            </span>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', marginTop: '4px' }}>
            <div style={{ background: 'rgba(255,255,255,0.02)', padding: '8px 10px', borderRadius: '6px' }}>
              <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'block' }}>CAM PEAK (ARRAY)</span>
              <span style={{ fontSize: '12px', fontFamily: 'Roboto Mono', color: '#fff' }}>
                ({peakVoxel.join(', ')})
              </span>
            </div>
            <div style={{ background: 'rgba(255,255,255,0.02)', padding: '8px 10px', borderRadius: '6px' }}>
              <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'block' }}>CAM PEAK (mm from volume origin)</span>
              <span style={{ fontSize: '12px', fontFamily: 'Roboto Mono', color: '#46f1c5' }}>
                ({peakRas.map((v) => Number(v).toFixed(1)).join(', ')})
              </span>
            </div>
            <div style={{ background: 'rgba(255,255,255,0.02)', padding: '8px 10px', borderRadius: '6px' }}>
              <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'block' }}>CAM PEAK HEMISPHERE</span>
              <span style={{ fontSize: '12px', fontWeight: '600', color: '#fff' }}>
                {hemisphere} {typeof xaiData?.signed_distance_midline_mm === 'number' ? `(${xaiData.signed_distance_midline_mm > 0 ? '+' : ''}${xaiData.signed_distance_midline_mm} mm)` : ''}
              </span>
            </div>
          </div>

          {/* Predicted Tumor Centroid Row */}
          {xaiData?.tumor_centroid && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '10px', marginTop: '2px', borderTop: '1px solid rgba(255,255,255,0.04)', paddingTop: '8px' }}>
              <div style={{ background: 'rgba(255,255,255,0.02)', padding: '8px 10px', borderRadius: '6px' }}>
                <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'block' }}>TUMOR CENTROID (ARRAY)</span>
                <span style={{ fontSize: '12px', fontFamily: 'Roboto Mono', color: '#eab308' }}>
                  ({xaiData.tumor_centroid.map((v) => Number(v).toFixed(1)).join(', ')})
                </span>
              </div>
              <div style={{ background: 'rgba(255,255,255,0.02)', padding: '8px 10px', borderRadius: '6px' }}>
                <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'block' }}>TUMOR CENTROID (mm from volume origin)</span>
                <span style={{ fontSize: '12px', fontFamily: 'Roboto Mono', color: '#eab308' }}>
                  ({(xaiData.tumor_centroid_ras_mm || []).map((v) => Number(v).toFixed(1)).join(', ')})
                </span>
              </div>
              <div style={{ background: 'rgba(255,255,255,0.02)', padding: '8px 10px', borderRadius: '6px' }}>
                <span style={{ fontSize: '10px', color: 'rgba(255,255,255,0.4)', display: 'block' }}>TUMOR HEMISPHERE</span>
                <span style={{ fontSize: '12px', fontWeight: '600', color: '#eab308' }}>
                  {xaiData.tumor_hemisphere || '—'} {typeof xaiData?.tumor_signed_distance_midline_mm === 'number' ? `(${xaiData.tumor_signed_distance_midline_mm > 0 ? '+' : ''}${xaiData.tumor_signed_distance_midline_mm} mm)` : ''}
                </span>
              </div>
            </div>
          )}
        </div>

        {/* Honest Data-Driven Explanations Panel */}
        <div
          className="glass-card"
          style={{
            flex: 1,
            padding: '20px',
            background: 'rgba(15,15,25,0.75)',
            border: '1px solid rgba(255,255,255,0.06)',
            borderRadius: '16px',
            display: 'flex',
            flexDirection: 'column',
            gap: '14px',
          }}
        >
          {/* Explanation tabs */}
          <div style={{ display: 'flex', borderBottom: '1px solid rgba(255,255,255,0.08)', paddingBottom: '2px' }}>
            {[
              { id: 'clinical', icon: <FileText size={14} />, label: 'Objective Model Attribution' },
              { id: 'patient',  icon: <Sparkles size={14} />, label: 'Patient Guide' },
            ].map(({ id, icon, label }) => (
              <button
                key={id}
                onClick={() => setActiveExplanation(id)}
                style={{
                  background: 'none',
                  border: 'none',
                  borderBottom: activeExplanation === id ? '2px solid #46f1c5' : '2px solid transparent',
                  color: activeExplanation === id ? '#46f1c5' : 'rgba(255,255,255,0.5)',
                  padding: '8px 14px',
                  fontSize: '12px',
                  fontWeight: '600',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '6px',
                  transition: 'all 0.2s',
                }}
              >
                {icon}
                {label}
              </button>
            ))}
          </div>

          {/* Explanation content */}
          <div
            style={{
              flex: 1,
              overflowY: 'auto',
              maxHeight: '220px',
              fontSize: '13px',
              lineHeight: '1.6',
              color: 'rgba(255,255,255,0.85)',
              paddingRight: '6px',
            }}
          >
            {activeExplanation === 'clinical' ? (
              <div>
                <p style={{ marginTop: 0 }}>
                  {explanation.clinical || (
                    `3D Grad-CAM backpropagation targeting decoder layer 'conv3d_72' reveals peak gradient activation at voxel coordinate (${peakVoxel.join(', ')}) [RAS: (${peakRas.map(v => Number(v).toFixed(1)).join(', ')}) mm] in the ${hemisphere}. Approximately ${tumorFraction}% of total CAM energy is localized within the predicted tumor mask.`
                  )}
                </p>
                <div
                  style={{
                    marginTop: '12px',
                    background: 'rgba(70,241,197,0.03)',
                    border: '1px dashed rgba(70,241,197,0.2)',
                    padding: '10px 12px',
                    borderRadius: '8px',
                    fontSize: '11px',
                    color: 'rgba(70,241,197,0.85)',
                    display: 'flex',
                    gap: '8px',
                    alignItems: 'flex-start',
                  }}
                >
                  <Activity size={15} style={{ flexShrink: 0, marginTop: '2px' }} />
                  <span>
                    <strong>Feature Attribution Note:</strong> This map indicates spatial regions where feature representations contributed positively to the model's pre-softmax logits. It does not determine histological subtype or clinical staging.
                  </span>
                </div>
              </div>
            ) : (
              <div>
                <p style={{ marginTop: 0 }}>
                  {explanation.patient_friendly || (
                    `This visual explanation shows where the computer model focused its attention when analyzing your brain scan. The colored heatmap highlights areas that contributed most to identifying the anomaly. You can use the slider to adjust how strongly the highlight is displayed over your MRI.`
                  )}
                </p>
                <div
                  style={{
                    marginTop: '12px',
                    background: 'rgba(245,158,11,0.03)',
                    border: '1px dashed rgba(245,158,11,0.2)',
                    padding: '10px 12px',
                    borderRadius: '8px',
                    fontSize: '11px',
                    color: 'rgba(245,158,11,0.85)',
                    display: 'flex',
                    gap: '8px',
                    alignItems: 'flex-start',
                  }}
                >
                  <Eye size={15} style={{ flexShrink: 0, marginTop: '2px' }} />
                  <span>
                    <strong>How to read this scan:</strong> Bright red and yellow spots indicate high network attention. The map does not show tumor borders directly, but rather where the algorithm looked most closely.
                  </span>
                </div>
              </div>
            )}
          </div>
        </div>

      </div>
    </div>
  );
}
