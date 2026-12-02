import React from 'react';
import { renderToString } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { PatientProvider } from '../src/context/PatientContext';
import Brain3D from '../src/components/Brain3D';
import LoginPage from '../src/pages/LoginPage';
import XAIPage from '../src/pages/XAIPage';
import TwinViewerPage from '../src/pages/TwinViewerPage';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false } },
});

export function testRenderAll() {
  const results = {};

  // 1. Brain3D
  try {
    results.brain3d = renderToString(<Brain3D />);
  } catch (e) {
    throw new Error(`Brain3D render threw: ${e.message}`, { cause: e });
  }

  // 2. LoginPage
  try {
    results.loginPage = renderToString(
      <MemoryRouter>
        <LoginPage onNavigate={() => {}} onLoginSuccess={() => {}} apiBase="http://127.0.0.1:8000" />
      </MemoryRouter>
    );
  } catch (e) {
    throw new Error(`LoginPage render threw: ${e.message}`, { cause: e });
  }

  // 3. XAIPage
  try {
    results.xaiPage = renderToString(
      <QueryClientProvider client={queryClient}>
        <PatientProvider>
          <MemoryRouter>
            <XAIPage onNavigate={() => {}} />
          </MemoryRouter>
        </PatientProvider>
      </QueryClientProvider>
    );
  } catch (e) {
    throw new Error(`XAIPage render threw: ${e.message}`, { cause: e });
  }

  // 4. TwinViewerPage (3D Twin Viewer)
  try {
    results.twinViewer = renderToString(
      <QueryClientProvider client={queryClient}>
        <PatientProvider>
          <MemoryRouter>
            <TwinViewerPage />
          </MemoryRouter>
        </PatientProvider>
      </QueryClientProvider>
    );
  } catch (e) {
    throw new Error(`TwinViewerPage render threw: ${e.message}`, { cause: e });
  }

  return results;
}
