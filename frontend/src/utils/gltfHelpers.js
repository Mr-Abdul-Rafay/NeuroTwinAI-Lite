import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

export function parseBase64GLB(base64) {
  return new Promise((resolve, reject) => {
    if (!base64) {
      return reject(new Error('Empty base64 payload'));
    }
    try {
      const binary = atob(base64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) {
        bytes[i] = binary.charCodeAt(i);
      }
      const loader = new GLTFLoader();
      loader.parse(
        bytes.buffer,
        '',
        (gltf) => resolve(gltf.scene),
        (err) => reject(err)
      );
    } catch (err) {
      reject(err);
    }
  });
}
