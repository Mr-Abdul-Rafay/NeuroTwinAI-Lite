import React, { useState, useEffect, useMemo, useRef, Suspense } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls, Bounds } from '@react-three/drei';
import * as THREE from 'three';
import { AlertTriangle } from 'lucide-react';
import { useMeshes } from '../hooks/useMeshes';
import { parseBase64GLB } from '../utils/gltfHelpers';
import OrientationGizmo from './twin/OrientationGizmo';

// ── Per-class anatomical color and glossy material configs ───────────────────
// Colors match the anatomical legend exactly: NCR purple, ED red/coral, ET yellow/amber.
const CLASS_CONFIGS = {
  1: {
    name: 'Necrotic Core (NCR/NET)',
    color: '#a855f7',
    opacity: 0.54,
    emissive: '#6b21a8',
    emissiveIntensity: 0.28,
    roughness: 0.28,
    metalness: 0.12,
    renderOrder: 2,
    depthWrite: true,
  },
  2: {
    name: 'Peritumoral Edema (ED)',
    color: '#ef4444',
    opacity: 0.30,
    emissive: '#991b1b',
    emissiveIntensity: 0.22,
    roughness: 0.32,
    metalness: 0.08,
    renderOrder: 1,
    depthWrite: false,
  },
  3: {
    name: 'Enhancing Tumor (ET)',
    color: '#facc15',
    opacity: 0.94,
    emissive: '#d97706',
    emissiveIntensity: 0.36,
    roughness: 0.22,
    metalness: 0.14,
    renderOrder: 3,
    depthWrite: true,
  },
};

