/**
 * hooks/useLiveTelemetry.js
 * -------------------------
 * Live telemetry WebSocket hook for NeuroTwinAI-Lite.
 *
 * Key guarantees:
 * 1. Connects to ws://<host>:8000/ws/live/{patientId}?token=<jwt> (or VITE_WS_URL if set).
 * 2. Module-level connection hub prevents duplicate sockets under React 19 <StrictMode>
 *    and closes the previous patient's socket immediately when selectedPatientId changes.
 * 3. Stores 250 Hz waveform samples in fixed 4-second Float32Array ring buffers in refs
 *    (never puts 250 Hz sample arrays into React state).
 * 4. Auto-reconnects with exponential backoff (except on 1008 policy rejection).
 * 5. Marks device offline after 3 s without frames (both client timer and server status).
 */

import { useState, useEffect, useRef, useCallback } from 'react';

const DEFAULT_FS = 250;
const RING_SECONDS = 4;
const STALE_MS = 3000;
const STRICTMODE_GRACE_MS = 60;

// Module-level connection hub keyed by `${patientId}::${token}`
const activeHubs = new Map();

export function resolveLiveWsUrl(patientId, token) {
  const envWs =
    typeof import.meta !== 'undefined' && import.meta.env && import.meta.env.VITE_WS_URL
      ? String(import.meta.env.VITE_WS_URL).trim()
      : '';

  let base;
  if (envWs) {
    base = envWs.replace(/\/$/, '');
  } else if (typeof window !== 'undefined' && window.location) {
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
    const rawHost = window.location.hostname || '127.0.0.1';
    const host = rawHost === 'localhost' ? '127.0.0.1' : rawHost;
    base = `${proto}://${host}:8000`;
  } else {
    base = 'ws://127.0.0.1:8000';
  }

  const encodedPid = encodeURIComponent(patientId);
  const encodedTok = encodeURIComponent(token || '');
  return `${base}/ws/live/${encodedPid}?token=${encodedTok}`;
}

function createRingBufferState(fs = DEFAULT_FS) {
  const capacity = Math.max(64, Math.round(fs * RING_SECONDS));
  return {
    fs,
    capacity,
    ch1: new Float32Array(capacity),
    ch2: new Float32Array(capacity),
    writeIdx: 0,
    count: 0,
    totalSamples: 0,
  };
}

function pushToRingBuffer(buf, ch1Arr, ch2Arr, frameFs) {
  if (frameFs && Math.abs(frameFs - buf.fs) > 1) {
    const resized = createRingBufferState(frameFs);
    buf.fs = resized.fs;
    buf.capacity = resized.capacity;
    buf.ch1 = resized.ch1;
    buf.ch2 = resized.ch2;
    buf.writeIdx = 0;
    buf.count = 0;
  }

  const n = Math.min(ch1Arr.length, ch2Arr.length);
  const cap = buf.capacity;
  for (let i = 0; i < n; i += 1) {
    buf.ch1[buf.writeIdx] = Number(ch1Arr[i]) || 0;
    buf.ch2[buf.writeIdx] = Number(ch2Arr[i]) || 0;
    buf.writeIdx = (buf.writeIdx + 1) % cap;
  }
  buf.count = Math.min(cap, buf.count + n);
  buf.totalSamples += n;
}

