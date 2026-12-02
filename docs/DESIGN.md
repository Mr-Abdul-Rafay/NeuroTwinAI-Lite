# NeuroTwinAI-Lite — Digital Twin Design System (`docs/DESIGN.md`)

Pure-presentation design system for the **Digital Twin** screen (`frontend/src/pages/TwinViewerPage.jsx` and its presentational components). Designed as a dark clinical-research workstation interface optimized for high legibility on thesis-defense projectors (`1920×1080` and `1366×768`) with offline system typography and verified WCAG 2.1 AA contrast (`≥ 4.5:1`).

---

## 1. Design Tokens

All design tokens live in a single stylesheet: [`frontend/src/styles/digitalTwin.css`](../frontend/src/styles/digitalTwin.css) under `:root`.

### Surfaces & Borders
| Token | Value | Role |
|---|---|---|
| `--dt-bg-canvas` | `#07090E` | Deep near-black navy page backdrop |
| `--dt-bg-surface` | `#0B0E17` | 3D stage container & segmented controls |
| `--dt-bg-card` | `#0E1320` | Primary glass card base |
| `--dt-bg-card-elevated` | `#131A2B` | Upper gradient stop for cards |
| `--dt-bg-tile` | `rgba(255, 255, 255, 0.032)` | Key metric tiles and channel rows |
| `--dt-bg-overlay` | `rgba(10, 14, 24, 0.90)` | Stage toolbar, legend, and gizmo overlays (opaque/translucent; **no** `backdrop-filter: blur` over WebGL canvas) |
| `--dt-border` | `rgba(255, 255, 255, 0.08)` | Standard 1px card/control border |
| `--dt-border-strong` | `rgba(255, 255, 255, 0.14)` | Hover / active border |
| `--dt-inner-highlight` | `inset 0 1px 0 rgba(255, 255, 255, 0.07)` | Subtle glass top rim highlight |

### Accents & Semantics
| Token | Value | Usage |
|---|---|---|
| `--dt-accent-cyan` / `--dt-accent-cyan-text` | `#06B6D4` / `#22D3EE` | Primary workstation accent, active camera preset, left-stronger asymmetry fill |
| `--dt-accent-teal` / `--dt-accent-teal-text` | `#0D9488` / `#2DD4BF` | Secondary teal accent, RAS+ orientation chips, hemisphere pill |
| `--dt-accent-violet` / `--dt-accent-violet-text` | `#8B5CF6` / `#C4B5FD` | Secondary accent, EEG header icon, right-stronger asymmetry fill |
| `--dt-accent-amber` / `--dt-accent-amber-text` | `#F59E0B` / `#FCD34D` | Notices & warning alerts only (Demo composite strip, warning left-bar) |
| `--dt-accent-emerald` / `--dt-accent-emerald-text` | `#10B981` / `#4ADE80` | Valid channel status & healthy empty alerts state |
| `--dt-accent-red` / `--dt-accent-red-text` | `#EF4444` / `#FCA5A5` | Critical alerts & outdated orientation (`re-upload required`) |

### Anatomy Colours (Invariant 3D + Legend Mapping)
These four colours are coupled directly between Three.js materials (`TumorMeshViewer.jsx`) and the stage legend / layer toggle pills (`TwinViewerPage.jsx`):
| Token | Hex | Structure |
|---|---|---|
| `--dt-anat-brain` | `#2DD4BF` | Brain Outline (Fresnel rim shell, `renderOrder: 0`, `depthWrite: false`) |
| `--dt-anat-ncr` | `#A855F7` | Necrotic Core — NCR (`renderOrder: 2`, `depthWrite: true`) |
| `--dt-anat-ed` | `#EF4444` | Peritumoral Edema — ED (`renderOrder: 1`, `depthWrite: false`) |
| `--dt-anat-et` | `#FACC15` | Enhancing Tumor — ET (`renderOrder: 3`, `depthWrite: true`) |

### Typography, Spacing, Radii, Shadows & Motion
- **Font stacks (100% offline)**:
  - `--dt-font-sans`: `-apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, Roboto, 'Helvetica Neue', Arial, sans-serif`
  - `--dt-font-mono`: `ui-monospace, 'Cascadia Code', 'SFMono-Regular', Menlo, Consolas, 'Liberation Mono', monospace`
  - All numeric readouts use `font-variant-numeric: tabular-nums` with units rendered in smaller, dimmer `--dt-text-muted`.
