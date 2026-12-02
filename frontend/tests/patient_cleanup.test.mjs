import test from 'node:test';
import assert from 'node:assert/strict';

// Pure simulation of usePatientCleanup safety policy
function evaluateCleanupPolicy({
  isAuthenticated,
  isInitialized,
  lastFetchStatus,
  patients,
  localStorageState
}) {
  let cleared = false;
  let actions = [];

  // CRITICAL SAFETY POLICY:
  // Must be authenticated
  if (!isAuthenticated) {
    return { ran: false, reason: 'unauthenticated', actions };
  }
  // Store must be initialized by a completed fetch
  if (!isInitialized) {
    return { ran: false, reason: 'uninitialized', actions };
  }
  // Must be a successful 200 response
  if (lastFetchStatus !== 200) {
    return { ran: false, reason: `non_200_status_${lastFetchStatus}`, actions };
  }
  // Patients list must be verified empty
  if (!Array.isArray(patients) || patients.length > 0) {
    return { ran: false, reason: 'patients_not_empty', actions };
  }

  // Permitted cleanup: clean orphaned local selection
  if (localStorageState['selectedPatient']) {
    actions.push('delete_selectedPatient');
    delete localStorageState['selectedPatient'];
    cleared = true;
  }

  return { ran: true, cleared, actions };
}

test('DO NOT clean data on 401 Unauthorized', () => {
  const storage = { selectedPatient: 'PAT-001', currentResults: { tumor: true } };
  const res = evaluateCleanupPolicy({
    isAuthenticated: false, // 401 drops auth
    isInitialized: true,
    lastFetchStatus: 401,
    patients: [],
    localStorageState: storage
  });

  assert.equal(res.ran, false);
  assert.equal(storage.selectedPatient, 'PAT-001');
  assert.deepEqual(storage.currentResults, { tumor: true });
});

test('DO NOT clean data on Network or CORS failure (status: error)', () => {
  const storage = { selectedPatient: 'PAT-001', currentResults: { tumor: true } };
  const res = evaluateCleanupPolicy({
    isAuthenticated: true,
    isInitialized: true,
    lastFetchStatus: 'error', // Network or CORS error
    patients: [],
    localStorageState: storage
  });

  assert.equal(res.ran, false);
  assert.equal(res.reason, 'non_200_status_error');
  assert.equal(storage.selectedPatient, 'PAT-001');
});

test('DO NOT clean data on Server Error 500', () => {
  const storage = { selectedPatient: 'PAT-001', currentResults: { tumor: true } };
  const res = evaluateCleanupPolicy({
    isAuthenticated: true,
    isInitialized: true,
    lastFetchStatus: 500,
    patients: [],
    localStorageState: storage
  });

  assert.equal(res.ran, false);
  assert.equal(res.reason, 'non_200_status_500');
  assert.equal(storage.selectedPatient, 'PAT-001');
});

test('DO NOT clean data on initial mount before fetch completes (uninitialized)', () => {
  const storage = { selectedPatient: 'PAT-001' };
  const res = evaluateCleanupPolicy({
    isAuthenticated: true,
    isInitialized: false,
    lastFetchStatus: null,
    patients: [],
    localStorageState: storage
  });

  assert.equal(res.ran, false);
  assert.equal(res.reason, 'uninitialized');
  assert.equal(storage.selectedPatient, 'PAT-001');
});

test('DO NOT clean data when patients array has records', () => {
  const storage = { selectedPatient: 'PAT-001' };
  const res = evaluateCleanupPolicy({
    isAuthenticated: true,
    isInitialized: true,
    lastFetchStatus: 200,
    patients: [{ id: 'PAT-001', name: 'John Doe' }],
    localStorageState: storage
  });

  assert.equal(res.ran, false);
  assert.equal(res.reason, 'patients_not_empty');
  assert.equal(storage.selectedPatient, 'PAT-001');
});

test('CLEANS orphaned patient selection ONLY on verified 200 response with empty array and auth', () => {
  const storage = { selectedPatient: 'PAT-001', activeScanFile: 'BraTS2021_00593.nii.gz' };
  const res = evaluateCleanupPolicy({
    isAuthenticated: true,
    isInitialized: true,
    lastFetchStatus: 200,
    patients: [],
    localStorageState: storage
  });

  assert.equal(res.ran, true);
  assert.equal(res.cleared, true);
  // selectedPatient was removed
  assert.equal(storage.selectedPatient, undefined);
  // Scan files and active work were NOT wiped
  assert.equal(storage.activeScanFile, 'BraTS2021_00593.nii.gz');
});
