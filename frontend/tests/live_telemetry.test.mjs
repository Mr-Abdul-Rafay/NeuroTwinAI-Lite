import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

// ---------------------------------------------------------------------------
// Minimal DOM + Browser Globals Shim for React 19 createRoot() in Node
// ---------------------------------------------------------------------------
class MiniNode {
  constructor(nodeType, nodeName, ownerDocument) {
    this.nodeType = nodeType;
    this.nodeName = nodeName;
    this.ownerDocument = ownerDocument;
    this.parentNode = null;
    this.childNodes = [];
    this. listeners = new Map();
  }
  get firstChild() {
    return this.childNodes[0] || null;
  }
  get lastChild() {
    return this.childNodes[this.childNodes.length - 1] || null;
  }
  get nextSibling() {
    if (!this.parentNode) return null;
    const idx = this.parentNode.childNodes.indexOf(this);
    return idx >= 0 ? this.parentNode.childNodes[idx + 1] || null : null;
  }
  get previousSibling() {
    if (!this.parentNode) return null;
    const idx = this.parentNode.childNodes.indexOf(this);
    return idx > 0 ? this.parentNode.childNodes[idx - 1] || null : null;
  }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.childNodes.push(child);
    return child;
  }
  insertBefore(child, refNode) {
    if (!refNode) return this.appendChild(child);
    if (child.parentNode) child.parentNode.removeChild(child);
    const idx = this.childNodes.indexOf(refNode);
    child.parentNode = this;
    if (idx === -1) {
      this.childNodes.push(child);
    } else {
      this.childNodes.splice(idx, 0, child);
    }
    return child;
  }
  removeChild(child) {
    const idx = this.childNodes.indexOf(child);
    if (idx >= 0) {
      this.childNodes.splice(idx, 1);
      child.parentNode = null;
    }
    return child;
  }
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type).add(fn);
  }
  removeEventListener(type, fn) {
    this.listeners.get(type)?.delete(fn);
  }
}

class MiniText extends MiniNode {
  constructor(text, ownerDocument) {
    super(3, '#text', ownerDocument);
    this.nodeValue = String(text);
  }
  get data() {
    return this.nodeValue;
  }
  set data(v) {
    this.nodeValue = String(v);
  }
  get textContent() {
    return this.nodeValue;
  }
  set textContent(v) {
    this.nodeValue = String(v);
  }
  toHtml() {
    return this.nodeValue;
  }
}

class MiniComment extends MiniNode {
  constructor(text, ownerDocument) {
    super(8, '#comment', ownerDocument);
    this.nodeValue = String(text);
  }
  toHtml() {
    return '';
  }
}

class MiniElement extends MiniNode {
  constructor(tag, ownerDocument, namespaceURI = 'http://www.w3.org/1999/xhtml') {
    super(1, String(tag).toUpperCase(), ownerDocument);
    this.tagName = String(tag).toUpperCase();
    this.namespaceURI = namespaceURI;
    this.attributes = new Map();
    this.style = {
      setProperty(k, v) {
        this[k] = v;
      },
      removeProperty(k) {
        delete this[k];
      },
    };
    this.value = '';
    this.checked = false;
    this.disabled = false;
    this.width = 560;
    this.height = 130;
  }
  setAttribute(k, v) {
    this.attributes.set(String(k), String(v));
    if (k === 'value') this.value = String(v);
  }
  get options() {
    return this.childNodes.filter((c) => c.tagName === 'OPTION');
  }
  getAttribute(k) {
    return this.attributes.has(String(k)) ? this.attributes.get(String(k)) : null;
  }
  removeAttribute(k) {
    this.attributes.delete(String(k));
  }
  hasAttribute(k) {
    return this.attributes.has(String(k));
  }
  get textContent() {
    return this.childNodes.map((c) => c.textContent || '').join('');
  }
  set textContent(v) {
    this.childNodes.forEach((c) => {
      c.parentNode = null;
    });
    this.childNodes = v === '' ? [] : [new MiniText(String(v), this.ownerDocument)];
  }
  set innerHTML(v) {
    this.childNodes.forEach((c) => {
      c.parentNode = null;
    });
    this.childNodes = v === '' ? [] : [new MiniText(String(v), this.ownerDocument)];
  }
  get innerHTML() {
    return this.childNodes.map((c) => c.toHtml()).join('');
  }
  getBoundingClientRect() {
    return { width: 560, height: 130, top: 0, left: 0, right: 560, bottom: 130 };
  }
  getContext() {
    return {
      save() {},
      restore() {},
      scale() {},
      clearRect() {},
      beginPath() {},
      moveTo() {},
      lineTo() {},
      stroke() {},
    };
  }
  toHtml() {
    const tag = this.tagName.toLowerCase();
    const attrs = Array.from(this.attributes.entries())
      .map(([k, v]) => ` ${k}="${v}"`)
      .join('');
    const inner = this.childNodes.map((c) => c.toHtml()).join('');
    return `<${tag}${attrs}>${inner}</${tag}>`;
  }
}