// ── Lightweight Fresnel Rim-Glow Shader for Translucent Brain Shell ──────────
function createFresnelBrainMaterial({
  baseColor = '#0d9488',
  rimColor = '#2dd4bf',
  baseOpacity = 0.055,
  rimOpacity = 0.34,
  rimPower = 2.35,
} = {}) {
  return new THREE.ShaderMaterial({
    uniforms: {
      uBaseColor: { value: new THREE.Color(baseColor) },
      uRimColor: { value: new THREE.Color(rimColor) },
      uBaseOpacity: { value: baseOpacity },
      uRimOpacity: { value: rimOpacity },
      uRimPower: { value: rimPower },
    },
    vertexShader: `
      varying vec3 vNormalView;
      varying vec3 vViewPos;
      void main() {
        vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
        vNormalView = normalize(normalMatrix * normal);
        vViewPos = -mvPosition.xyz;
        gl_Position = projectionMatrix * mvPosition;
      }
    `,
    fragmentShader: `
      uniform vec3 uBaseColor;
      uniform vec3 uRimColor;
      uniform float uBaseOpacity;
      uniform float uRimOpacity;
      uniform float uRimPower;
      varying vec3 vNormalView;
      varying vec3 vViewPos;
      void main() {
        vec3 N = normalize(vNormalView);
        vec3 V = normalize(vViewPos);
        float ndotv = clamp(abs(dot(N, V)), 0.0, 1.0);
        float fresnel = pow(1.0 - ndotv, uRimPower);
        vec3 col = mix(uBaseColor, uRimColor, fresnel);
        float alpha = clamp(uBaseOpacity + fresnel * uRimOpacity, 0.0, 0.58);
        gl_FragColor = vec4(col, alpha);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }
    `,
    transparent: true,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
}

// ── Softly Feathered Mid-Sagittal Plane Shader & "Midline" Sprite Texture ────
function createFeatheredMidlineMaterial() {
  return new THREE.ShaderMaterial({
    uniforms: {
      uColor: { value: new THREE.Color('#2dd4bf') },
      uOpacity: { value: 0.065 },
    },
    vertexShader: `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform vec3 uColor;
      uniform float uOpacity;
      varying vec2 vUv;
      void main() {
        float edgeX = smoothstep(0.0, 0.20, vUv.x) * smoothstep(1.0, 0.80, vUv.x);
        float edgeY = smoothstep(0.0, 0.20, vUv.y) * smoothstep(1.0, 0.80, vUv.y);
        float radial = 1.0 - smoothstep(0.32, 0.52, length(vUv - vec2(0.5)));
        float mask = edgeX * edgeY * (0.45 + 0.55 * radial);
        float hairline = (1.0 - smoothstep(0.0, 0.005, abs(vUv.x - 0.5))) * 0.55;
        float alpha = mask * (uOpacity + hairline * uOpacity);
        gl_FragColor = vec4(uColor, alpha);
      }
    `,
    transparent: true,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
}

function createMidlineLabelTexture() {
  if (typeof document === 'undefined') return null;
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 64;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  // Subtle rounded pill backing
  const padX = 24;
  const padY = 12;
  const w = canvas.width - padX * 2;
  const h = canvas.height - padY * 2;
  const r = 14;
  ctx.beginPath();
  ctx.moveTo(padX + r, padY);
  ctx.lineTo(padX + w - r, padY);
  ctx.quadraticCurveTo(padX + w, padY, padX + w, padY + r);
  ctx.lineTo(padX + w, padY + h - r);
  ctx.quadraticCurveTo(padX + w, padY + h, padX + w - r, padY + h);
  ctx.lineTo(padX + r, padY + h);
  ctx.quadraticCurveTo(padX, padY + h, padX, padY + h - r);
  ctx.lineTo(padX, padY + r);
  ctx.quadraticCurveTo(padX, padY, padX + r, padY);
  ctx.closePath();

  ctx.fillStyle = 'rgba(7, 11, 20, 0.72)';
  ctx.fill();
  ctx.strokeStyle = 'rgba(45, 212, 191, 0.40)';
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.font = '600 24px ui-monospace, Consolas, monospace';
  ctx.fillStyle = '#99f6e4';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText('Midline', canvas.width / 2, canvas.height / 2 + 1);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

// ── Smooth Camera Axis Animation Helper (RAS+: +X Right, +Y Anterior, +Z Superior) ──
function CameraController({ viewPreset }) {
  const targetPosRef = useRef(null);
  const targetUpRef = useRef(null);

  useEffect(() => {
    if (!viewPreset) return;
    switch (viewPreset.toLowerCase()) {
      case 'axial':
        // Superior -> Inferior top-down view (+Y Anterior up on screen)
        targetPosRef.current = new THREE.Vector3(0, 0, 270);
        targetUpRef.current = new THREE.Vector3(0, 1, 0);
        break;
      case 'coronal':
        // Anterior -> Posterior front view (+Z Superior up on screen)
        targetPosRef.current = new THREE.Vector3(0, 270, 0);
        targetUpRef.current = new THREE.Vector3(0, 0, 1);
        break;
      case 'sagittal':
        // Left-lateral -> Right view (+Z Superior up on screen)
        targetPosRef.current = new THREE.Vector3(-270, 0, 0);
        targetUpRef.current = new THREE.Vector3(0, 0, 1);
        break;
      case 'reset':
      default:
        // Upright 3/4 antero-left-superior perspective
        targetPosRef.current = new THREE.Vector3(-175, 170, 125);
        targetUpRef.current = new THREE.Vector3(0, 0, 1);
        break;
    }
  }, [viewPreset]);

  // Kick the demand-driven render loop when a new preset is chosen
  const invalidate = useThree((s) => s.invalidate);
  useEffect(() => {
    invalidate();
  }, [viewPreset, invalidate]);

  useFrame((state) => {
    if (targetPosRef.current) {
      if (targetUpRef.current) {
        state.camera.up.copy(targetUpRef.current);
      }
      state.camera.position.lerp(targetPosRef.current, 0.12);
      state.camera.lookAt(0, -10, 0);
      if (state.camera.position.distanceTo(targetPosRef.current) < 0.8) {
        targetPosRef.current = null;
      } else {
        state.invalidate(); // keep animating under frameloop="demand"
      }
    }
  });

  return null;
}

// ── Procedural, Non-Photographic Brain Reference Outline (RAS+ centred mm) ───
// Geometry & transforms strictly preserved; upgraded to Fresnel rim-lit shell + subtle contours.
function ProceduralBrainOutline() {
  const fresnelMat = useMemo(
    () =>
      createFresnelBrainMaterial({
        baseColor: '#0d9488',
        rimColor: '#2dd4bf',
        baseOpacity: 0.055,
        rimOpacity: 0.30,
        rimPower: 2.35,
      }),
    []
  );

  useEffect(
    () => () => {
      fresnelMat.dispose();
    },
    [fresnelMat]
  );

  const sagittalArcPoints = useMemo(() => {
    const pts = [];
    const segments = 64;
    for (let i = 0; i <= segments; i += 1) {
      const theta = (i / segments) * Math.PI * 2;
      pts.push(new THREE.Vector3(0, -11 + Math.cos(theta) * 85, 8 + Math.sin(theta) * 61));
    }
    return new Float32Array(pts.flatMap((p) => [p.x, p.y, p.z]));
  }, []);

  const axialArcPoints = useMemo(() => {
    const pts = [];
    const segments = 64;
    for (let i = 0; i <= segments; i += 1) {
      const theta = (i / segments) * Math.PI * 2;
      pts.push(new THREE.Vector3(Math.cos(theta) * 71, -11 + Math.sin(theta) * 85, 8));
    }
    return new Float32Array(pts.flatMap((p) => [p.x, p.y, p.z]));
  }, []);

  return (
    <group name="procedural-brain-outline">
      {/* Left Cerebral Hemisphere (X < 0 in RAS+) */}
      <group position={[-33, -11, 8]} scale={[38, 84, 60]}>
        <mesh renderOrder={0} material={fresnelMat}>
          <sphereGeometry args={[1, 36, 28]} />
        </mesh>
        <mesh renderOrder={0}>
          <sphereGeometry args={[1.004, 16, 12]} />
          <meshBasicMaterial
            color="#2dd4bf"
            wireframe
            transparent
            opacity={0.075}
            depthWrite={false}
          />
        </mesh>
      </group>

      {/* Right Cerebral Hemisphere (X > 0 in RAS+) */}
      <group position={[33, -11, 8]} scale={[38, 84, 60]}>
        <mesh renderOrder={0} material={fresnelMat}>
          <sphereGeometry args={[1, 36, 28]} />
        </mesh>
        <mesh renderOrder={0}>
          <sphereGeometry args={[1.004, 16, 12]} />
          <meshBasicMaterial
            color="#2dd4bf"
            wireframe
            transparent
            opacity={0.075}
            depthWrite={false}
          />
        </mesh>
      </group>

      {/* Left & Right Cerebellar Hemispheres (Inferior-Posterior) */}
      {[-24, 24].map((cx) => (
        <group key={cx} position={[cx, -56, -44]} scale={[25, 26, 22]}>
          <mesh renderOrder={0} material={fresnelMat}>
            <sphereGeometry args={[1, 24, 18]} />
          </mesh>
          <mesh renderOrder={0}>
            <sphereGeometry args={[1.004, 10, 8]} />
            <meshBasicMaterial
              color="#2dd4bf"
              wireframe
              transparent
              opacity={0.055}
              depthWrite={false}
            />
          </mesh>
        </group>
      ))}

      {/* Brainstem (Inferior-Central) */}
      <mesh position={[0, -28, -56]} scale={[12, 13, 24]} renderOrder={0} material={fresnelMat}>
        <sphereGeometry args={[1, 20, 16]} />
      </mesh>

      {/* Interhemispheric Midline (X = 0) & Axial Reference Contours */}
      <line renderOrder={0}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[sagittalArcPoints, 3]} />
        </bufferGeometry>
        <lineBasicMaterial color="#2dd4bf" transparent opacity={0.22} depthWrite={false} />
      </line>
      <line renderOrder={0}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[axialArcPoints, 3]} />
        </bufferGeometry>
        <lineBasicMaterial color="#06b6d4" transparent opacity={0.14} depthWrite={false} />
      </line>
    </group>
  );
}

// ── Patient-specific brain surface (from this MRI's own brain mask) ──────────
// Same RAS+ centred-mm frame as the tumour meshes; translucent Fresnel teal rim shell.
function PatientBrainSurface({ gltfGroup }) {
  const ghost = useMemo(() => {
    if (!gltfGroup) return null;
    const clone = gltfGroup.clone(true);
    const mat = createFresnelBrainMaterial({
      baseColor: '#0d9488',
      rimColor: '#2dd4bf',
      baseOpacity: 0.05,
      rimOpacity: 0.34,
      rimPower: 2.35,
    });
    clone.traverse((child) => {
      if (child.isMesh) {
        if (child.geometry && !child.geometry.attributes?.normal) {
          child.geometry.computeVertexNormals();
        }
        child.material = mat;
        child.renderOrder = 0;
      }
    });
    clone.userData.ghostMaterial = mat;
    return clone;
  }, [gltfGroup]);

  useEffect(
    () => () => {
      ghost?.userData?.ghostMaterial?.dispose();
    },
    [ghost]
  );

  if (!ghost) return null;
  return <primitive object={ghost} />;
}

// ── Mid-Sagittal Reference Plane at X = 0 (Interhemispheric Fissure) ────────
// Keeps exact X=0 position & orientation; upgraded to softly feathered low-opacity plane + "Midline" label.
function MidSagittalPlane() {
  const planeMat = useMemo(() => createFeatheredMidlineMaterial(), []);
  const labelTex = useMemo(() => createMidlineLabelTexture(), []);

  useEffect(
    () => () => {
      planeMat.dispose();
      labelTex?.dispose();
    },
    [planeMat, labelTex]
  );

  return (
    <group name="mid-sagittal-plane">
      <mesh
        position={[0, -11, 8]}
        rotation={[0, Math.PI / 2, 0]}
        renderOrder={-1}
        material={planeMat}
      >
        <planeGeometry args={[180, 140]} />
      </mesh>
      {labelTex && (
        <sprite position={[0, 44, 62]} scale={[32, 8, 1]} renderOrder={4}>
          <spriteMaterial
            map={labelTex}
            transparent
            opacity={0.82}
            depthWrite={false}
          />
        </sprite>
      )}
    </group>
  );
}

// ── Class Mesh Primitive Component ──────────────────────────────────────────
function ParsedClassMesh({ classId, gltfGroup }) {
  const groupRef = useRef();
  const config = CLASS_CONFIGS[classId] || CLASS_CONFIGS[3];

  const { clonedGroup, sharedMaterial } = useMemo(() => {
    if (!gltfGroup) return { clonedGroup: null, sharedMaterial: null };
    const clone = gltfGroup.clone(true);
    const mat = new THREE.MeshStandardMaterial({
      color: config.color,
      transparent: true,
      opacity: config.opacity,
      emissive: config.emissive,
      emissiveIntensity: config.emissiveIntensity,
      roughness: config.roughness ?? 0.28,
      metalness: config.metalness ?? 0.12,
      side: THREE.DoubleSide,
      depthWrite: config.depthWrite ?? true,
    });
    clone.traverse((child) => {
      if (child.isMesh) {
        if (child.geometry && !child.geometry.attributes?.normal) {
          child.geometry.computeVertexNormals();
        }
        child.material = mat;
        child.renderOrder = config.renderOrder ?? 2;
      }
    });
    return { clonedGroup: clone, sharedMaterial: mat };
  }, [gltfGroup, config]);

  useEffect(
    () => () => {
      sharedMaterial?.dispose();
    },
    [sharedMaterial]
  );

  if (!clonedGroup) return null;
  return <primitive object={clonedGroup} ref={groupRef} />;
}

// ── Main Clinical Tumor Mesh Viewer ──────────────────────────────────────────
function TumorMeshViewerInner({
  uploadId,
  activeLayers = [1, 2, 3],
  viewPreset = null,
  showBrainOutline = true,
}) {
  const { data: meshResponse, isLoading, isError, error } = useMeshes(uploadId, [1, 2, 3]);
  const [parsedGroups, setParsedGroups] = useState({});
  const [parsing, setParsing] = useState(false);

  // Parse GLB base64 payloads when mesh response arrives
  useEffect(() => {
    if (!meshResponse?.meshes) return;

    let isMounted = true;
    setParsing(true);

    const parseAll = async () => {
      // Parse all GLBs concurrently (tumour classes + optional patient brain outline)
      const jobs = Object.entries(meshResponse.meshes)
        .filter(([, info]) => info?.gltf_b64)
        .map(([clsStr, info]) => ({ key: clsStr, b64: info.gltf_b64 }));
      if (meshResponse.brain_outline?.gltf_b64) {
        jobs.push({ key: 'brain', b64: meshResponse.brain_outline.gltf_b64 });
      }
      const settled = await Promise.all(
        jobs.map(async (job) => {
          try {
            return [job.key, await parseBase64GLB(job.b64)];
          } catch (err) {
            console.error(`Failed to parse GLB mesh for ${job.key}:`, err);
            return null;
          }
        })
      );
      const results = {};
      for (const entry of settled) {
        if (entry) results[entry[0]] = entry[1];
      }
      if (isMounted) {
        setParsedGroups(results);
        setParsing(false);
      }
    };

    parseAll();

    return () => {
      isMounted = false;
    };
  }, [meshResponse]);

  // Cleanup geometries and materials on unmount or when parsedGroups change
  useEffect(() => {
    return () => {
      Object.values(parsedGroups).forEach((grp) => {
        if (!grp) return;
        grp.traverse?.((child) => {
          if (child.isMesh) {
            child.geometry?.dispose();
            if (Array.isArray(child.material)) {
              child.material.forEach((m) => m?.dispose());
            } else {
              child.material?.dispose();
            }
          }
        });
      });
    };
  }, [parsedGroups]);

  // Loading state — calm skeleton shimmer
  if (isLoading || parsing) {
    return (
      <div className="dt-stage-state" role="status" aria-live="polite" data-testid="mesh-loading-state">
        <div className="dt-skeleton-orb" aria-hidden="true" />
        <div className="dt-skeleton-bars" aria-hidden="true">
          <div className="dt-skeleton-line" />
          <div className="dt-skeleton-line dt-skeleton-line--short" />
        </div>
        <p className="dt-state-desc" style={{ fontFamily: 'var(--dt-font-mono)', color: 'var(--dt-accent-teal-text)' }}>
          Loading 3D Tumor Volume Meshes…
        </p>
      </div>
    );
  }

  // Error state
  if (isError) {
    return (
      <div className="dt-stage-state" role="alert" data-testid="mesh-error-state">
        <div className="dt-state-icon dt-state-icon--error" aria-hidden="true">
          <AlertTriangle size={22} />
        </div>
        <h3 className="dt-state-title dt-state-title--error">Mesh load failed</h3>
        <p className="dt-state-desc">
          {error?.displayMessage || 'Could not fetch 3D meshes from backend server.'}
        </p>
      </div>
    );
  }

  const skippedClasses = meshResponse?.classes_skipped || [];
  const activeClassList = Array.isArray(activeLayers) ? activeLayers : [1, 2, 3];
  const renderedClasses = activeClassList.filter((cls) => parsedGroups[String(cls)] != null);

  return (
    <div className="dt-canvas-wrap dt-mesh-ready">
      {/* Missing class notification overlay */}
      {skippedClasses.length > 0 && (
        <div className="dt-skipped-stack">
          {skippedClasses.map((cls) => (
            <div key={cls} className="dt-skipped-chip">
              No {CLASS_CONFIGS[cls]?.name || `Class ${cls}`} voxels detected
            </div>
          ))}
        </div>
      )}

      {/* On-screen Orientation Compass Gizmo (top-right corner) */}
      <OrientationGizmo />

      {/* Frame & hemisphere orientation badge (bottom-left corner) */}
      <div className="dt-frame-pill">
        RAS+ Centred mm (−X = Left · +X = Right)
      </div>

      <Canvas
        frameloop="demand"
        dpr={[1, 2]}
        gl={{
          antialias: true,
          alpha: true,
          toneMapping: THREE.ACESFilmicToneMapping,
          toneMappingExposure: 1.08,
          outputColorSpace: THREE.SRGBColorSpace,
        }}
        camera={{ position: [-175, 170, 125], up: [0, 0, 1], fov: 42 }}
        style={{ width: '100%', height: '100%' }}
      >
        {/* Soft studio / radiology three-point lighting */}
        <ambientLight intensity={0.44} color="#dce8f5" />
        <hemisphereLight args={['#cfe8ff', '#161f33', 0.36]} />
        <directionalLight position={[-200, 220, 180]} intensity={1.15} color="#ffffff" />
        <directionalLight position={[200, -180, -100]} intensity={0.44} color="#93c5fd" />
        <directionalLight position={[140, -200, 160]} intensity={0.62} color="#38bdf8" />

        <CameraController viewPreset={viewPreset} />

        <Suspense fallback={null}>
          <Bounds fit clip observe margin={1.15}>
            <group>
              <MidSagittalPlane />
              {showBrainOutline &&
                (parsedGroups.brain ? (
                  <PatientBrainSurface gltfGroup={parsedGroups.brain} />
                ) : (
                  <ProceduralBrainOutline />
                ))}
              {renderedClasses.map((cls) => (
                <ParsedClassMesh key={cls} classId={cls} gltfGroup={parsedGroups[String(cls)]} />
              ))}
            </group>
          </Bounds>
        </Suspense>

        <OrbitControls target={[0, -10, 0]} enableDamping makeDefault />
      </Canvas>
    </div>
  );
}

const TumorMeshViewer = React.memo(TumorMeshViewerInner);
export default TumorMeshViewer;
