import React, { useEffect, useRef, useState } from 'react';
import { Heart, Thermometer, Brain, Waves } from 'lucide-react';

const HISTORY_LEN = 60;

/** Rolling history of a numeric live value (appended at most once per second). */
function useHistory(value, active) {
  const [hist, setHist] = useState([]);
  const lastPushRef = useRef(0);
  useEffect(() => {
    if (!active || typeof value !== 'number' || !(value > 0)) return;
    const now = Date.now();
    if (now - lastPushRef.current < 1000) return;
    lastPushRef.current = now;
    setHist((h) => [...h.slice(-(HISTORY_LEN - 1)), value]);
  }, [value, active]);
  useEffect(() => {
    if (!active) setHist([]);
  }, [active]);
  return hist;
}

function Sparkline({ data, color = '#46f1c5' }) {
  if (data.length < 2) {
    return (
      <div style={{ height: '45px', display: 'flex', alignItems: 'center', color: 'rgba(255,255,255,0.25)', fontSize: '11px', fontFamily: 'Roboto Mono' }}>
        waiting for live samples…
      </div>
    );
  }
  const min = Math.min(...data);
  const max = Math.max(...data);
  const span = Math.max(max - min, 1e-6);
  const pts = data
    .map((v, i) => `${(i / (HISTORY_LEN - 1)) * 300},${44 - ((v - min) / span) * 38}`)
    .join(' ');
  return (
    <svg viewBox="0 0 300 50" preserveAspectRatio="none" style={{ width: '100%', height: '45px' }}>
      <polyline
        points={pts}
        fill="none"
        stroke={color}
        strokeWidth="2.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        style={{ filter: 'drop-shadow(0px 0px 4px rgba(70, 241, 197, 0.5))' }}
      />
    </svg>
  );
}

function badgeFor(kind) {
  const map = {
    ok: ['rgba(46, 204, 113, 0.1)', '#2ECC71'],
    warn: ['rgba(245, 158, 11, 0.12)', '#f59e0b'],
    off: ['rgba(148, 163, 184, 0.12)', '#94a3b8'],
  };
  const [bg, fg] = map[kind] || map.off;
  return { backgroundColor: bg, color: fg, padding: '2px 8px', borderRadius: '999px', fontSize: '10px', fontWeight: '700' };
}

function Card({ label, icon, iconColor, value, unit, sub, badge, badgeKind, stamp, children }) {
  return (
    <div className="glass-card glowing-card" style={{ display: 'flex', flexDirection: 'column', padding: '20px', position: 'relative', overflow: 'hidden' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', width: '100%' }}>
        <div>
          <span className="data-label" style={{ fontSize: '11px', color: 'rgba(255,255,255,0.4)', letterSpacing: '0.1em' }}>{label}</span>
          <div style={{ display: 'flex', alignItems: 'baseline', gap: '6px', marginTop: '8px' }}>
            <span style={{ fontSize: '38px', fontWeight: '800', color: value === '—' ? 'rgba(255,255,255,0.25)' : '#46f1c5', fontFamily: 'Roboto Mono' }}>{value}</span>
            <span style={{ fontSize: '14px', fontWeight: '700', color: 'rgba(255,255,255,0.4)', fontFamily: 'Roboto Mono' }}>{unit}</span>
          </div>
          {sub && <div style={{ fontSize: '11px', color: 'rgba(255,255,255,0.35)', marginTop: '2px' }}>{sub}</div>}
        </div>
        <div style={{ width: '40px', height: '40px', borderRadius: '50%', backgroundColor: `${iconColor}1a`, border: `1px solid ${iconColor}40`, display: 'flex', alignItems: 'center', justifyContent: 'center', color: iconColor }}>
          {icon}
        </div>
      </div>
      <div style={{ marginTop: '16px' }}>{children}</div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: '12px', fontSize: '11px', fontFamily: 'Roboto Mono', color: 'rgba(255,255,255,0.3)' }}>
        <span style={badgeFor(badgeKind)}>{badge}</span>
        <span>{stamp}</span>
      </div>
    </div>
  );
}

/**
 * Dashboard vitals row driven by the SAME live telemetry hub as the IoT page.
 * (MAX30105 red+IR). SpO2 is computed on the ESP32 with the Maxim algorithm and is
 * UNCALIBRATED / experimental (not a medical measurement).
 */