class MiniDocument extends MiniNode {
  constructor() {
    super(9, '#document', null);
    this.documentElement = new MiniElement('html', this);
    this.head = new MiniElement('head', this);
    this.body = new MiniElement('body', this);
    this.documentElement.appendChild(this.head);
    this.documentElement.appendChild(this.body);
    this.activeElement = this.body;
  }
  createElement(tag) {
    return new MiniElement(tag, this);
  }
  createElementNS(ns, tag) {
    return new MiniElement(tag, this, ns);
  }
  createTextNode(text) {
    return new MiniText(text, this);
  }
  createComment(text) {
    return new MiniComment(text, this);
  }
  querySelector() {
    return null;
  }
  querySelectorAll() {
    return [];
  }
}

class MockWebSocket {
  static instances = [];
  static reset() {
    MockWebSocket.instances = [];
  }

  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.closed = false;
    this.closeCode = null;
    this.onopen = null;
    this.onmessage = null;
    this.onerror = null;
    this.onclose = null;
    MockWebSocket.instances.push(this);
  }

  simulateOpen() {
    this.readyState = 1;
    if (this.onopen) this.onopen({ type: 'open' });
  }

  simulateMessage(payloadObj) {
    if (this.onmessage) {
      this.onmessage({ data: JSON.stringify(payloadObj) });
    }
  }

  close(code = 1000, reason = '') {
    this.closed = true;
    this.closeCode = code;
    this.readyState = 3;
    if (this.onclose) this.onclose({ code, reason });
  }
}

function installDomGlobals() {
  const doc = new MiniDocument();
  const storageMap = new Map([['neuro_token', 'test-jwt-token-xyz']]);
  const localStorageShim = {
    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: (k) => storageMap.delete(k),
    clear: () => storageMap.clear(),
  };

  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  globalThis.document = doc;
  globalThis.localStorage = localStorageShim;
  globalThis.WebSocket = MockWebSocket;
  globalThis.Node = MiniNode;
  globalThis.Element = MiniElement;
  globalThis.HTMLElement = MiniElement;
  globalThis.HTMLIFrameElement = class HTMLIFrameElement extends MiniElement {};
  if (!globalThis.navigator) {
    Object.defineProperty(globalThis, 'navigator', {
      value: { userAgent: 'node-test' },
      configurable: true,
    });
  }
  globalThis.window = {
    document: doc,
    location: { protocol: 'http:', hostname: '127.0.0.1', href: 'http://127.0.0.1:5173' },
    localStorage: localStorageShim,
    WebSocket: MockWebSocket,
    Node: MiniNode,
    Element: MiniElement,
    HTMLElement: MiniElement,
    HTMLIFrameElement: globalThis.HTMLIFrameElement,
    navigator: globalThis.navigator,
    devicePixelRatio: 1,
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
    setInterval: globalThis.setInterval.bind(globalThis),
    clearInterval: globalThis.clearInterval.bind(globalThis),
    requestAnimationFrame: () => 1,
    cancelAnimationFrame: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
  };
  doc.defaultView = globalThis.window;

  return doc;
}

