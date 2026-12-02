import React, { StrictMode, act } from 'react';
import { createRoot } from 'react-dom/client';
import { renderToString } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { PatientProvider } from '../src/context/PatientContext';
import usePatientStore from '../src/store/patientStore';
import useLiveTelemetry, { resetTelemetryHubsForTests } from '../src/hooks/useLiveTelemetry';
import LiveTrace from '../src/components/LiveTrace';
import SourceBadge, { resolveSourceLabel } from '../src/components/SourceBadge';
import BandPowerPanel from '../src/components/BandPowerPanel';
import VitalsCards from '../src/components/VitalsCards';
import IoTMonitoringPage from '../src/pages/IoTMonitoringPage';
import TwinViewerPage from '../src/pages/TwinViewerPage';
import useUploadStore from '../src/store/uploadStore';
import api from '../src/api/client';

function HookProbe({ patientId, WebSocketImpl, onSnapshot }) {
  const state = useLiveTelemetry(patientId, { WebSocketImpl });
  onSnapshot(state);
  return (
    <div data-testid="hook-probe" data-source={state.source || 'none'}>
      {state.deviceOnline ? 'ONLINE' : 'OFFLINE'}
    </div>
  );
}

export function renderLiveTraceSSR({ off = 0, label = 'Channel 1 — ECG check' } = {}) {
  const dummyBuffersRef = {
    current: {
      fs: 250,
      capacity: 1000,
      ch1: new Float32Array(1000),
      ch2: new Float32Array(1000),
      writeIdx: 0,
      count: 0,
    },
  };
  return renderToString(
    <LiveTrace
      channelKey="ch1"
      label={label}
      off={off}
      buffersRef={dummyBuffersRef}
      deviceActive={true}
    />
  );
}

export function renderIoTPageSSR() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderToString(
    <QueryClientProvider client={queryClient}>
      <PatientProvider>
        <MemoryRouter>
          <IoTMonitoringPage />
        </MemoryRouter>
      </PatientProvider>
    </QueryClientProvider>
  );
}

export function renderBandPanelSSR({ mode = 'ecg_check', off1 = 0, off2 = 0, bands = null, source = null } = {}) {
  return renderToString(
    <BandPowerPanel mode={mode} off1={off1} off2={off2} bands={bands} quality={bands?.quality ?? null} source={source} />
  );
}

export function renderVitalsCardsSSR(props = {}) {
  return renderToString(<VitalsCards {...props} />);
}

export async function runStrictModeSingleSocketTest(container, MockWebSocket) {
  resetTelemetryHubsForTests();
  MockWebSocket.reset();

  let latest = null;
  const root = createRoot(container);

  await act(async () => {
    root.render(
      <StrictMode>
        <HookProbe
          patientId="PAT-STRICT-01"
          WebSocketImpl={MockWebSocket}
          onSnapshot={(s) => {
            latest = s;
          }}
        />
      </StrictMode>
    );
  });

  const countAfterStrictMount = MockWebSocket.instances.length;
  const firstWs = MockWebSocket.instances[0];

  // Simulate open + 100 ms frame (25 samples @ 250 Hz)
  await act(async () => {
    firstWs.simulateOpen();
    firstWs.simulateMessage({
      type: 'frame',
      fs: 250,
      ch1: Array.from({ length: 25 }, (_, i) => i * 0.01),
      ch2: Array.from({ length: 25 }, (_, i) => i * 0.02),
      off1: 0,
      off2: 0,
      hr: 73,
      temp: 36.6,
      source: 'live',
      mode: 'ecg_check',
    });
  });

  const ringCountAfterFrame = latest?.buffersRef?.current?.count ?? 0;
  const ringCapacity = latest?.buffersRef?.current?.capacity ?? 0;
  const hasRawSamplesInState = 'ch1' in (latest || {}) || 'ch2' in (latest || {});

  // Switch selected patient -> old socket must close and new socket must open
  await act(async () => {
    root.render(
      <StrictMode>
        <HookProbe
          patientId="PAT-STRICT-02"
          WebSocketImpl={MockWebSocket}
          onSnapshot={(s) => {
            latest = s;
          }}
        />
      </StrictMode>
    );
  });

  const firstWsClosedOnSwitch = firstWs.closed;
  const totalSocketsAfterSwitch = MockWebSocket.instances.length;
  const secondWsUrl = MockWebSocket.instances[1]?.url || '';

  await act(async () => {
    root.unmount();
  });
  resetTelemetryHubsForTests();

  return {
    countAfterStrictMount,
    ringCountAfterFrame,
    ringCapacity,
    hasRawSamplesInState,
    firstWsClosedOnSwitch,
    totalSocketsAfterSwitch,
    secondWsUrl,
  };
}