function createHub(hubKey, patientId, token, WebSocketCtor) {
  const hub = {
    hubKey,
    patientId,
    token,
    ws: null,
    subscribers: new Set(),
    closeTimer: null,
    reconnectTimer: null,
    staleInterval: null,
    backoffMs: 500,
    disposed: false,
    lastUiEmitMs: 0,
    ring: createRingBufferState(DEFAULT_FS),
    snapshot: {
      connected: false,
      deviceOnline: false,
      source: null,
      dataset: null,
      vitals: null,
      mode: 'ecg_check',
      hr: null,
      temp: null,
      off1: 0,
      off2: 0,
      bands: null,
      quality: null,
      lastSeen: null,
    },
    notify() {
      const snap = { ...hub.snapshot };
      hub.subscribers.forEach((fn) => fn(snap));
    },
    connect() {
      if (hub.disposed || !WebSocketCtor) return;
      if (hub.reconnectTimer) {
        clearTimeout(hub.reconnectTimer);
        hub.reconnectTimer = null;
      }

      const url = resolveLiveWsUrl(patientId, token);
      let ws;
      try {
        ws = new WebSocketCtor(url);
      } catch {
        hub.scheduleReconnect();
        return;
      }
      hub.ws = ws;

      ws.onopen = () => {
        if (hub.disposed || hub.ws !== ws) return;
        hub.backoffMs = 500;
        hub.snapshot.connected = true;
        hub.notify();
      };

      ws.onmessage = (event) => {
        if (hub.disposed || hub.ws !== ws) return;
        let msg;
        try {
          msg = JSON.parse(event.data);
        } catch {
          return;
        }
        if (!msg || typeof msg !== 'object') return;

        const nowMs = Date.now();

        if (msg.type === 'frame') {
          if (Array.isArray(msg.ch1) && Array.isArray(msg.ch2)) {
            pushToRingBuffer(hub.ring, msg.ch1, msg.ch2, msg.fs);
          }
          const prevSource = hub.snapshot.source;
          const prevMode = hub.snapshot.mode;
          const prevOff1 = hub.snapshot.off1;
          const prevOff2 = hub.snapshot.off2;
          const wasOnline = hub.snapshot.deviceOnline;

          hub.snapshot.deviceOnline = true;
          hub.snapshot.lastSeen = nowMs;
          hub.snapshot.source = msg.source || 'live';
          if (msg.dataset) hub.snapshot.dataset = msg.dataset;
          if (msg.mode) hub.snapshot.mode = msg.mode;
          if (typeof msg.hr === 'number') hub.snapshot.hr = msg.hr;
          if (typeof msg.temp === 'number') hub.snapshot.temp = msg.temp;
          // spo2 is optional per frame: absent/null (no finger) clears the value
          hub.snapshot.spo2 = typeof msg.spo2 === 'number' ? msg.spo2 : null;
          if (typeof msg.off1 === 'number') hub.snapshot.off1 = msg.off1;
          if (typeof msg.off2 === 'number') hub.snapshot.off2 = msg.off2;

          const urgentChange =
            !wasOnline ||
            prevSource !== hub.snapshot.source ||
            prevMode !== hub.snapshot.mode ||
            prevOff1 !== hub.snapshot.off1 ||
            prevOff2 !== hub.snapshot.off2;

          // Throttle React state updates to ~4 Hz while keeping 250 Hz ring buffer full-rate
          if (urgentChange || nowMs - hub.lastUiEmitMs >= 250) {
            hub.lastUiEmitMs = nowMs;
            hub.notify();
          }
        } else if (msg.type === 'bands') {
          hub.snapshot.bands = {
            ts: msg.ts,
            ch1: msg.ch1,
            ch2: msg.ch2,
            asym: msg.asym,
            quality: msg.quality,
          };
          if (typeof msg.quality === 'number') {
            hub.snapshot.quality = msg.quality;
          }
          if (msg.mode) hub.snapshot.mode = msg.mode;
          if (msg.source) hub.snapshot.source = msg.source;
          hub.notify();
        } else if (msg.type === 'status') {
          if (msg.device === 'offline') {
            hub.snapshot.deviceOnline = false;
          } else if (msg.device === 'online') {
            hub.snapshot.deviceOnline = true;
            hub.snapshot.lastSeen = nowMs;
            if (msg.source) hub.snapshot.source = msg.source;
            if (msg.dataset) hub.snapshot.dataset = msg.dataset;
            if (msg.vitals) hub.snapshot.vitals = msg.vitals;
          }
          if (msg.mode) hub.snapshot.mode = msg.mode;
          hub.notify();
        } else if (msg.type === 'mode' && msg.mode) {
          hub.snapshot.mode = msg.mode;
          hub.notify();
        }
      };

      ws.onerror = () => {
        // Handled cleanly in onclose
      };

      ws.onclose = (event) => {
        if (hub.ws === ws) {
          hub.ws = null;
        }
        if (hub.disposed) return;
        hub.snapshot.connected = false;
        hub.snapshot.deviceOnline = false;
        hub.notify();

        // Do not retry on 1008 policy/auth violation
        if (event && event.code === 1008) {
          return;
        }
        hub.scheduleReconnect();
      };
    },
    scheduleReconnect() {
      if (hub.disposed || hub.reconnectTimer) return;
      const delay = hub.backoffMs;
      hub.backoffMs = Math.min(5000, hub.backoffMs * 2);
      hub.reconnectTimer = setTimeout(() => {
        hub.reconnectTimer = null;
        hub.connect();
      }, delay);
    },
    setModeLocal(newMode) {
      hub.snapshot.mode = newMode;
      hub.notify();
    },
    dispose() {
      if (hub.disposed) return;
      hub.disposed = true;
      if (hub.closeTimer) {
        clearTimeout(hub.closeTimer);
        hub.closeTimer = null;
      }
      if (hub.reconnectTimer) {
        clearTimeout(hub.reconnectTimer);
        hub.reconnectTimer = null;
      }
      if (hub.staleInterval) {
        clearInterval(hub.staleInterval);
        hub.staleInterval = null;
      }
      if (hub.ws) {
        try {
          hub.ws.close(1000, 'Client unmounted');
        } catch {
          // Ignore close errors
        }
        hub.ws = null;
      }
    },
  };

  hub.staleInterval = setInterval(() => {
    if (hub.disposed) return;
    if (
      hub.snapshot.deviceOnline &&
      hub.snapshot.lastSeen &&
      Date.now() - hub.snapshot.lastSeen > STALE_MS
    ) {
      hub.snapshot.deviceOnline = false;
      hub.notify();
    }
  }, 500);

  hub.connect();
  return hub;
}