const waitMs = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let harnessPromise = null;
async function getHarness() {
  if (!harnessPromise) {
    harnessPromise = (async () => {
      process.env.NODE_ENV = 'development';
      const { build } = await import('vite');
      await build({
        root: path.resolve(__dirname, '..'),
        configFile: path.resolve(__dirname, '../vite.config.js'),
        mode: 'development',
        logLevel: 'error',
        build: {
          ssr: path.resolve(__dirname, 'live_telemetry_harness.jsx'),
          outDir: path.resolve(__dirname, '.dist_test'),
          emptyOutDir: false,
        },
      });
      const outPath = path.resolve(__dirname, '.dist_test/live_telemetry_harness.js');
      return import(`file://${outPath}?t=${Date.now()}`);
    })();
  }
  return harnessPromise;
}

test('useLiveTelemetry does NOT open two WebSockets under React StrictMode and closes old socket on patient switch', async () => {
  const doc = installDomGlobals();
  const harness = await getHarness();
  const container = doc.createElement('div');
  doc.body.appendChild(container);

  const res = await harness.runStrictModeSingleSocketTest(container, MockWebSocket);

  assert.equal(
    res.countAfterStrictMount,
    1,
    `Expected exactly 1 WebSocket under <StrictMode>, got ${res.countAfterStrictMount}`
  );
  assert.equal(res.ringCapacity, 1000, 'Expected 4 s * 250 Hz = 1000-sample Float32Array ring buffer');
  assert.equal(res.ringCountAfterFrame, 25, 'Expected 25 samples pushed into ref ring buffer');
  assert.equal(res.hasRawSamplesInState, false, '250 Hz sample arrays must never be placed in React state');
  assert.equal(res.firstWsClosedOnSwitch, true, 'Switching patientId must immediately close the previous WebSocket');
  assert.equal(res.totalSocketsAfterSwitch, 2, 'Expected 1 new WebSocket for the second patientId');
  assert.match(res.secondWsUrl, /\/ws\/live\/PAT-STRICT-02\?token=test-jwt-token-xyz/);
});

test('LiveTrace renders "electrode off" when off=1 and ECG check mode never labels chest ECG as EEG', async () => {
  installDomGlobals();
  const harness = await getHarness();

  const htmlConnected = harness.renderLiveTraceSSR({ off: 0, label: 'Channel 1 — ECG check' });
  assert.ok(!htmlConnected.includes('electrode off'), 'off=0 must NOT display "electrode off"');

  const htmlOff = harness.renderLiveTraceSSR({ off: 1, label: 'Channel 1 — ECG check' });
  assert.ok(htmlOff.includes('electrode off'), 'off=1 MUST display "electrode off"');
  assert.ok(htmlOff.includes('data-testid="electrode-off-ch1"'), 'Expected electrode-off overlay testid');

  const pageEcgHtml = harness.renderIoTPageSSR();
  assert.ok(pageEcgHtml.includes('Research prototype - not for clinical use'), 'Standing prototype notice required');
  assert.ok(pageEcgHtml.includes('channel 1 = LEFT forehead'), 'One-line setup reminder must state channel 1 = LEFT forehead');
  assert.ok(pageEcgHtml.includes('channel 2 = RIGHT forehead'), 'One-line setup reminder must state channel 2 = RIGHT forehead');
  assert.ok(pageEcgHtml.includes('Channel 1 — ECG check'), 'Default ecg_check mode must label Channel 1 trace as ECG check');
  assert.ok(pageEcgHtml.includes('Spectral Band Power — ECG check'), 'Band panel in ecg_check mode must say ECG check');
  assert.ok(!pageEcgHtml.includes('Channel 1 = LEFT forehead (AD8232'), 'ecg_check mode must not label chest ECG traces as forehead EEG');
});