export async function runIoTPageStalenessAndElectrodeOffTest(container, MockWebSocket, waitMs) {
  resetTelemetryHubsForTests();
  MockWebSocket.reset();
  const prevAdapter = api.defaults.adapter;
  api.defaults.adapter = async (config) => ({
    data: { mode: 'ecg_check', device_connected: false, source: null },
    status: 200,
    statusText: 'OK',
    headers: {},
    config,
  });

  usePatientStore.setState({
    isInitialized: true,
    patients: [
      {
        id: 'PAT-IOT-01',
        first_name: 'Ayesha',
        last_name: 'Khan',
        dob: '1992-06-15',
        gender: 'Female',
      },
    ],
  });

  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const root = createRoot(container);

  await act(async () => {
    root.render(
      <StrictMode>
        <QueryClientProvider client={queryClient}>
          <PatientProvider>
            <MemoryRouter>
              <IoTMonitoringPage />
            </MemoryRouter>
          </PatientProvider>
        </QueryClientProvider>
      </StrictMode>
    );
  });

  // PatientProvider useEffect sets selectedPatientId on mount; flush once more if needed
  await act(async () => {
    await waitMs(30);
  });

  const initialHtml = container.toHtml();
  const ws = MockWebSocket.instances[0];

  // Push a fresh LIVE frame with off1 = 0
  await act(async () => {
    ws.simulateOpen();
    ws.simulateMessage({
      type: 'frame',
      fs: 250,
      ch1: Array.from({ length: 25 }, () => 0.15),
      ch2: Array.from({ length: 25 }, () => 0.25),
      off1: 0,
      off2: 0,
      hr: 76,
      temp: 36.7,
      source: 'live',
      mode: 'ecg_check',
    });
  });

  const liveHtml = container.toHtml();

  // Push a frame with off1 = 1 (leads-off on channel 1)
  await act(async () => {
    ws.simulateMessage({
      type: 'frame',
      fs: 250,
      ch1: Array.from({ length: 25 }, () => 0.0),
      ch2: Array.from({ length: 25 }, () => 0.25),
      off1: 1,
      off2: 0,
      hr: 76,
      temp: 36.7,
      source: 'live',
      mode: 'ecg_check',
    });
  });

  const leadsOffHtml = container.toHtml();

  // Stop sending frames and wait > 3 s (3400 ms) so page transitions to NO DEVICE
  await act(async () => {
    await waitMs(3400);
  });

  const staleHtml = container.toHtml();

  await act(async () => {
    root.unmount();
  });
  api.defaults.adapter = prevAdapter;
  resetTelemetryHubsForTests();

  return {
    socketCount: MockWebSocket.instances.length,
    initialHtml,
    liveHtml,
    leadsOffHtml,
    staleHtml,
  };
}

