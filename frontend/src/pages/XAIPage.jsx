import React, { useState, useEffect, useRef, useCallback } from 'react';
import { ArrowLeft, Brain, ShieldAlert, Sparkles, Activity, Info, AlertTriangle } from 'lucide-react';
import { usePatient } from '../context/PatientContext';
import useUploadStore from '../store/uploadStore';
import { useRecentUploads } from '../hooks/useUpload';
import api from '../api/client';
import axios from 'axios';
import { toast } from 'react-hot-toast';
import SaliencyViewer from '../components/SaliencyViewer';

// Module-level in-flight promise cache to deduplicate concurrent requests for the same (upload_id, target)
const inFlightGradCAM = new Map();

export default function XAIPage({ onNavigate }) {
  const { selectedPatientId, selectedPatient } = usePatient();
  const { uploadId } = useUploadStore();
  const { data: recentUploads = [] } = useRecentUploads(1);

  const [target, setTarget] = useState('et'); // 'et' (Enhancing Tumour) or 'wt' (Whole Tumour)
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState(null);
  const [xaiData, setXaiData] = useState(null);
  const [retryCount, setRetryCount] = useState(0);

  const abortControllerRef = useRef(null);
  const userCanceledRef = useRef(false);
  const mountedRef = useRef(true);
  const executeFetch = useRef(null);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const urlParamUploadId = typeof window !== 'undefined'
    ? new URLSearchParams(window.location.search).get('upload_id')
    : null;
  const activeUploadId = urlParamUploadId || uploadId || (recentUploads?.[0]?.status === 'Completed' ? recentUploads[0].upload_id : null);

  const fetchGradCAM = useCallback((bypassCache = false) => {
    if (!activeUploadId) return;

    const cacheKey = `xai_gradcam_${activeUploadId}_${target}`;
    if (!bypassCache) {
      const stored = sessionStorage.getItem(cacheKey);
      if (stored) {
        try {
          const parsed = JSON.parse(stored);
          if (parsed?.key_slices?.axial?.mri_png || parsed?.status === 'no_target_region') {
            setXaiData(parsed);
            setError(null);
            setIsLoading(false);
            return;
          }
          sessionStorage.removeItem(cacheKey);
        } catch {
          sessionStorage.removeItem(cacheKey);
        }
      }
    }

    userCanceledRef.current = false;
    setIsLoading(true);
    setError(null);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    const requestKey = `${activeUploadId}_${target}`;
    let entry = inFlightGradCAM.get(requestKey);

    if (!entry) {
      const abortHub = new AbortController();
      console.log(`[XAIPage] Launching single 3D Grad-CAM request for upload_id: ${activeUploadId}, target: ${target}`);
      const promise = api.get(`/xai/gradcam/${activeUploadId}?target=${target}`, {
        signal: abortHub.signal,
        timeout: 120000,
      }).finally(() => {
        inFlightGradCAM.delete(requestKey);
      });

      entry = {
        promise,
        abort: () => abortHub.abort(),
        subscribers: 0,
      };
      inFlightGradCAM.set(requestKey, entry);
    }

    entry.subscribers += 1;

    entry.promise
      .then((response) => {
        if (!mountedRef.current) return;
        if (response.data?.status === 'success' || response.data?.status === 'no_target_region') {
          setXaiData(response.data);
          try {
            sessionStorage.setItem(cacheKey, JSON.stringify(response.data));
          } catch (storageErr) {
            console.warn("Session storage quota limit reached:", storageErr);
          }
          setError(null);
        } else {
          setError(response.data?.message || `Failed to compute 3D Grad-CAM map.`);
        }
      })
      .catch((err) => {
        const isCanceled =
          axios.isCancel(err) ||
          err?.name === 'CanceledError' ||
          err?.name === 'AbortError' ||
          err?.code === 'ERR_CANCELED' ||
          err?.message === 'canceled';

        if (isCanceled) {
          // Ignore cancellation: no toast, no error state
          return;
        }

        if (mountedRef.current && !userCanceledRef.current) {
          console.error(`3D Grad-CAM request error:`, err);
          setRetryCount((prev) => prev + 1);
          const errorMsg = err.response?.data?.detail || err.displayMessage || `Failed to compute 3D Grad-CAM map.`;
          setError(errorMsg);
          toast.error(errorMsg);
        }
      })
      .finally(() => {
        if (mountedRef.current) {
          setIsLoading(false);
        }
      });

    return () => {
      controller.abort();
      if (entry) {
        entry.subscribers = Math.max(0, entry.subscribers - 1);
        setTimeout(() => {
          if (entry.subscribers === 0) {
            entry.abort();
            inFlightGradCAM.delete(requestKey);
          }
        }, 50);
      }
    };
  }, [activeUploadId, target]);

  executeFetch.current = fetchGradCAM;

  useEffect(() => {
    const cleanup = fetchGradCAM(false);
    return () => {
      if (cleanup) cleanup();
    };
  }, [activeUploadId, target, fetchGradCAM]);

  const handleTargetChange = (newTarget) => {
    if (isLoading || newTarget === target) return;
    setTarget(newTarget);
    setRetryCount(0);
    setXaiData(null);
    setError(null);
  };

  const handleCancel = () => {
    userCanceledRef.current = true;
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
    const requestKey = `${activeUploadId}_${target}`;
    const entry = inFlightGradCAM.get(requestKey);
    if (entry) {
      entry.abort();
      inFlightGradCAM.delete(requestKey);
    }
    setIsLoading(false);
    setError('Analysis request was canceled.');
    toast.success('Calculation canceled');
  };

  const handleRetry = () => {
    setRetryCount(0);
    setXaiData(null);
    setError(null);
    userCanceledRef.current = false;
    const cacheKey = `xai_gradcam_${activeUploadId}_${target}`;
    sessionStorage.removeItem(cacheKey);
    const requestKey = `${activeUploadId}_${target}`;
    inFlightGradCAM.delete(requestKey);
    if (executeFetch.current) {
      executeFetch.current(true);
    }
  };

  if (!selectedPatientId || !selectedPatient) {
    return (
      <div className="page-content fade-in" style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '60vh', textAlign: 'center' }}>
        <Brain size={48} style={{ color: 'rgba(255,255,255,0.15)', marginBottom: '16px' }} />
        <h3 style={{ color: '#fff', fontSize: '16px', fontWeight: '600', margin: '0 0 8px 0' }}>No Patient Selected</h3>
        <p style={{ color: 'rgba(255,255,255,0.4)', fontSize: '13px', margin: '0 0 16px 0' }}>
          Please select a patient in the registry before accessing explainability.
        </p>
        <button onClick={() => onNavigate('patients')} className="btn-primary" style={{ padding: '8px 16px', fontSize: '12px' }}>
          Go to Patient Directory
        </button>
      </div>
    );
  }

  const activeUpload = recentUploads?.find(u => u.upload_id === activeUploadId);
  const orientationVersion = xaiData?.orientation_version ?? activeUpload?.orientation_version;
  const isOrientationOutdated = orientationVersion != null && orientationVersion < 2;

  return (
    <div className="page-content fade-in" style={{ display: 'flex', flexDirection: 'column', gap: '20px', padding: '24px', color: '#fff' }}>
      
      {/* Orientation Outdated Warning Banner */}
      {isOrientationOutdated && (
        <div style={{
          background: 'rgba(239, 68, 68, 0.12)',
          border: '1px solid rgba(239, 68, 68, 0.35)',
          borderRadius: '10px',
          padding: '12px 18px',
          display: 'flex',
          alignItems: 'center',
          gap: '12px',
          fontSize: '13px',
          color: '#f87171',
          fontFamily: 'Roboto Mono',
        }}>
          <AlertTriangle size={18} style={{ flexShrink: 0, color: '#ef4444' }} />
          <span>
            <strong>Orientation Outdated — Re-upload Required:</strong> Saliency maps for upload {activeUploadId} reflect legacy orientation indexing. Please re-upload for canonical RAS+ alignment.
          </span>
        </div>
      )}

      {/* Research Prototype Disclaimer Banner */}
      <div style={{
        background: 'rgba(245, 158, 11, 0.08)',
        border: '1px solid rgba(245, 158, 11, 0.25)',
        borderRadius: '10px',
        padding: '10px 16px',
        display: 'flex',
        alignItems: 'center',
        gap: '12px',
        fontSize: '12px',
        color: '#fbbf24',
      }}>
        <AlertTriangle size={16} style={{ flexShrink: 0 }} />
        <span>
          <strong>Research Prototype — Not for Clinical Use:</strong> 3D Grad-CAM feature attribution indicates network gradient focus on pre-softmax activations and does not by itself confirm biological tissue boundaries or histopathology.
        </span>
      </div>

      {/* Header bar */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '16px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <button
            onClick={() => onNavigate('ai-results')}
            style={{
              background: 'rgba(255,255,255,0.03)',
              border: '1px solid rgba(255,255,255,0.08)',
              borderRadius: '8px',
              width: '36px',
              height: '36px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              cursor: 'pointer',
              color: 'rgba(255,255,255,0.7)',
              transition: 'all 0.2s',
            }}
            title="Back to AI Results"
          >
            <ArrowLeft size={16} />
          </button>
          <div>
            <h1 style={{ fontSize: '20px', fontWeight: '700', margin: 0, color: '#fff', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Sparkles size={18} style={{ color: '#46f1c5' }} />
              Explainable AI — 3D Grad-CAM
            </h1>
            <p style={{ fontSize: '12px', color: 'rgba(255,255,255,0.4)', margin: '2px 0 0 0' }}>
              Full-volume gradient attribution targeting decoder layer conv3d_72 (3D U-Net)
            </p>
          </div>
        </div>

        {/* Target Region Switcher & Patient demographic card */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '16px', flexWrap: 'wrap' }}>
          {/* Target switcher */}
          <div
            style={{
              background: 'rgba(255,255,255,0.03)',
              border: '1px solid rgba(255,255,255,0.08)',
              borderRadius: '10px',
              padding: '6px 12px',
              display: 'flex',
              alignItems: 'center',
              gap: '10px',
              fontSize: '12px',
            }}
          >
            <span style={{ color: 'rgba(255,255,255,0.5)', fontWeight: '500', display: 'flex', alignItems: 'center', gap: '4px' }}>
              Target:
              <span title="Enhancing Tumour (ET): Class 3 logits. Whole Tumour (WT): Classes 1-3 aggregate logits.">
                <Info size={13} style={{ cursor: 'help', color: '#46f1c5' }} />
              </span>
            </span>

            <div style={{ display: 'flex', gap: '6px' }}>
              <button
                type="button"
                onClick={() => handleTargetChange('et')}
                disabled={isLoading}
                style={{
                  cursor: isLoading ? 'not-allowed' : 'pointer',
                  padding: '4px 10px',
                  borderRadius: '6px',
                  background: target === 'et' ? 'rgba(70,241,197,0.15)' : 'transparent',
                  border: target === 'et' ? '1px solid rgba(70,241,197,0.3)' : '1px solid transparent',
                  color: target === 'et' ? '#46f1c5' : 'rgba(255,255,255,0.6)',
                  fontWeight: target === 'et' ? '600' : '400',
                  fontSize: '11px',
                  transition: 'all 0.15s ease',
                  opacity: isLoading ? 0.5 : 1,
                }}
              >
                Enhancing Tumour (ET)
              </button>

              <button
                type="button"
                onClick={() => handleTargetChange('wt')}
                disabled={isLoading}
                style={{
                  cursor: isLoading ? 'not-allowed' : 'pointer',
                  padding: '4px 10px',
                  borderRadius: '6px',
                  background: target === 'wt' ? 'rgba(70,241,197,0.15)' : 'transparent',
                  border: target === 'wt' ? '1px solid rgba(70,241,197,0.3)' : '1px solid transparent',
                  color: target === 'wt' ? '#46f1c5' : 'rgba(255,255,255,0.6)',
                  fontWeight: target === 'wt' ? '600' : '400',
                  fontSize: '11px',
                  transition: 'all 0.15s ease',
                  opacity: isLoading ? 0.5 : 1,
                }}
              >
                Whole Tumour (WT)
              </button>
            </div>
          </div>

          <div style={{ background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.06)', borderRadius: '10px', padding: '6px 14px', fontSize: '12px', color: 'rgba(255,255,255,0.7)', display: 'flex', gap: '16px' }}>
            <div>
              <span style={{ color: 'rgba(255,255,255,0.3)', marginRight: '6px' }}>PATIENT:</span>
              <strong>{selectedPatient.name}</strong>
            </div>
            <div>
              <span style={{ color: 'rgba(255,255,255,0.3)', marginRight: '6px' }}>CASE ID:</span>
              <span style={{ fontFamily: 'Roboto Mono', color: '#46f1c5' }}>{selectedPatientId}</span>
            </div>
          </div>
        </div>
      </div>

      {/* Main Panel content */}
      {isLoading && (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '45vh', background: 'rgba(15, 15, 25, 0.4)', border: '1px solid rgba(255,255,255,0.04)', borderRadius: '16px', padding: '40px', gap: '16px' }}>
          <div className="mini-spinner" style={{ width: '36px', height: '36px', borderWidth: '3px' }} />
          <div style={{ textAlign: 'center', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '12px' }}>
            <h3 style={{ color: '#fff', fontSize: '15px', fontWeight: '600', margin: 0 }}>
              Computing Full-Volume 3D Grad-CAM...
            </h3>
            <p style={{ color: 'rgba(255,255,255,0.4)', fontSize: '12px', margin: 0, maxWidth: '420px', lineHeight: 1.5 }}>
              Calculating gradients with respect to pre-softmax logits for layer <code style={{ color: '#46f1c5' }}>conv3d_72</code> across the 128³ volume...
            </p>
            <button 
              onClick={handleCancel}
              className="btn-secondary"
              style={{ fontSize: '11px', padding: '5px 12px', borderColor: 'rgba(255,107,107,0.3)', color: '#FF6B6B', marginTop: '8px' }}
            >
              Cancel Calculation
            </button>
          </div>
        </div>
      )}

      {error && !isLoading && (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '40vh', background: 'rgba(239, 68, 68, 0.05)', border: '1px dashed rgba(239, 68, 68, 0.2)', borderRadius: '16px', padding: '40px', gap: '16px' }}>
          <ShieldAlert size={40} style={{ color: '#ef4444' }} />
          <div style={{ textAlign: 'center', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '8px' }}>
            <h3 style={{ color: '#ef4444', fontSize: '15px', fontWeight: '600', margin: 0 }}>3D Grad-CAM Calculation Error</h3>
            <p style={{ color: 'rgba(255,255,255,0.5)', fontSize: '12px', margin: '0 0 8px 0', maxWidth: '350px' }}>
              {error}
            </p>
            <div style={{ display: 'flex', gap: '10px' }}>
              <button 
                onClick={handleRetry}
                className="btn-primary" 
                style={{ fontSize: '12px', padding: '6px 16px' }}
              >
                Retry Analysis
              </button>
              <button 
                onClick={() => onNavigate('ai-results')}
                className="btn-secondary" 
                style={{ fontSize: '12px', padding: '6px 16px' }}
              >
                Return to Results
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Structured No Target Region state */}
      {!isLoading && !error && xaiData?.status === 'no_target_region' && (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '40vh', background: 'rgba(255,255,255,0.02)', border: '1px solid rgba(255,255,255,0.06)', borderRadius: '16px', padding: '40px', gap: '16px', textAlign: 'center' }}>
          <Brain size={44} style={{ color: 'rgba(70, 241, 197, 0.4)' }} />
          <div>
            <h3 style={{ color: '#fff', fontSize: '16px', fontWeight: '600', margin: '0 0 6px 0' }}>
              No Enhancing Tumour Predicted
            </h3>
            <p style={{ color: 'rgba(255,255,255,0.5)', fontSize: '13px', margin: 0, maxWidth: '440px', lineHeight: 1.5 }}>
              The segmentation model detected zero voxels for enhancing tumour (class 3) in this volume. 
              Switch target to Whole Tumour (WT) to compute Grad-CAM over all lesion sub-regions.
            </p>
          </div>
          <button
            onClick={() => handleTargetChange('wt')}
            className="btn-primary"
            style={{ fontSize: '12px', padding: '8px 18px', marginTop: '8px' }}
          >
            Compute Whole Tumour (WT) Grad-CAM
          </button>
        </div>
      )}

      {!isLoading && !error && xaiData?.status === 'success' && (
        <div className="fade-in">
          <SaliencyViewer xaiData={xaiData} uploadId={activeUploadId} target={target} />
        </div>
      )}

      {!isLoading && !error && !activeUploadId && (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '40vh', textAlign: 'center' }}>
          <Brain size={40} style={{ color: 'rgba(255,255,255,0.15)', marginBottom: '12px' }} />
          <h3 style={{ color: '#fff', fontSize: '15px', fontWeight: '600', margin: '0 0 6px 0' }}>No Active Scans</h3>
          <p style={{ color: 'rgba(255,255,255,0.4)', fontSize: '12px', margin: '0 0 16px 0' }}>
            There are no completed scans on record for this patient. Please upload an MRI scan first.
          </p>
          <button onClick={() => onNavigate('mri-upload')} className="btn-primary" style={{ fontSize: '12px' }}>
            Upload MRI Scan
          </button>
        </div>
      )}

    </div>
  );
}