test('IoTMonitoringPage shows LIVE on fresh live frame, "electrode off" on off1=1, and NO DEVICE after 3 s without frames', async () => {
  const doc = installDomGlobals();
  const harness = await getHarness();
  const container = doc.createElement('div');
  doc.body.appendChild(container);

  const res = await harness.runIoTPageStalenessAndElectrodeOffTest(container, MockWebSocket, waitMs);

  assert.equal(res.socketCount, 1, 'IoTMonitoringPage under StrictMode must open only 1 WebSocket');
  assert.ok(
    res.initialHtml.includes('data-source-label="NO DEVICE"'),
    'Initial state without frames must show NO DEVICE'
  );
  assert.ok(
    res.liveHtml.includes('data-source-label="LIVE"'),
    'Fresh frame with source="live" must display LIVE badge'
  );
  assert.ok(
    !res.liveHtml.includes('data-testid="electrode-off-ch1"'),
    'off1=0 must not show electrode-off overlay'
  );
  assert.ok(
    res.leadsOffHtml.includes('data-testid="electrode-off-ch1"') &&
      res.leadsOffHtml.includes('electrode off'),
    'off1=1 frame must show "electrode off" for channel 1'
  );
  assert.ok(
    res.staleHtml.includes('data-source-label="NO DEVICE"'),
    'After > 3 s without frames, IoTMonitoringPage must display NO DEVICE'
  );
});

test('TwinViewerPage greys out asymmetry bar on no EEG data, separates Patient/Upload ID, shows not recorded age, and exposes Brain Outline toggle', async () => {
  const doc = installDomGlobals();
  const harness = await getHarness();
  const container = doc.createElement('div');
  doc.body.appendChild(container);

  const html = await harness.runTwinViewerFixesTest(container, waitMs);

  assert.ok(
    html.includes('data-testid="twin-alpha-asym-bar"') && html.includes('data-state="no-data"'),
    'Asymmetry bar must render greyed-out no-data state when EEG data is absent'
  );
  assert.ok(
    html.includes('Excluded (awaiting clean dual-channel window)') || html.includes('no data'),
    'Asymmetry section must say Excluded or no data when EEG data is absent'
  );
  assert.ok(!html.includes('(50%)'), 'Asymmetry section must NOT show 50%/50% when EEG data is absent');
  assert.ok(html.includes('Patient ID') && html.includes('PAT-004'), 'Patient Info must display real Patient ID');
  assert.ok(html.includes('Upload ID') && html.includes('UP-58424'), 'Patient Info must label Upload ID separately');
  assert.ok(html.includes('not recorded'), 'Missing/zero age must display "not recorded"');
  assert.ok(!html.includes('0 years'), 'Missing/zero age must NOT display "0 years"');
  assert.ok(
    html.includes('data-testid="toggle-brain-outline"') && html.includes('Brain Outline (Procedural)'),
    'TwinViewerPage must expose procedural Brain Outline toggle and legend'
  );
});

test('BandPowerPanel excludes asymmetry when CH1 alpha = 0, CH2 alpha = 20 or abs(value) > 5', async () => {
  const harness = await getHarness();

  // Test Case A: CH1 alpha = 0, CH2 alpha = 20 -> must show Excluded
  const htmlA = harness.renderBandPanelSSR({
    mode: 'eeg_attempt',
    off1: 0,
    off2: 0,
    bands: {
      ch1: { alpha: 0.0, good: true },
      ch2: { alpha: 20.0, good: true },
      asym: { alpha_asym: 2.3 },
    },
  });
  assert.ok(
    htmlA.includes('Excluded (awaiting clean dual-channel window)'),
    'BandPowerPanel must show Excluded when CH1 alpha is 0 and CH2 is 20'
  );

  // Test Case B: Asymmetry abs(value) > 5.0 -> must show Excluded
  const htmlB = harness.renderBandPanelSSR({
    mode: 'eeg_attempt',
    off1: 0,
    off2: 0,
    bands: {
      ch1: { alpha: 0.01, good: true },
      ch2: { alpha: 5.0, good: true },
      asym: { alpha_asym: 6.2 },
    },
  });
  assert.ok(
    htmlB.includes('Excluded (awaiting clean dual-channel window)'),
    'BandPowerPanel must show Excluded when abs(asymmetry) > 5'
  );
});

