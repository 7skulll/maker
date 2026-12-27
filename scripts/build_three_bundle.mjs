#!/usr/bin/env node
/**
 * Build offline, self-contained `maker/renderers/vendor/maker-three.bundle.js`
 * + `maker/renderers/vendor/maker-three.meta.json` using esbuild + npm `three`.
 *
 * Usage:
 *   node scripts/build_three_bundle.mjs
 */
import { execSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");
const entryPath = path.join(__dirname, "maker_three_entry.mjs");
const vendorDir = path.join(repoRoot, "maker", "renderers", "vendor");
const outFile = path.join(vendorDir, "maker-three.bundle.js");
const metaFile = path.join(vendorDir, "maker-three.meta.json");

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "maker-three-build-"));
try {
  const pkgJson = {
    name: "maker-three-builder",
    private: true,
    dependencies: {
      three: "0.188.0",
      esbuild: "^0.25.0",
    },
  };
  fs.writeFileSync(path.join(tmpDir, "package.json"), JSON.stringify(pkgJson, null, 2));
  console.log("[build-three] Installing three + esbuild in temp dir:", tmpDir);
  execSync("npm install --no-audit --no-fund", { cwd: tmpDir, stdio: "inherit" });

  fs.mkdirSync(vendorDir, { recursive: true });
  const esbuildBin = path.join(tmpDir, "node_modules", ".bin", process.platform === "win32" ? "esbuild.cmd" : "esbuild");
  const nodePaths = path.join(tmpDir, "node_modules");
  const cmd = `"${esbuildBin}" "${entryPath}" --bundle --format=iife --minify --target=chrome120 --outfile="${outFile}"`;
  console.log("[build-three] Bundling maker-three.bundle.js...");
  execSync(cmd, {
    cwd: tmpDir,
    stdio: "inherit",
    env: { ...process.env, NODE_PATH: nodePaths },
  });

  const threePkg = JSON.parse(
    fs.readFileSync(path.join(tmpDir, "node_modules", "three", "package.json"), "utf8")
  );
  const content = fs.readFileSync(outFile);
  const sha256 = crypto.createHash("sha256").update(content).digest("hex");
  const meta = {
    bundle_file: "maker-three.bundle.js",
    sdk_version: "1.0.0",
    three_version: threePkg.version,
    format: "iife",
    globals: ["window.THREE", "window.MakerThree"],
    addons: [
      "RoomEnvironment",
      "RoundedBoxGeometry",
      "GLTFLoader",
      "EffectComposer",
      "RenderPass",
      "UnrealBloomPass",
      "OutputPass",
      "SMAAPass",
    ],
    size_bytes: content.length,
    sha256,
  };
  fs.writeFileSync(metaFile, JSON.stringify(meta, null, 2) + "\n", "utf8");
  console.log(`[build-three] Built ${outFile} (${(content.length / 1024).toFixed(1)} KB, three ${threePkg.version}, sha256=${sha256.slice(0, 12)})`);
} finally {
  fs.rmSync(tmpDir, { recursive: true, force: true });
}
