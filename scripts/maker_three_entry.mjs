/**
 * MakerThree runtime entry: bundles Three.js core, curated cinema addons,
 * and deterministic frame-driven 3D stage helpers into a single offline IIFE
 * (`maker/renderers/vendor/maker-three.bundle.js`) compatible with file:// URLs.
 */
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import { SMAAPass } from "three/examples/jsm/postprocessing/SMAAPass.js";

const QUALITY_PRESETS = {
  audit: {
    tier: "audit",
    shadowMapSize: 512,
    msaaSamples: 0,
    bloom: false,
    bloomStrength: 0.35,
    bloomRadius: 0.45,
    bloomThreshold: 0.82,
    particleScale: 0.4,
    envIntensity: 0.9,
    pixelRatio: 1,
    toneMappingExposure: 1.05,
  },
  preview: {
    tier: "preview",
    shadowMapSize: 1024,
    msaaSamples: 0,
    bloom: false,
    bloomStrength: 0.38,
    bloomRadius: 0.5,
    bloomThreshold: 0.8,
    particleScale: 0.6,
    envIntensity: 1.0,
    pixelRatio: 1,
    toneMappingExposure: 1.06,
  },
  final: {
    tier: "final",
    shadowMapSize: 2048,
    msaaSamples: 4,
    bloom: true,
    bloomStrength: 0.44,
    bloomRadius: 0.55,
    bloomThreshold: 0.78,
    particleScale: 1.0,
    envIntensity: 1.15,
    pixelRatio: 1,
    toneMappingExposure: 1.08,
  },
};

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function lerp(a, b, t) {
  return a + (b - a) * t;
}

const ease = {
  linear: (t) => clamp(t, 0, 1),
  smoothstep: (t) => {
    const x = clamp(t, 0, 1);
    return x * x * (3 - 2 * x);
  },
  inOutCubic: (t) => {
    const x = clamp(t, 0, 1);
    return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
  },
  outCubic: (t) => {
    const x = clamp(t, 0, 1);
    return 1 - Math.pow(1 - x, 3);
  },
  inOutQuint: (t) => {
    const x = clamp(t, 0, 1);
    return x < 0.5 ? 16 * x * x * x * x * x : 1 - Math.pow(-2 * x + 2, 5) / 2;
  },
  outExpo: (t) => {
    const x = clamp(t, 0, 1);
    return x === 1 ? 1 : 1 - Math.pow(2, -10 * x);
  },
};

/**
 * Deterministic PRNG so multi-process frame shards produce identical geometry/particles.
 */
