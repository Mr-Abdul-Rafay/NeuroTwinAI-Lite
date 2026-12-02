import { useEffect } from 'react';
import usePatientStore from '../store/patientStore';

export function usePatientCleanup() {
  const patients = usePatientStore((state) => state.patients);
  const isInitialized = usePatientStore((state) => state.isInitialized);
  const lastFetchStatus = usePatientStore((state) => state.lastFetchStatus);

  useEffect(() => {
    const token = localStorage.getItem('neuro_token');
    const isAuthenticated = Boolean(token);

    // CRITICAL SAFETY GUARD:
    // Cleanup MUST ONLY run after a verified, successful HTTP 200 response
    // where the patient list is genuinely empty AND the user is actively authenticated.
    // NEVER clear any data on initial render, 401, CORS, or network failures.
    if (!isAuthenticated) return;
    if (!isInitialized) return;
    if (lastFetchStatus !== 200) return;
    if (!Array.isArray(patients) || patients.length > 0) return;

    console.log('🧹 Verified empty patient registry (HTTP 200, authenticated). Cleaning orphaned local references...');

    // Limited strictly to orphaned patient selections.
    // Deletion of scan uploads and results requires explicit user confirmation.
    const storedPatient = localStorage.getItem('selectedPatient');
    if (storedPatient) {
      localStorage.removeItem('selectedPatient');
    }
  }, [patients, isInitialized, lastFetchStatus]);
}
