import test from 'node:test';
import assert from 'node:assert/strict';
import axios from 'axios';

// Configure Axios instance mirroring client.js logic
function createTestClient(isDev = true, isTest = true) {
  const instance = axios.create({
    baseURL: 'http://127.0.0.1:8000/api',
  });

  // Guard interceptor from client.js
  instance.interceptors.request.use((config) => {
    const baseURL = config.baseURL || '';
    if (baseURL.endsWith('/api') && config.url && (config.url.startsWith('/api/') || config.url === '/api')) {
      const errorMsg = `[API Configuration Error] Request path '${config.url}' starts with '/api/' while baseURL ('${baseURL}') already ends in '/api'. Remove the leading '/api'.`;
      if (isTest || isDev) {
        return Promise.reject(new Error(errorMsg));
      }
      config.url = config.url.replace(/^\/api(?=\/|$)/, '');
    }
    return config;
  });

  return instance;
}

test('Fails in dev/test if request path begins with /api/ when baseURL ends in /api', async () => {
  const client = createTestClient(true, true);
  
  await assert.rejects(
    async () => {
      await client.get('/api/xai/gradcam/UP-12345?target=et');
    },
    {
      name: 'Error',
      message: /Request path '\/api\/xai\/gradcam\/UP-12345\?target=et' starts with '\/api\/' while baseURL \('http:\/\/127\.0\.0\.1:8000\/api'\) already ends in '\/api'/
    }
  );
});

test('Fails in dev/test if request path begins with /api/slice/...', async () => {
  const client = createTestClient(true, true);

  await assert.rejects(
    async () => {
      await client.get('/api/xai/slice/UP-12345?plane=axial&slice_idx=64');
    },
    {
      name: 'Error',
      message: /Request path '\/api\/xai\/slice\/UP-12345\?plane=axial&slice_idx=64' starts with '\/api\/'/
    }
  );
});

test('Auto-strips /api in production fallback to prevent 404', async () => {
  const client = createTestClient(false, false);
  const config = { url: '/api/xai/gradcam/UP-999', baseURL: 'http://127.0.0.1:8000/api' };
  
  // Directly invoke the interceptor handler
  const handler = client.interceptors.request.handlers[0].fulfilled;
  const transformed = handler(config);

  assert.equal(transformed.url, '/xai/gradcam/UP-999');
});

test('Passes valid request paths through untouched without /api prefix', async () => {
  const client = createTestClient(true, true);
  const validPaths = [
    '/xai/gradcam/UP-593?target=et',
    '/xai/slice/UP-593',
    '/patients',
    '/upload/mri',
    '/health'
  ];

  const handler = client.interceptors.request.handlers[0].fulfilled;
  for (const path of validPaths) {
    const config = { url: path, baseURL: 'http://127.0.0.1:8000/api' };
    const result = handler(config);
    assert.equal(result.url, path);
  }
});