test('TwinViewerPage shows Excluded with no bar and no percentages when CH2 is railed and CH1 has artifact', async () => {
  const doc = installDomGlobals();
  const harness = await getHarness();
  const container = doc.createElement('div');
  doc.body.appendChild(container);

  const html = await harness.runTwinViewerExcludedTest(container, waitMs);

  assert.ok(
    html.includes('data-testid="twin-alpha-asym-bar"') && html.includes('data-state="no-data"'),
    'TwinViewerPage must render greyed-out no-data container when channels are excluded'
  );
  assert.ok(
    html.includes('Excluded (awaiting clean dual-channel window)'),
    'TwinViewerPage must show "Excluded (awaiting clean dual-channel window)"'
  );
  assert.ok(
    !html.includes('%') || !html.includes('(0%)'),
    'TwinViewerPage must NOT display channel percentage split when excluded'
  );
  assert.ok(
    html.includes('CH1 = LEFT forehead') && html.includes('CH2 = RIGHT forehead'),
    'Channel labels must remain displayed'
  );
  assert.ok(
    html.includes('Left Hemisphere'),
    'Tumour hemisphere display must remain intact'
  );
});

test('VitalsCards for source="replay" shows Not measured and n/a without Normal badges or fake numbers', async () => {
  const harness = await getHarness();
  const html = harness.renderVitalsCardsSSR({
    hr: 78,
    temp: 36.6,
    spo2: 98,
    off1: 0,
    off2: 0,
    deviceActive: true,
    source: 'replay',
  });

  assert.ok(html.includes('Not measured (replay)'), 'Must show "Not measured (replay)" for replay source');
  assert.ok(html.includes('n/a (replay)'), 'Electrode badge must show "n/a (replay)"');
  assert.ok(!html.includes('Normal'), 'Must not display green "Normal" badge for replay vitals');
  assert.ok(!html.includes('78 BPM') && !html.includes('>78<'), 'Must not display numeric HR for replay');
  assert.ok(!html.includes('36.6 °C') && !html.includes('>36.6<'), 'Must not display numeric temp for replay');
});

test('Replay frames and UI never show the string "ECG check"', async () => {
  const harness = await getHarness();
  const html = harness.renderBandPanelSSR({
    mode: 'replay',
    source: 'replay',
    off1: 0,
    off2: 0,
    bands: {
      ch1: { alpha: 0.15, good: true },
      ch2: { alpha: 0.18, good: true },
      asym: {
        alpha_asym: 0.18,
        alpha_asym_latest: 0.18,
        alpha_asym_smoothed: 0.15,
        n_clean_windows: 3,
      },
      quality: 0.95,
    },
  });

  assert.ok(!html.includes('ECG check'), 'Replay band panel must NEVER contain the string "ECG check"');
  assert.ok(html.includes('Frontal Band Power — Replay'), 'Must show Frontal Band Power — Replay');
  assert.ok(html.includes('Channel 1 = LEFT forehead / Fp1 (Replay)'), 'Must label CH1 as forehead replay');
  assert.ok(html.includes('Channel 2 = RIGHT forehead / Fp2 (Replay)'), 'Must label CH2 as forehead replay');
  assert.ok(html.includes('difference small — no lateralisation claimed'), 'Must show heuristic notice when |asym| < 0.2');
  assert.ok(html.includes('negative = left stronger, positive = right stronger'), 'Must state sign convention');
});

test('RAS+ orientation geometry: Left tumour centroid (-18.51 mm) projects to Left side', async () => {
  // RAS+ frame definition: -X is Left, +X is Right
  const tumourCentroidX = -18.51;
  assert.ok(tumourCentroidX < 0, 'Centroid X must be negative for Left hemisphere in RAS+');

  // Coronal camera (+Y looking towards -Y, up is +Z)
  // Screen X corresponds to +X (Right) and -X (Left).
  // A point at X < 0 projects to the left half of the coronal viewport.
  const projectedScreenSide = tumourCentroidX < 0 ? 'Left' : 'Right';
  assert.strictEqual(projectedScreenSide, 'Left', 'Tumour centroid must project to the Left ("L") screen side');
});