export default function DashboardVitals({ telemetry }) {
  const { deviceOnline, source, hr, temp, spo2, off1, off2, quality, bands, lastSeen } = telemetry;

  const hrValid = deviceOnline && typeof hr === 'number' && hr > 0;
  const tempValid = deviceOnline && typeof temp === 'number';
  const hrHist = useHistory(hr, hrValid);
  const tempHist = useHistory(temp, tempValid);
  const spo2Valid = deviceOnline && typeof spo2 === 'number' && spo2 > 0;
  const spo2Hist = useHistory(spo2, spo2Valid);
  const spo2Badge = !deviceOnline ? ['Offline', 'off']
    : !spo2Valid ? [hrValid ? 'Measuring…' : 'No finger', 'off']
    : spo2 < 92 ? ['Low', 'warn']
    : ['Normal', 'ok'];

  const stamp = deviceOnline && lastSeen
    ? `↓ ${new Date(lastSeen).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
    : '↓ no data';

  const hrBadge = !deviceOnline ? ['Offline', 'off']
    : !hrValid ? ['No finger', 'off']
    : hr < 60 ? ['Low', 'warn']
    : hr > 100 ? ['High', 'warn']
    : ['Normal', 'ok'];
  const tempBadge = !deviceOnline ? ['Offline', 'off']
    : !tempValid ? ['No probe', 'off']
    : temp < 35 ? ['Low', 'warn']
    : temp > 38 ? ['High', 'warn']
    : ['In range', 'ok'];

  const q = typeof quality === 'number' ? quality : (typeof bands?.quality === 'number' ? bands.quality : null);
  const contactOk = deviceOnline && Number(off1) === 0 && Number(off2) === 0;
  const sigBadge = !deviceOnline ? ['Offline', 'off']
    : !contactOk ? ['Electrode off', 'warn']
    : q == null ? ['Computing…', 'off']
    : q >= 0.8 ? ['Good', 'ok']
    : q >= 0.5 ? ['Fair', 'warn']
    : ['Poor', 'warn'];

  const sourceNote = source ? `source: ${source}` : null;

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '16px', marginBottom: '24px' }} data-testid="dashboard-vitals">
      <Card
        label="HEART RATE (MAX30105)"
        icon={<Heart size={18} fill="#FF6B6B" />}
        iconColor="#FF6B6B"
        value={hrValid ? Math.round(hr) : '—'}
        unit="BPM"
        sub={sourceNote}
        badge={hrBadge[0]}
        badgeKind={hrBadge[1]}
        stamp={stamp}
      >
        <Sparkline data={hrHist} />
      </Card>

      <Card
        label="SpO2 (MAX30105, experimental)"
        icon={<Waves size={18} />}
        iconColor="#46f1c5"
        value={spo2Valid ? Math.round(spo2) : '—'}
        unit="%"
        sub={sourceNote}
        badge={spo2Badge[0]}
        badgeKind={spo2Badge[1]}
        stamp={stamp}
      >
        <Sparkline data={spo2Hist} />
      </Card>

      <Card
        label="BRAIN SIGNAL QUALITY"
        icon={<Brain size={18} />}
        iconColor="#46f1c5"
        value={deviceOnline && q != null ? Math.round(q * 100) : '—'}
        unit="%"
        sub={deviceOnline ? `Contact — L: ${Number(off1) === 1 ? 'off' : 'ok'} · R: ${Number(off2) === 1 ? 'off' : 'ok'}` : 'AD8232 L/R forehead channels'}
        badge={sigBadge[0]}
        badgeKind={sigBadge[1]}
        stamp={stamp}
      >
        <div style={{ height: '45px', display: 'flex', alignItems: 'center' }}>
          <div style={{ width: '100%', height: '8px', borderRadius: '4px', background: 'rgba(255,255,255,0.06)', overflow: 'hidden' }}>
            <div style={{ width: `${deviceOnline && q != null ? Math.round(q * 100) : 0}%`, height: '100%', background: 'linear-gradient(90deg,#0063a9,#46f1c5)', transition: 'width 0.4s' }} />
          </div>
        </div>
      </Card>

      <Card
        label="TEMPERATURE (DS18B20)"
        icon={<Thermometer size={18} />}
        iconColor="#4A90D9"
        value={tempValid ? Number(temp).toFixed(1) : '—'}
        unit="°C"
        sub={sourceNote}
        badge={tempBadge[0]}
        badgeKind={tempBadge[1]}
        stamp={stamp}
      >
        <Sparkline data={tempHist} />
      </Card>
    </div>
  );
}