- **Spacing scale (8px grid)**: `--dt-space-1` (`4px`), `--dt-space-2` (`8px`), `--dt-space-3` (`12px`), `--dt-space-4` (`16px`), `--dt-space-5` (`20px`), `--dt-space-6` (`24px`), `--dt-space-8` (`32px`).
- **Radii**: `--dt-radius-xs` (`6px`), `--dt-radius-sm` (`8px`), `--dt-radius-md` (`12px`), `--dt-radius-card` (`15px`), `--dt-radius-pill` (`9999px`).
- **Z-index scale**: `--dt-z-base` (`1`), `--dt-z-canvas-ui` (`10`), `--dt-z-toolbar` (`20`), `--dt-z-tooltip` (`40`).
- **Transitions**: `160ms` (`--dt-dur-fast`) and `220ms` (`--dt-dur-base`) with `cubic-bezier(0.22, 1, 0.36, 1)`. All pulses, skeleton shimmers, and motion transforms are disabled automatically under `@media (prefers-reduced-motion: reduce)`.

---

## 2. Component Inventory

| Component | File | Purpose |
|---|---|---|
| `TwinViewerPage` | `frontend/src/pages/TwinViewerPage.jsx` | Top-level 2-column workstation layout (~64% 3D stage, ~36% scrollable inspector rail), header bar, banners, and standing footer strip. |
| `TumorMeshViewer` | `frontend/src/components/TumorMeshViewer.jsx` | `React.memo`-wrapped Three.js scene (`frameloop="demand"`, ACES filmic tone mapping, `dpr={[1, 2]}`, Fresnel translucent brain shell, glossy emissive tumour meshes, softly feathered mid-sagittal plane at `X = 0` with `"Midline"` sprite label, skeleton loading & error states). |
| `TwinCard` | `frontend/src/components/twin/TwinCard.jsx` | Reusable glass inspector card with uniform icon pill, small-caps heading, optional header chip, and optional `muted` stale state. |
| `AsymmetryBar` | `frontend/src/components/twin/AsymmetryBar.jsx` | Accessible diverging meter (`role="meter"`, `-1.0 Left` to `+1.0 Right`) with zero tick, end ticks, glowing position marker, Latest/Smoothed values, calm neutral chip for `\|asym\| < 0.2`, and excluded/stale fallback. |
| `OrientationGizmo` | `frontend/src/components/twin/OrientationGizmo.jsx` | Corner RAS+ reference gizmo displaying an inline 3D axis SVG triad and tabular `L/R`, `A/P`, `S/I` axis legend without backdrop blur. |
| `SourceBadge` | `frontend/src/components/SourceBadge.jsx` | Streaming source chip (`LIVE`, `REPLAY`, `SYNTHETIC`, `SIMULATED`, `NO DEVICE`) with a softly pulsing dot active **only** while streaming. |

---

## 3. Stale / Offline EEG Presentation Rule

Derived purely from existing props (`wsSource`, `twinState?.vitals?.source`, `lastSeen`, `deviceOnline`) via `resolveSourceLabel(...)`, using the unchanged 3-second staleness threshold (`STALE_MS = 3000`):

1. When `resolveSourceLabel(...) === 'NO DEVICE'`, `isStreamStale` is `true`.
2. The **Frontal EEG** card applies `.dt-card--stale` (muted, desaturated surface `filter: saturate(0.28)`).
3. A calm status strip displays `"No stream — last update Xs ago"` (computed from `lastSeen`) or `"No stream — no EEG data"` if no frame was ever received.
4. Per-channel validity badges (`Signal: VALID` / `Signal: INVALID`), 30s Quality percentage, and clean-window counts are replaced with `—`, and the quality bar width drops to `0%`.
5. `AsymmetryBar` renders its muted `data-state="no-data"` state (`"Excluded (awaiting clean dual-channel window)"`) while preserving the `CH1 = LEFT forehead`, `CH2 = RIGHT forehead`, and sign-convention text.
6. **Invariant**: `VALID` and `100%` are never rendered next to `NO DEVICE`.

---

## 4. How to Adjust Colours Safely

1. **UI Surfaces, Accents, and Text**: Edit the CSS custom properties in `:root` at the top of `frontend/src/styles/digitalTwin.css`. Keep every foreground text token at or above `#8596AB` on `#0E1320` card backgrounds to preserve WCAG 2.1 AA (`≥ 4.5:1`) legibility on projectors.
2. **3D Anatomy Colours**: If adjusting tumour or brain-shell shades, update **both**:
   - CSS variables `--dt-anat-*` in `frontend/src/styles/digitalTwin.css` (plus matching hex values in `LAYER_TOGGLES` and the bottom legend swatches in `TwinViewerPage.jsx`).
   - `CLASS_CONFIGS` and `createFresnelBrainMaterial` in `frontend/src/components/TumorMeshViewer.jsx`.
   - Preserve semantic colour mapping: **NCR = purple**, **ED = red/coral**, **ET = yellow/amber**, **Brain Outline = teal**.
3. **Performance Rule**: Never apply `backdrop-filter: blur(...)` to `.dt-stage-toolbar`, `.dt-layer-bar`, `.dt-stage-legend`, `.dt-gizmo`, or `.dt-frame-pill` (elements overlapping the WebGL canvas); use `--dt-bg-overlay` (`rgba(10, 14, 24, 0.90)`) instead.
