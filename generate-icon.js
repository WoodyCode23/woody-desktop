/**
 * generate-icon.js
 * Creates assets/icon.png — a 32x32 teal circle on dark background.
 * Run with: node generate-icon.js
 *
 * No external dependencies — writes a raw PNG using only Node.js built-ins.
 * PNG structure: signature + IHDR + IDAT (zlib-deflated pixel data) + IEND.
 */

const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const WIDTH = 32;
const HEIGHT = 32;

// Colors
const BG = { r: 10, g: 10, b: 15, a: 255 };      // #0a0a0f
const FG = { r: 100, g: 255, b: 218, a: 255 };    // #64ffda (teal)

// Build raw RGBA pixel rows
const rows = [];
const cx = WIDTH / 2;
const cy = HEIGHT / 2;
const radius = WIDTH / 2 - 2; // slight padding

for (let y = 0; y < HEIGHT; y++) {
  // PNG filter byte (0 = None) + 4 bytes per pixel
  const row = Buffer.alloc(1 + WIDTH * 4);
  row[0] = 0; // filter type: None
  for (let x = 0; x < WIDTH; x++) {
    const dx = x + 0.5 - cx;
    const dy = y + 0.5 - cy;
    const inCircle = Math.sqrt(dx * dx + dy * dy) <= radius;
    const color = inCircle ? FG : BG;
    const offset = 1 + x * 4;
    row[offset + 0] = color.r;
    row[offset + 1] = color.g;
    row[offset + 2] = color.b;
    row[offset + 3] = color.a;
  }
  rows.push(row);
}

const rawPixels = Buffer.concat(rows);
const compressed = zlib.deflateSync(rawPixels, { level: 9 });

// ── PNG chunk helpers ─────────────────────────────────────────────────────────
function crc32(buf) {
  const table = crc32.table || (crc32.table = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = (c & 1) ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      t[n] = c;
    }
    return t;
  })());
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = table[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function chunk(type, data) {
  const typeBytes = Buffer.from(type, 'ascii');
  const lenBuf = Buffer.alloc(4);
  lenBuf.writeUInt32BE(data.length, 0);
  const body = Buffer.concat([typeBytes, data]);
  const crcBuf = Buffer.alloc(4);
  crcBuf.writeUInt32BE(crc32(body), 0);
  return Buffer.concat([lenBuf, typeBytes, data, crcBuf]);
}

// ── IHDR ─────────────────────────────────────────────────────────────────────
const ihdr = Buffer.alloc(13);
ihdr.writeUInt32BE(WIDTH, 0);
ihdr.writeUInt32BE(HEIGHT, 4);
ihdr[8] = 8;   // bit depth
ihdr[9] = 6;   // color type: RGBA
ihdr[10] = 0;  // compression
ihdr[11] = 0;  // filter
ihdr[12] = 0;  // interlace

// ── Assemble PNG ──────────────────────────────────────────────────────────────
const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
const png = Buffer.concat([
  signature,
  chunk('IHDR', ihdr),
  chunk('IDAT', compressed),
  chunk('IEND', Buffer.alloc(0)),
]);

const outPath = path.join(__dirname, 'assets', 'icon.png');
fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, png);
console.log(`Written: ${outPath} (${png.length} bytes)`);
