"use strict";
// =============================================================================
// Watchwick — app icon (no dependencies)
// -----------------------------------------------------------------------------
// The dashboard's favicon (a pulse line on a dark tile, drawn on a 32-unit grid)
// rendered at any size: PNG for the phone home screen, ICO for the Windows app.
//   png(size, {full})  full = square, edge to edge (iOS and "maskable" icons are
//                      cropped by the phone), otherwise a rounded tile on clear
//   ico(sizes)         a Windows .ico holding PNG images
// =============================================================================
const zlib = require("node:zlib");

const BG = [0x11, 0x1b, 0x20], LINE = [0x6a, 0xef, 0xc4];
const PATH = [[4, 17], [10, 17], [14, 6], [19, 26], [23, 17], [28, 17]];
const HALF = 1.5, RADIUS = 9;          // stroke width 3, corner radius 9 (units of the 32 grid)

function segDist(px, py, [ax, ay], [bx, by]) {
  const dx = bx - ax, dy = by - ay;
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}
function inTile(x, y, r) {            // inside the 32x32 tile with rounded corners of radius r
  if (x < 0 || y < 0 || x > 32 || y > 32) return false;
  const cx = Math.max(r, Math.min(32 - r, x)), cy = Math.max(r, Math.min(32 - r, y));
  return Math.hypot(x - cx, y - cy) <= r;
}

// RGBA pixels, 4x4 samples per pixel. full: no rounded corners, and the line drawn at
// 80% so it stays inside the area a phone keeps when it crops the icon to its shape.
function pixels(size, { full = false } = {}) {
  const out = Buffer.alloc(size * size * 4), n = 4, unit = 32 / size;
  const zoom = full ? 0.8 : 1;
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      let tile = 0, line = 0;
      for (let sy = 0; sy < n; sy++)
        for (let sx = 0; sx < n; sx++) {
          const gx = (x + (sx + 0.5) / n) * unit, gy = (y + (sy + 0.5) / n) * unit;
          if (!(full || inTile(gx, gy, RADIUS))) continue;
          tile++;
          const lx = 16 + (gx - 16) / zoom, ly = 16 + (gy - 16) / zoom;
          for (let i = 1; i < PATH.length; i++)
            if (segDist(lx, ly, PATH[i - 1], PATH[i]) <= HALF) { line++; break; }
        }
      const o = (y * size + x) * 4, cover = line / tile || 0;
      for (let c = 0; c < 3; c++) out[o + c] = Math.round(BG[c] + (LINE[c] - BG[c]) * cover);
      out[o + 3] = Math.round(255 * tile / (n * n));
    }
  return out;
}

const CRC = Array.from({ length: 256 }, (_, n) => {
  for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1;
  return n >>> 0;
});
function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC[(c ^ b) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}
function chunk(type, data) {
  const len = Buffer.alloc(4), crc = Buffer.alloc(4), body = Buffer.concat([Buffer.from(type, "ascii"), data]);
  len.writeUInt32BE(data.length);
  crc.writeUInt32BE(crc32(body));
  return Buffer.concat([len, body, crc]);
}

const cache = new Map();
function png(size, opts = {}) {
  const key = size + (opts.full ? "f" : "");
  if (cache.has(key)) return cache.get(key);
  const rgba = pixels(size, opts), rows = Buffer.alloc((size * 4 + 1) * size);
  for (let y = 0; y < size; y++) rgba.copy(rows, y * (size * 4 + 1) + 1, y * size * 4, (y + 1) * size * 4);
  const head = Buffer.alloc(13);
  head.writeUInt32BE(size, 0); head.writeUInt32BE(size, 4);
  head[8] = 8; head[9] = 6;                     // 8-bit RGBA
  const out = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", head), chunk("IDAT", zlib.deflateSync(rows, { level: 9 })), chunk("IEND", Buffer.alloc(0))]);
  cache.set(key, out);
  return out;
}

// A .ico with PNG images (Windows Vista and later read these at every size).
function ico(sizes = [16, 20, 24, 32, 40, 48, 64, 256]) {
  const images = sizes.map(s => png(s));
  const head = Buffer.alloc(6 + 16 * sizes.length);
  head.writeUInt16LE(1, 2); head.writeUInt16LE(sizes.length, 4);
  let offset = head.length;
  sizes.forEach((s, i) => {
    const e = 6 + 16 * i;
    head[e] = s >= 256 ? 0 : s; head[e + 1] = s >= 256 ? 0 : s;
    head.writeUInt16LE(1, e + 4); head.writeUInt16LE(32, e + 6);
    head.writeUInt32LE(images[i].length, e + 8); head.writeUInt32LE(offset, e + 12);
    offset += images[i].length;
  });
  return Buffer.concat([head, ...images]);
}

// Home-screen app details for the dashboard (served as /manifest.webmanifest).
const MANIFEST = {
  name: "Watchwick", short_name: "Watchwick", description: "What your coding agents are doing",
  start_url: "/", scope: "/", display: "standalone", background_color: "#0b1115", theme_color: "#111b20",
  icons: [
    { src: "/icon-192.png", sizes: "192x192", type: "image/png" },
    { src: "/icon-512.png", sizes: "512x512", type: "image/png" },
    { src: "/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
  ],
};

if (require.main === module) {              // node core/icon.js out.ico | out.png [size]
  const [file, size] = process.argv.slice(2);
  if (!file) { console.error("Usage: node core/icon.js <file.ico|file.png> [size]"); process.exit(1); }
  require("node:fs").writeFileSync(file, file.endsWith(".ico") ? ico() : png(Number(size) || 512));
  console.log("Wrote " + file);
}

module.exports = { png, ico, pixels, crc32, MANIFEST };