function mulberry32(seed) {
  let a = (Number(seed) || 1) >>> 0;
  return function next() {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Merge runtime quality preset from Maker1/Maker2 injected props + act overrides.
 */
function resolveQuality(props = {}) {
  const injected = (props && props.__maker_quality) || {};
  const userOverrides = (props && props.three_quality) || {};
  const tierRaw = userOverrides.tier || injected.tier || "final";
  const base = QUALITY_PRESETS[tierRaw] || QUALITY_PRESETS.final;
  const merged = { ...base };

  const mapKey = (src) => {
    if (!src || typeof src !== "object") return;
    if (src.tier) merged.tier = String(src.tier);
    if (src.shadow_map_size != null || src.shadowMapSize != null) {
      merged.shadowMapSize = Number(src.shadow_map_size ?? src.shadowMapSize);
    }
    if (src.msaa_samples != null || src.msaaSamples != null) {
      merged.msaaSamples = Number(src.msaa_samples ?? src.msaaSamples);
    }
    if (src.bloom != null) merged.bloom = Boolean(src.bloom);
    if (src.bloom_strength != null || src.bloomStrength != null) {
      merged.bloomStrength = Number(src.bloom_strength ?? src.bloomStrength);
    }
    if (src.bloom_radius != null || src.bloomRadius != null) {
      merged.bloomRadius = Number(src.bloom_radius ?? src.bloomRadius);
    }
    if (src.bloom_threshold != null || src.bloomThreshold != null) {
      merged.bloomThreshold = Number(src.bloom_threshold ?? src.bloomThreshold);
    }
    if (src.particle_scale != null || src.particleScale != null) {
      merged.particleScale = Number(src.particle_scale ?? src.particleScale);
    }
    if (src.env_intensity != null || src.envIntensity != null) {
      merged.envIntensity = Number(src.env_intensity ?? src.envIntensity);
    }
    if (src.dpr != null || src.pixelRatio != null) {
      merged.pixelRatio = Number(src.dpr ?? src.pixelRatio);
    }
    if (src.tone_mapping_exposure != null || src.toneMappingExposure != null) {
      merged.toneMappingExposure = Number(src.tone_mapping_exposure ?? src.toneMappingExposure);
    }
  };

  mapKey(injected);
  mapKey(userOverrides);
  return merged;
}

/**
 * Deterministic 3D camera keyframe sampler.
 * Keyframes: [{ frame: 0, pos: [x,y,z], target: [x,y,z], fov?: 42, ease?: 'inOutCubic' }, ...]
 */
function sampleCamera3D(keyframes, frame, fps = 30) {
  if (!Array.isArray(keyframes) || keyframes.length === 0) {
    return { pos: [0, 3.2, 8.5], target: [0, 0, 0], fov: 40 };
  }
  const sorted = [...keyframes]
    .map((k) => ({
      frame: k.frame != null ? Number(k.frame) : Math.round(Number(k.time_sec || 0) * fps),
      pos: k.pos || [0, 3.2, 8.5],
      target: k.target || [0, 0, 0],
      fov: k.fov != null ? Number(k.fov) : 40,
      easeName: k.ease || "inOutCubic",
    }))
    .sort((a, b) => a.frame - b.frame);

  if (frame <= sorted[0].frame) return sorted[0];
  const last = sorted[sorted.length - 1];
  if (frame >= last.frame) return last;

  for (let i = 0; i < sorted.length - 1; i++) {
    const a = sorted[i];
    const b = sorted[i + 1];
    if (frame >= a.frame && frame <= b.frame) {
      const span = Math.max(1, b.frame - a.frame);
      const rawT = (frame - a.frame) / span;
      const easeFn = ease[b.easeName] || ease.inOutCubic;
      const t = easeFn(rawT);
      return {
        pos: [lerp(a.pos[0], b.pos[0], t), lerp(a.pos[1], b.pos[1], t), lerp(a.pos[2], b.pos[2], t)],
        target: [
          lerp(a.target[0], b.target[0], t),
          lerp(a.target[1], b.target[1], t),
          lerp(a.target[2], b.target[2], t),
        ],
        fov: lerp(a.fov, b.fov, t),
      };
    }
  }
  return last;
}

/**
 * Project a 3D world position onto 2D viewport pixel coordinates for crisp DOM/SVG callouts.
 */
function projectToScreen(point3, camera, width, height) {
  const v = point3 instanceof THREE.Vector3 ? point3.clone() : new THREE.Vector3(point3[0], point3[1], point3[2]);
  v.project(camera);
  const visible = v.z >= -1 && v.z <= 1;
  return {
    x: (v.x * 0.5 + 0.5) * width,
    y: (-v.y * 0.5 + 0.5) * height,
    ndcZ: v.z,
    visible,
  };
}

/**
 * Create a cinema-grade deterministic Three.js stage with PBR IBL, ACES Filmic tone mapping,
 * optional MSAA + UnrealBloom postprocessing (opaque mode), or clean alpha output (hybrid_overlay).
 */
function createStage(options = {}) {
  const width = Number(options.width || window.innerWidth || 1920);
  const height = Number(options.height || window.innerHeight || 1080);
  const transparent = Boolean(options.transparent);
  const background = options.background != null ? options.background : 0x090d16;
  const fogColor = options.fogColor != null ? options.fogColor : background;
  const fogDensity = options.fogDensity != null ? Number(options.fogDensity) : 0.0;
  const fov = Number(options.fov || 40);
  const near = Number(options.near || 0.1);
  const far = Number(options.far || 200);
  const useStudioLights = options.studioLights !== false;
  const useRoomEnv = options.roomEnvironment !== false;

  let quality = resolveQuality(options.props || {});

  const canvas = options.canvas || document.createElement("canvas");
  if (!canvas.parentElement) {
    canvas.style.position = "fixed";
    canvas.style.inset = "0";
    canvas.style.width = "100%";
    canvas.style.height = "100%";
    canvas.style.display = "block";
    const mount = options.container || document.body;
    mount.prepend(canvas);
  }

  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    alpha: transparent,
    premultipliedAlpha: false,
    preserveDrawingBuffer: true,
    powerPreference: "high-performance",
  });
  renderer.setPixelRatio(quality.pixelRatio || 1);
  renderer.setSize(width, height, false);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = quality.toneMappingExposure;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  if (transparent) {
    renderer.setClearColor(0x000000, 0);
  } else {
    renderer.setClearColor(background, 1);
  }

  const scene = new THREE.Scene();
  if (!transparent && background != null) {
    scene.background = new THREE.Color(background);
    if (fogDensity > 0) {
      scene.fog = new THREE.FogExp2(fogColor, fogDensity);
    }
  }

  const camera = new THREE.PerspectiveCamera(fov, width / height, near, far);
  camera.position.set(0, 3.2, 8.5);
  camera.lookAt(0, 0, 0);

  // Procedural studio IBL environment (0 external .hdr files needed)
  let pmrem = null;
  let envRT = null;
  if (useRoomEnv) {
    pmrem = new THREE.PMREMGenerator(renderer);
    envRT = pmrem.fromScene(new RoomEnvironment(), 0.04);
    scene.environment = envRT.texture;
    if ("environmentIntensity" in scene) {
      scene.environmentIntensity = quality.envIntensity;
    }
  }

  // Classic cinema three-point lighting
  const lights = {};
  if (useStudioLights) {
    const hemi = new THREE.HemisphereLight(0xdce8ff, 0x161b26, 0.55);
    scene.add(hemi);
    lights.hemi = hemi;

    const key = new THREE.DirectionalLight(0xfff4e6, 2.3);
    key.position.set(7, 11, 8);
    key.castShadow = true;
    key.shadow.mapSize.set(quality.shadowMapSize, quality.shadowMapSize);
    key.shadow.camera.near = 1;
    key.shadow.camera.far = 36;
    key.shadow.camera.left = -10;
    key.shadow.camera.right = 10;
    key.shadow.camera.top = 10;
    key.shadow.camera.bottom = -10;
    key.shadow.bias = -0.0004;
    key.shadow.normalBias = 0.02;
    scene.add(key);
    lights.key = key;

    const rim = new THREE.DirectionalLight(0x4fc3ff, 1.35);
    rim.position.set(-8, 5, -7);
    scene.add(rim);
    lights.rim = rim;

    const fill = new THREE.DirectionalLight(0xffb454, 0.55);
    fill.position.set(-6, 2, 7);
    scene.add(fill);
    lights.fill = fill;
  }

  // Post-processing composer (opaque mode + bloom enabled)
  let composer = null;
  let bloomPass = null;
  let composerTarget = null;
  const gl = renderer.getContext();
  const isWebGL2 = renderer.capabilities.isWebGL2;

  function rebuildComposer() {
    if (composerTarget) {
      composerTarget.dispose();
      composerTarget = null;
    }
    composer = null;
    bloomPass = null;
    // Transparent hybrid_overlay uses direct WebGLRenderer to preserve clean RGBA alpha channel.
    if (transparent || !quality.bloom) {
      return;
    }
    const maxSamples = renderer.capabilities.maxSamples || 0;
    const samples = isWebGL2 ? Math.min(quality.msaaSamples || 0, maxSamples) : 0;
    composerTarget = new THREE.WebGLRenderTarget(width, height, {
      type: THREE.HalfFloatType,
      samples,
    });
    composer = new EffectComposer(renderer, composerTarget);
    composer.setPixelRatio(quality.pixelRatio || 1);
    composer.setSize(width, height);
    composer.addPass(new RenderPass(scene, camera));
    bloomPass = new UnrealBloomPass(
      new THREE.Vector2(width, height),
      quality.bloomStrength,
      quality.bloomRadius,
      quality.bloomThreshold
    );
    composer.addPass(bloomPass);
    composer.addPass(new OutputPass());
  }

  rebuildComposer();

  // Diagnostic telemetry for Maker1 Layer 1 WebGL audit
  const dbg = gl ? gl.getExtension("WEBGL_debug_renderer_info") : null;
  const status = {
    ready: Boolean(gl),
    threeRevision: THREE.REVISION,
    webglVersion: gl ? gl.getParameter(gl.VERSION) : null,
    rendererInfo: dbg && gl ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl ? gl.getParameter(gl.RENDERER) : null,
    isWebGL2: Boolean(isWebGL2),
    transparent,
    qualityTier: quality.tier,
    bloomActive: Boolean(composer),
    lastFrame: null,
    errors: [],
  };
  window.__MAKER_THREE_STATUS__ = status;

  let appliedKey = JSON.stringify(quality);

  function applyQuality(props) {
    const next = resolveQuality(props);
    const nextKey = JSON.stringify(next);
    if (nextKey === appliedKey) return quality;
    appliedKey = nextKey;
    quality = next;
    renderer.setPixelRatio(quality.pixelRatio || 1);
    renderer.setSize(width, height, false);
    renderer.toneMappingExposure = quality.toneMappingExposure;
    if ("environmentIntensity" in scene) {
      scene.environmentIntensity = quality.envIntensity;
    }
    if (lights.key && lights.key.shadow) {
      const sz = quality.shadowMapSize || 1024;
      if (lights.key.shadow.mapSize.x !== sz) {
        lights.key.shadow.mapSize.set(sz, sz);
        if (lights.key.shadow.map) {
          lights.key.shadow.map.dispose();
          lights.key.shadow.map = null;
        }
      }
    }
    rebuildComposer();
    status.qualityTier = quality.tier;
    status.bloomActive = Boolean(composer);
    return quality;
  }

  function applyCamera(camState) {
    if (!camState) return;
    camera.position.set(camState.pos[0], camState.pos[1], camState.pos[2]);
    if (camState.fov != null && Math.abs(camera.fov - camState.fov) > 1e-4) {
      camera.fov = camState.fov;
      camera.updateProjectionMatrix();
    }
    camera.lookAt(camState.target[0], camState.target[1], camState.target[2]);
    camera.updateMatrixWorld(true);
  }

  function render(frameIdx = null) {
    if (composer) {
      composer.render();
    } else {
      renderer.render(scene, camera);
    }
    if (gl && typeof gl.finish === "function") {
      gl.finish();
    }
    if (frameIdx != null) {
      status.lastFrame = Number(frameIdx);
    }
  }

  function dispose() {
    if (composerTarget) composerTarget.dispose();
    if (envRT) envRT.dispose();
    if (pmrem) pmrem.dispose();
    renderer.dispose();
  }

  return {
    THREE,
    canvas,
    renderer,
    scene,
    camera,
    lights,
    width,
    height,
    transparent,
    get quality() {
      return quality;
    },
    applyQuality,
    applyCamera,
    project: (pt) => projectToScreen(pt, camera, width, height),
    render,
    dispose,
  };
}

const MakerThree = {
  VERSION: "1.0.0",
  THREE_REVISION: THREE.REVISION,
  THREE,
  addons: {
    RoomEnvironment,
    RoundedBoxGeometry,
    GLTFLoader,
    EffectComposer,
    RenderPass,
    UnrealBloomPass,
    OutputPass,
    SMAAPass,
  },
  QUALITY_PRESETS,
  clamp,
  lerp,
  ease,
  mulberry32,
  resolveQuality,
  sampleCamera3D,
  projectToScreen,
  createStage,
};

if (typeof window !== "undefined") {
  window.THREE = THREE;
  window.MakerThree = MakerThree;
}

export { THREE, MakerThree };
export default MakerThree;
