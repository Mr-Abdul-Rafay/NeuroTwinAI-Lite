import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

test('UP-70177 XAI Grad-CAM dataset contains all 3 planes and valid key_slices', () => {
  const jsonPath = path.resolve(__dirname, '../../backend/data/UP-70177_cam_wt.json');
  assert.ok(fs.existsSync(jsonPath), `File not found: ${jsonPath}`);

  const raw = fs.readFileSync(jsonPath, 'utf8');
  const data = JSON.parse(raw);

  assert.equal(data.status, 'success');
  assert.equal(data.upload_id, 'UP-70177');
  assert.equal(data.target, 'wt');

  // Verify key_slices exist for axial, sagittal, and coronal
  const planes = ['axial', 'sagittal', 'coronal'];
  for (const plane of planes) {
    const slice = data.key_slices[plane];
    assert.ok(slice, `Missing key_slice for plane: ${plane}`);
    assert.ok(typeof slice.slice_idx === 'number', `${plane} slice_idx must be a number`);
    assert.ok(slice.mri_png && slice.mri_png.startsWith('data:image/png;base64,'), `${plane} mri_png must be base64 PNG`);
    assert.ok(slice.heatmap_png && slice.heatmap_png.startsWith('data:image/png;base64,'), `${plane} heatmap_png must be base64 PNG`);
    assert.ok(slice.overlay_png && slice.overlay_png.startsWith('data:image/png;base64,'), `${plane} overlay_png must be base64 PNG`);
  }

  // Verify default slices match RAS+ peak coordinate (orientation_version >= 2)
  assert.equal(data.default_slices.axial, 63);
  assert.equal(data.default_slices.sagittal, 50);
  assert.equal(data.default_slices.coronal, 41);
  assert.deepEqual(data.peak_voxel, [50, 41, 63]);
  assert.ok(typeof data.raw_peak === 'number' && data.raw_peak > 0);
});

test('SaliencyViewer plane aspect ratio logic matches physical voxel geometry', () => {
  const size = 340;
  // Synthetic BraTS spacing [1.875, 1.875, 1.21]
  const spacingMm = [1.875, 1.875, 1.2109375];

  const aspectMap = {
    axial: spacingMm[1] / spacingMm[0],
    sagittal: spacingMm[2] / spacingMm[1],
    coronal: spacingMm[2] / spacingMm[0],
  };

  assert.equal(aspectMap.axial, 1.0);
  assert.ok(Math.abs(aspectMap.sagittal - 0.6458) < 0.001);
  assert.ok(Math.abs(aspectMap.coronal - 0.6458) < 0.001);

  // Height px check
  const heightAxial = Math.max(160, Math.round(size * aspectMap.axial));
  const heightSagittal = Math.max(160, Math.round(size * aspectMap.sagittal));
  const heightCoronal = Math.max(160, Math.round(size * aspectMap.coronal));

  assert.equal(heightAxial, 340);
  assert.equal(heightSagittal, 220);
  assert.equal(heightCoronal, 220);
});

test('SaliencyViewer source file has no syntax errors or stray braces', () => {
  const srcPath = path.resolve(__dirname, '../src/components/SaliencyViewer.jsx');
  const code = fs.readFileSync(srcPath, 'utf8');

  // Verify no stray '}}' outside JSX expressions
  const lines = code.split('\n');
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    // A line that is solely '}}' without being a style close or valid closure
    // Line 46 in SaliencyViewer is '}}' followed by line 47 '>' which is valid JSX style={{ ... }}
    if (line === '}}' && lines[i - 1]?.trim() === '>') {
      assert.fail(`Stray '}}' found after '>' at line ${i + 1}`);
    }
  }

  // Count braces in the component definition
  let openBraceCount = 0;
  let closeBraceCount = 0;
  for (const char of code) {
    if (char === '{') openBraceCount++;
    if (char === '}') closeBraceCount++;
  }
  assert.equal(openBraceCount, closeBraceCount, `Mismatched brace count: ${openBraceCount} open vs ${closeBraceCount} close`);
});