export function resetTelemetryHubsForTests() {
  for (const [, hub] of activeHubs.entries()) {
    hub.dispose();
  }
  activeHubs.clear();
}

export default function useLiveTelemetry(patientId, options = {}) {
  const { enabled = true, WebSocketImpl } = options;

  const [telemetry, setTelemetry] = useState({
    connected: false,
    deviceOnline: false,
    source: null,
    mode: 'ecg_check',
    hr: null,
    temp: null,
    off1: 0,
    off2: 0,
    bands: null,
    quality: null,
    lastSeen: null,
  });

  const buffersRef = useRef(createRingBufferState(DEFAULT_FS));
  const hubRef = useRef(null);

  useEffect(() => {
    if (!enabled || !patientId || typeof window === 'undefined') {
      buffersRef.current = createRingBufferState(DEFAULT_FS);
      setTelemetry({
        connected: false,
        deviceOnline: false,
        source: null,
        dataset: null,
        vitals: null,
        mode: 'ecg_check',
        hr: null,
        temp: null,
        off1: 0,
        off2: 0,
        bands: null,
        quality: null,
        lastSeen: null,
      });
      return undefined;
    }

    const token =
      typeof localStorage !== 'undefined' ? localStorage.getItem('neuro_token') || '' : '';
    const WSCtor = WebSocketImpl || globalThis.WebSocket;
    if (!WSCtor) return undefined;

    const hubKey = `${patientId}::${token}`;

    // Immediately close any unsubscribed hubs belonging to a different patientId
    for (const [existingKey, existingHub] of activeHubs.entries()) {
      if (existingKey !== hubKey && existingHub.subscribers.size === 0) {
        existingHub.dispose();
        activeHubs.delete(existingKey);
      }
    }

    let hub = activeHubs.get(hubKey);
    if (hub) {
      if (hub.closeTimer) {
        clearTimeout(hub.closeTimer);
        hub.closeTimer = null;
      }
    } else {
      hub = createHub(hubKey, patientId, token, WSCtor);
      activeHubs.set(hubKey, hub);
    }

    hubRef.current = hub;
    buffersRef.current = hub.ring;

    const handleSnapshot = (snap) => {
      setTelemetry(snap);
    };

    hub.subscribers.add(handleSnapshot);
    setTelemetry({ ...hub.snapshot });

    return () => {
      hub.subscribers.delete(handleSnapshot);
      if (hub.subscribers.size === 0) {
        hub.closeTimer = setTimeout(() => {
          if (hub.subscribers.size === 0) {
            hub.dispose();
            activeHubs.delete(hubKey);
          }
        }, STRICTMODE_GRACE_MS);
      }
    };
  }, [patientId, enabled, WebSocketImpl]);

  const setMode = useCallback((newMode) => {
    if (hubRef.current) {
      hubRef.current.setModeLocal(newMode);
    } else {
      setTelemetry((prev) => ({ ...prev, mode: newMode }));
    }
  }, []);

  const isFresh = Boolean(
    telemetry.deviceOnline &&
      telemetry.lastSeen &&
      Date.now() - telemetry.lastSeen <= STALE_MS
  );

  return {
    connected: telemetry.connected,
    deviceOnline: isFresh,
    source: isFresh ? telemetry.source : null,
    rawSource: telemetry.source,
    dataset: isFresh ? (telemetry.dataset ?? null) : null,
    vitals: isFresh ? (telemetry.vitals ?? null) : null,
    mode: telemetry.mode,
    setMode,
    hr: isFresh ? telemetry.hr : null,
    temp: isFresh ? telemetry.temp : null,
    spo2: isFresh ? telemetry.spo2 ?? null : null,
    off1: isFresh ? telemetry.off1 : 0,
    off2: isFresh ? telemetry.off2 : 0,
    bands: telemetry.bands,
    quality: telemetry.quality,
    lastSeen: telemetry.lastSeen,
    buffersRef,
  };
}