export async function runTwinViewerFixesTest(container, waitMs) {
  resetTelemetryHubsForTests();
  const prevAdapter = api.defaults.adapter;
  api.defaults.adapter = async (config) => {
    const url = String(config.url || '');
    if (url.includes('/viz/mesh')) {
      // Avoid mounting WebGL Canvas inside Node MiniDocument
      throw new Error('node-test-no-webgl');
    }
    if (url.includes('/upload/recent')) {
      return { data: [], status: 200, statusText: 'OK', headers: {}, config };
    }
    return {
      data: {
        patient_id: 'PAT-004',
        tumour: {
          upload_id: 'UP-58424',
          hemisphere: 'Left Hemisphere',
          volume_cm3: 89.559,
          centroid_centred_mm: [-18.5, -32.9, 15.7],
          centroid_mm_from_volume_origin: [101.5, 87.1, 93.2],
        },
        vitals: null,
        eeg: null,
        alerts: [],
      },
      status: 200,
      statusText: 'OK',
      headers: {},
      config,
    };
  };

  usePatientStore.setState({
    isInitialized: true,
    patients: [
      {
        id: 'PAT-004',
        first_name: 'shery',
        last_name: 'demo',
        dob: '2026-07-01', // 0 years -> must render "not recorded"
        gender: 'Male',
        updated_at: '2026-10-26T06:00:33Z',
      },
    ],
  });
  useUploadStore.setState({
    uploadId: null, // Test with no WebGL canvas trigger in Node DOM while recentUploads/twinState supplies UP-58424
    segmentation: {
      tumor_detected: true,
      tumor_volume_cm3: 89.559,
      confidence: 0.7946,
      hemisphere: 'Left Hemisphere',
      orientation_version: 2,
    },
  });

  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const root = createRoot(container);

  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <PatientProvider>
          <MemoryRouter>
            <TwinViewerPage />
          </MemoryRouter>
        </PatientProvider>
      </QueryClientProvider>
    );
  });

  await act(async () => {
    await waitMs(40);
  });

  const html = container.toHtml();

  await act(async () => {
    root.unmount();
  });
  queryClient.clear();
  api.defaults.adapter = prevAdapter;
  usePatientStore.setState({ patients: [], isInitialized: false });
  useUploadStore.getState().clearUploads();
  resetTelemetryHubsForTests();

  return html;
}

export async function runTwinViewerExcludedTest(container, waitMs) {
  resetTelemetryHubsForTests();
  const prevAdapter = api.defaults.adapter;
  api.defaults.adapter = async (config) => {
    const url = String(config.url || '');
    if (url.includes('/viz/mesh')) {
      throw new Error('node-test-no-webgl');
    }
    if (url.includes('/upload/recent')) {
      return { data: [], status: 200, statusText: 'OK', headers: {}, config };
    }
    return {
      data: {
        patient_id: 'PAT-004',
        tumour: {
          upload_id: 'UP-58424',
          hemisphere: 'Left Hemisphere',
          volume_cm3: 89.559,
          centroid_centred_mm: [-18.5, -32.9, 15.7],
          centroid_mm_from_volume_origin: [101.5, 87.1, 93.2],
        },
        vitals: { off1: 0, off2: 1 }, // CH2 railed/off
        eeg: {
          ch1: { alpha: 2.0, good: false }, // CH1 artifact
          ch2: { alpha: 0.0, good: false }, // CH2 railed
          asymmetry: { alpha_asym: 2.5 },
        },
        alerts: [],
      },
      status: 200,
      statusText: 'OK',
      headers: {},
      config,
    };
  };

  usePatientStore.setState({
    isInitialized: true,
    patients: [
      {
        id: 'PAT-004',
        first_name: 'shery',
        last_name: 'demo',
        dob: '1990-01-01',
        gender: 'Male',
        updated_at: '2026-10-26T06:00:33Z',
      },
    ],
  });
  useUploadStore.setState({
    uploadId: null,
    segmentation: {
      tumor_detected: true,
      tumor_volume_cm3: 89.559,
      confidence: 0.7946,
      hemisphere: 'Left Hemisphere',
      orientation_version: 2,
    },
  });

  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  const root = createRoot(container);

  await act(async () => {
    root.render(
      <QueryClientProvider client={queryClient}>
        <PatientProvider>
          <MemoryRouter>
            <TwinViewerPage />
          </MemoryRouter>
        </PatientProvider>
      </QueryClientProvider>
    );
  });

  await act(async () => {
    await waitMs(40);
  });

  const html = container.toHtml();

  await act(async () => {
    root.unmount();
  });
  queryClient.clear();
  api.defaults.adapter = prevAdapter;
  usePatientStore.setState({ patients: [], isInitialized: false });
  useUploadStore.getState().clearUploads();
  resetTelemetryHubsForTests();

  return html;
}

export { SourceBadge, resolveSourceLabel, VitalsCards };
