// Reads the packed file behind a custom art asset (client URL -> assets/), and its picture size.
import { readFileSync } from "node:fs";

const root = new URL("../", import.meta.url);

export function artPath(url) {
  const path = decodeURIComponent(new URL(url).pathname);
  const at = path.indexOf("/assets/custom/");
  return at < 0 ? null : new URL("assets/html5" + path.slice(at), root);
}

export const artBytes = asset => readFileSync(artPath(asset.url) ?? new URL(asset.url));

export function pictureSize(bytes) {
  if (bytes.toString("latin1", 1, 4) === "PNG") return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
  const kind = bytes.toString("latin1", 12, 16);
  if (kind === "VP8X") return [bytes.readUIntLE(24, 3) + 1, bytes.readUIntLE(27, 3) + 1];
  if (kind === "VP8L") { const bits = bytes.readUInt32LE(21); return [(bits & 0x3fff) + 1, ((bits >>> 14) & 0x3fff) + 1]; }
  return [bytes.readUInt16LE(26) & 0x3fff, bytes.readUInt16LE(28) & 0x3fff];
}
