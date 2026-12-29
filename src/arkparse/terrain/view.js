// The page behind arkparse.terrain.TerrainView (view.py puts the scene in it as JSON). Plain WebGL 2, no libraries.
// The page works in metres around `mid`: X = east (world x), Y = up (world z), Z = south (world y).
(async () => {
"use strict";
const S = JSON.parse(document.getElementById("scene").textContent);
const el = (tag, css, text = "", parent = document.body) => {
  const e = document.createElement(tag);
  e.style.cssText = css; e.textContent = text; parent.append(e);
  return e;
};
const PANEL = "position:fixed;background:#0b0d10d9;border:1px solid #2a3038;border-radius:6px;padding:8px 10px;";
document.body.style.cssText = "margin:0;overflow:hidden;background:#0b0d10;color:#d6dde6;font:13px/1.5 system-ui,sans-serif";
const canvas = el("canvas", "position:fixed;inset:0;width:100%;height:100%;touch-action:none;cursor:grab");
const gl = canvas.getContext("webgl2", { antialias: true });
if (!gl) { el("p", PANEL + "top:20px;left:20px", "This view needs WebGL 2, which this browser doesn't offer."); return; }

// ---------------------------------------------------------------- the land --
const unpack = async (text, Type) => {
  const bytes = Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
  return new Type(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).arrayBuffer());
};
const [gi, gj, gz, tris] = await Promise.all([unpack(S.i, Uint16Array), unpack(S.j, Uint16Array), unpack(S.z, Float32Array), unpack(S.tris, Uint32Array)]);
const count = gz.length;
const mid = S.focus ? [0, 1, 2].map((k) => (S.focus[0][k] + S.focus[1][k]) / 2)
  : [S.origin[0] + gi.reduce((a, b) => a + b, 0) / count * S.step, S.origin[1] + gj.reduce((a, b) => a + b, 0) / count * S.step, S.zrange[0]];
const local = (p) => [(p[0] - mid[0]) / 100, (p[2] - mid[2]) / 100, (p[1] - mid[1]) / 100];
const world = (p) => [p[0] * 100 + mid[0], p[2] * 100 + mid[1], p[1] * 100 + mid[2]];
const pos = new Float32Array(count * 3), normal = new Float32Array(count * 3);
for (let k = 0; k < count; k++) pos.set(local([S.origin[0] + gi[k] * S.step, S.origin[1] + gj[k] * S.step, gz[k]]), k * 3);
const wire = [];
for (let n = 0; n < tris.length; n += 3) {
  const t = [tris[n], tris[n + 1], tris[n + 2]], [a, b, c] = t.map((v) => v * 3);
  const ux = pos[b] - pos[a], uy = pos[b + 1] - pos[a + 1], uz = pos[b + 2] - pos[a + 2];
  const vx = pos[c] - pos[a], vy = pos[c + 1] - pos[a + 1], vz = pos[c + 2] - pos[a + 2];
  let x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
  if (y < 0) { x = -x; y = -y; z = -z; }
  for (const v of [a, b, c]) { normal[v] += x; normal[v + 1] += y; normal[v + 2] += z; }
  if (gi[t[0]] === gi[t[1]] || gj[t[0]] === gj[t[1]]) wire.push(t[0], t[1]);       // no diagonals: the wires form squares
  wire.push(t[1], t[2], t[2], t[0]);
}

// ---------------------------------------------------------------- drawing --
const LIGHT = `
vec3 srgb(vec3 c) { c = clamp(c, 0.0, 1.0); return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c)); }
vec3 linear(vec3 c) { return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c)); }
vec3 lit(vec3 c, vec3 n) {      // sky light from above, a little from below, and a sun
  vec3 sky = mix(vec3(0.014, 0.018, 0.024), vec3(0.521, 0.658, 1.0), n.y * 0.5 + 0.5) * 1.6;
  return c * (sky + 1.2 * max(dot(n, normalize(vec3(0.4, 1.0, 0.3))), 0.0)) / 3.14159;
}`;
const program = (vert, frag) => {
  const p = gl.createProgram();
  for (const [type, body] of [[gl.VERTEX_SHADER, vert], [gl.FRAGMENT_SHADER, frag]]) {
    const s = gl.createShader(type);
    gl.shaderSource(s, "#version 300 es\nprecision highp float;\nuniform mat4 uView; uniform vec2 uScreen; uniform float uAlpha;\n"
      + (type === gl.FRAGMENT_SHADER ? "out vec4 color;" + LIGHT : "") + body);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  const at = {};
  return { p, u: (name) => (at[name] ??= gl.getUniformLocation(p, name)) };
};
const LAND = program(`
layout(location=0) in vec3 at; layout(location=1) in vec3 normal;
out vec3 vAt; out vec3 vNormal;
void main() { vAt = at; vNormal = normal; gl_Position = uView * vec4(at, 1.0); }`, `
in vec3 vAt; in vec3 vNormal;
uniform vec2 uHeights; uniform vec4 uArea; uniform bool uWire; uniform bool uPicture; uniform sampler2D uMap;
vec3 hsl(float h, float s, float l) {
  vec3 k = mod(vec3(0.0, 8.0, 4.0) + h * 12.0, 12.0);
  return l - s * min(l, 1.0 - l) * max(min(min(k - 3.0, 9.0 - k), 1.0), -1.0);
}
void main() {
  float s = clamp((vAt.y - uHeights.x) / (uHeights.y - uHeights.x), 0.0, 1.0);
  vec3 c = hsl(0.5 - 0.42 * s, 0.65, 0.38 + 0.4 * s * s) * (uWire ? 1.3 : 0.7);
  vec2 uv = (vAt.xz - uArea.xy) / uArea.zw;
  if (uPicture && uv == clamp(uv, 0.0, 1.0)) c = linear(texture(uMap, uv).rgb) * 1.3;
  vec3 n = normalize(vNormal);
  if (!uWire && !uPicture) c *= mix(0.03, 0.5, smoothstep(0.0, 0.8, 1.0 - n.y));      // nearly black where it is flat, so the wires stand out
  color = vec4(srgb(uWire ? c : lit(c, n)), uAlpha);
}`);
const WATER = program(`
layout(location=0) in vec3 at; out vec3 vAt;
void main() { vAt = at; gl_Position = uView * vec4(at, 1.0); }`, `
in vec3 vAt;
void main() {      // deep blue with thin wave crests, which fade out in the distance
  vec2 p = vAt.xz;
  float crest = 0.0;
  for (int k = 0; k < 2; k++) {
    float w = p.y / (6.0 + 5.0 * float(k)) + 0.5 * sin(p.x / (9.0 + 4.0 * float(k)) + float(k) * 2.0), wide = fwidth(w);
    crest += (1.0 - smoothstep(0.03, 0.03 + 1.5 * wide, abs(fract(w) - 0.5))) * (1.0 - smoothstep(0.1, 0.6, wide));
  }
  color = vec4(mix(vec3(0.055, 0.208, 0.341), vec3(0.55, 0.78, 0.94), 0.2 * crest), uAlpha);
}`);
const SOLID = program(`
layout(location=0) in vec3 at; layout(location=1) in vec3 normal; layout(location=2) in vec3 rgb;
out vec3 vNormal; out vec3 vRgb;
void main() { vNormal = normal; vRgb = rgb; gl_Position = uView * vec4(at, 1.0); }`, `
in vec3 vNormal; in vec3 vRgb;
void main() { color = vec4(srgb(lit(linear(vRgb) * 1.6, normalize(vNormal))), uAlpha); }`);
// Lines and dots are pulled a little towards the camera, so the ground they lie on doesn't cut into them.
const NEARER = "vec4 nearer(vec4 p) { p.z -= 0.0004 * p.w; return p; }";
const LINE = program(NEARER + `
layout(location=0) in vec3 a; layout(location=1) in vec3 b; layout(location=2) in vec3 rgb; layout(location=3) in float wide;
out vec3 vRgb;
void main() {
  vec4 p = uView * vec4(a, 1.0), q = uView * vec4(b, 1.0);
  if (p.w < 0.05) p = mix(p, q, (0.05 - p.w) / max(q.w - p.w, 1e-6));       // cut off what lies behind the camera
  if (q.w < 0.05) q = mix(q, p, (0.05 - q.w) / max(p.w - q.w, 1e-6));
  vec2 d = (q.xy / q.w - p.xy / p.w) * uScreen;
  d = length(d) > 1e-4 ? normalize(d) : vec2(1.0, 0.0);
  vec4 o = gl_VertexID % 2 == 0 ? p : q;
  o.xy += vec2(-d.y, d.x) * (gl_VertexID < 2 ? -wide : wide) / uScreen * o.w;
  vRgb = rgb; gl_Position = nearer(o);
}`, `
in vec3 vRgb;
void main() { color = vec4(vRgb, uAlpha); }`);
const DOT = program(NEARER + `
layout(location=0) in vec3 at; layout(location=1) in vec3 rgb; uniform float uSize; out vec3 vRgb;
void main() { vRgb = rgb; gl_Position = nearer(uView * vec4(at, 1.0)); gl_PointSize = uSize; }`, `
in vec3 vRgb;
void main() {
  float r = length(gl_PointCoord - 0.5) * 2.0;
  if (r > 1.0) discard;
  color = vec4(r > 0.72 ? vec3(0.03) : vRgb, uAlpha);
}`);

const buffer = (data, target = gl.ARRAY_BUFFER) => { const b = gl.createBuffer(); gl.bindBuffer(target, b); gl.bufferData(target, data, gl.STATIC_DRAW); return b; };
/** A vertex array; parts: [data, floats per vertex], or one array with several attributes in turns. */
const vertices = (parts, instanced = false) => {
  const v = gl.createVertexArray();
  gl.bindVertexArray(v);
  let at = 0;
  for (const [data, ...sizes] of parts) {
    buffer(data);
    const stride = sizes.reduce((a, b) => a + b) * 4;
    let offset = 0;
    for (const size of sizes) {
      gl.enableVertexAttribArray(at); gl.vertexAttribPointer(at, size, gl.FLOAT, false, stride, offset);
      if (instanced) gl.vertexAttribDivisor(at, 1);
      offset += size * 4; at++;
    }
  }
  return v;
};
const rgb = (hex) => [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16) / 255);

const landArray = vertices([[pos, 3], [normal, 3]]);
const trisBuffer = buffer(tris, gl.ELEMENT_ARRAY_BUFFER), wireBuffer = buffer(new Uint32Array(wire), gl.ELEMENT_ARRAY_BUFFER);
const sheets = [], solid = [], lines = [], dots = [], labels = [], caveFloor = [], caveLines = [];
for (const g of S.caves) {                 // teal at the bottom, amber at the top
  const all = g.at.flatMap((c) => c.slice(2, 6)), low = all.reduce((a, b) => Math.min(a, b)), high = all.reduce((a, b) => Math.max(a, b), low + 1);
  const tint = (z) => [0x1a, 0x9a, 0xa0].map((v, k) => (v + ([0xff, 0xb0, 0x20][k] - v) * (z - low) / (high - low)) / 255);
  for (const [x, y, ...z] of g.at) {
    const p = [[0, 0], [1, 0], [1, 1], [0, 1]].map(([a, b], k) => local([x + a * S.step, y + b * S.step, z[k]]));
    const n = [(z[0] + z[3] - z[1] - z[2]) / 2, S.step, (z[0] + z[1] - z[2] - z[3]) / 2];
    for (const k of [0, 1, 2, 0, 2, 3]) caveFloor.push(...p[k], ...n, ...tint(z[k]));
    for (const k of [0, 1, 2, 3]) {
      const q = (k + 1) % 4, up = (v) => [v[0], v[1] + 3, v[2]], side = tint(z[k]).map((v) => v * 0.5);
      caveLines.push(...p[k], ...p[q], ...tint(z[k]).map((v) => v * 0.35), 0.5);
      if (!(z[4] >> k & 1)) continue;                             // a wall of 3 m where the floor ends
      for (const v of [p[k], p[q], up(p[q]), p[k], up(p[q]), up(p[k])]) caveFloor.push(...v, p[k][2] - p[q][2], 0.6, p[q][0] - p[k][0], ...side);
      caveLines.push(...up(p[k]), ...up(p[q]), ...tint(z[k]), 0.8);
    }
  }
}
for (const [x0, y0, x1, y1, z] of S.water)
  for (const [x, y] of [[x0, y0], [x1, y0], [x1, y1], [x0, y0], [x1, y1], [x0, y1]]) sheets.push(...local([x, y, z]));
for (const g of S.shapes) {
  const c = rgb(g.color), edge = c.map((v) => v * 0.35);
  for (const [ring, z0, z1] of g.at) {
    const low = ring.map(([x, y]) => local([x, y, z0])), high = ring.map(([x, y]) => local([x, y, z1]));
    const n = ring.length, m = [0, 2].map((k) => low.reduce((a, p) => a + p[k], 0) / n);
    for (let k = 0; k < n; k++) {
      const q = (k + 1) % n, out = [low[q][2] - low[k][2], 0, low[k][0] - low[q][0]];
      if (out[0] * (low[k][0] - m[0]) + out[2] * (low[k][2] - m[1]) < 0) { out[0] = -out[0]; out[2] = -out[2]; }
      for (const p of [low[k], low[q], high[q], low[k], high[q], high[k]]) solid.push(...p, ...out, ...c);
      for (const p of k > 1 ? [high[0], high[k - 1], high[k]] : []) solid.push(...p, 0, 1, 0, ...c);
      for (const [a, b] of [[low[k], low[q]], [high[k], high[q]], [low[k], high[k]]]) lines.push(...a, ...b, ...edge, 1);
    }
  }
}
for (const g of S.routes) for (let k = 1; k < g.at.length; k++) lines.push(...local(g.at[k - 1]), ...local(g.at[k]), ...rgb(g.color), 3.5);
for (const g of S.points) g.at.forEach((p, k) => {
  dots.push(...local(p), ...rgb(g.color));
  if (g.labels[k]) labels.push([local(p), el("div", "position:fixed;left:0;top:0;pointer-events:none;white-space:nowrap;font-size:12px;"
    + "text-shadow:0 0 3px #000,0 0 3px #000,0 0 3px #000", g.labels[k])]);
});
const sheetArray = vertices([[new Float32Array(sheets), 3]]), caveArray = vertices([[new Float32Array(caveFloor), 3, 3, 3]]), caveLineArray = vertices([[new Float32Array(caveLines), 3, 3, 3, 1]], true);
const solidArray = vertices([[new Float32Array(solid), 3, 3, 3]]);
const lineArray = vertices([[new Float32Array(lines), 3, 3, 3, 1]], true), dotArray = vertices([[new Float32Array(dots), 3, 3]]);

// ---------------------------------------------------------------- camera --
const reach = S.focus ? Math.hypot(S.focus[1][0] - S.focus[0][0], S.focus[1][1] - S.focus[0][1], S.focus[1][2] - S.focus[0][2]) / 200 : 3000;
const cam = { at: [0, 0, 0], yaw: 0.5, pitch: 0.6, dist: Math.max(reach < 15 ? 150 : 60, reach * 2) };
const start = structuredClone(cam);
const FOV = Math.tan(Math.PI / 6);        // half of 60 degrees
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const add = (a, b, f) => [a[0] + b[0] * f, a[1] + b[1] * f, a[2] + b[2] * f];
function look() {
  const cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch), cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw);
  const back = [sy * cp, sp, cy * cp], right = [cy, 0, -sy], up = [-sy * sp, cp, -cy * sp];
  const eye = add(cam.at, back, cam.dist), aspect = canvas.width / canvas.height;
  const near = Math.max(0.3, cam.dist * 0.01), far = 40000 + cam.dist, a = (far + near) / (near - far), b = 2 * far * near / (near - far);
  const m = new Float32Array(16);
  [right.map((v) => v / FOV / aspect), up.map((v) => v / FOV), back.map((v) => v * a), back.map((v) => -v)].forEach((row, r) => {
    for (let k = 0; k < 3; k++) m[k * 4 + r] = row[k];
    m[12 + r] = -dot(row, eye) + (r === 2 ? b : 0);
  });
  return { m, eye, right, up, back, aspect };
}
/** Where a ray first meets the land: the distance along it, or null. */
function hit(from, dir) {
  let best = Infinity;
  for (let n = 0; n < tris.length; n += 3) {
    const a = tris[n] * 3, b = tris[n + 1] * 3, c = tris[n + 2] * 3;
    const ux = pos[b] - pos[a], uy = pos[b + 1] - pos[a + 1], uz = pos[b + 2] - pos[a + 2];
    const vx = pos[c] - pos[a], vy = pos[c + 1] - pos[a + 1], vz = pos[c + 2] - pos[a + 2];
    const px = dir[1] * vz - dir[2] * vy, py = dir[2] * vx - dir[0] * vz, pz = dir[0] * vy - dir[1] * vx;
    const det = ux * px + uy * py + uz * pz;
    if (Math.abs(det) < 1e-9) continue;
    const tx = from[0] - pos[a], ty = from[1] - pos[a + 1], tz = from[2] - pos[a + 2];
    const u = (tx * px + ty * py + tz * pz) / det;
    if (u < 0 || u > 1) continue;
    const qx = ty * uz - tz * uy, qy = tz * ux - tx * uz, qz = tx * uy - ty * ux;
    const v = (dir[0] * qx + dir[1] * qy + dir[2] * qz) / det;
    if (v < 0 || u + v > 1) continue;
    const t = (vx * qx + vy * qy + vz * qz) / det;
    if (t > 0 && t < best) best = t;
  }
  return best < Infinity ? best : null;
}
function under(x, y) {          // the land below the cursor (page pixels), in page metres
  const v = look(), sx = (2 * x / innerWidth - 1) * FOV * v.aspect, sy = (1 - 2 * y / innerHeight) * FOV;
  const dir = [0, 1, 2].map((k) => v.right[k] * sx + v.up[k] * sy - v.back[k]), t = hit(v.eye, dir);
  return t === null ? null : add(v.eye, dir, t);
}
const groundAt = (x, z) => { const t = hit([x, 1e5, z], [0, -1, 0]); return t === null ? null : 1e5 - t; };
function settle() {             // keep the camera over the land
  const e = look().eye, g = groundAt(e[0], e[2]), least = Math.max(2, cam.dist * 0.02);
  if (g !== null && e[1] < g + least) cam.at[1] += g + least - e[1];
}
function goTo(x, z) { cam.at = [x, groundAt(x, z) ?? cam.at[1], z]; settle(); draw(); }

// ---------------------------------------------------------------- panels --
const legend = el("div", PANEL + "top:12px;left:12px;max-width:300px");
el("div", "font-weight:600;font-size:14px", S.title, legend);
const named = [...S.points, ...S.routes, ...S.shapes, ...S.caves].filter((g) => g.name);
for (const g of named) {
  const row = el("div", "display:flex;align-items:center;gap:8px", "", legend);
  el("span", `width:10px;height:${S.routes.includes(g) ? 3 : 10}px;flex:none;border-radius:${S.points.includes(g) ? 5 : 1}px;background:${g.color}`, "", row);
  el("span", "", S.points.includes(g) && g.at.length > 1 ? `${g.name} (${g.at.length})` : g.name, row);
}
let picture = null;
const tick = (text) => {
  const row = el("label", "display:flex;align-items:center;gap:8px;margin-top:4px;cursor:pointer", "", legend);
  const box = el("input", "margin:0;accent-color:#ffb020", "", row);
  box.type = "checkbox"; box.checked = true; box.onchange = () => draw();
  el("span", "", text, row);
  return box;
};
const glass = S.caves.length ? tick("See through the land") : null;
const paint = S.picture ? tick("Map picture on the land") : null;
el("div", "color:#8b97a5;font-size:12px;margin-top:4px", "Drag: turn · right-drag: move · wheel: zoom · double-click: go there · R: back to the start", legend);
const readout = el("div", PANEL + "left:12px;bottom:12px;font-variant-numeric:tabular-nums;display:none");
const MINI = Math.round(Math.min(280, innerWidth * 0.4, innerHeight * 0.4));
const mini = el("canvas", `position:fixed;right:12px;bottom:12px;width:${MINI}px;height:${MINI}px;border:1px solid #2a3038;border-radius:6px;background:#0b0d10;cursor:crosshair`);
const pen = mini.getContext("2d"), back = document.createElement("canvas");
const area = S.area ?? [0, 1].flatMap(() => [S.origin[0], S.origin[1]]).map((v, k) => v + (k > 1 ? Math.max(gi.reduce((a, b) => Math.max(a, b), 0), gj.reduce((a, b) => Math.max(a, b), 0)) * S.step : 0));
const onMini = (p) => [(p[0] - area[0]) / (area[2] - area[0]) * mini.width, (p[1] - area[1]) / (area[3] - area[1]) * mini.height];
const texture = gl.createTexture();
gl.bindTexture(gl.TEXTURE_2D, texture);
gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
if (S.picture) {
  picture = new Image();
  picture.src = "data:image/jpeg;base64," + S.picture;
  await picture.decode();
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, picture);
  gl.generateMipmap(gl.TEXTURE_2D);
  const sharp = gl.getExtension("EXT_texture_filter_anisotropic");       // keeps it clear at flat angles
  if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8);
}
mini.width = mini.height = back.width = back.height = Math.round(MINI * Math.min(devicePixelRatio, 2));
{
  const g = back.getContext("2d");
  if (picture) g.drawImage(picture, 0, 0, back.width, back.height);
  else for (let n = 0; n < tris.length; n += 3) {          // no picture of this map: draw the land itself from above
    const v = [tris[n], tris[n + 1], tris[n + 2]], p = v.map((k) => onMini([S.origin[0] + gi[k] * S.step, S.origin[1] + gj[k] * S.step]));
    const s = Math.min(1, Math.max(0, (gz[v[0]] - S.zrange[0]) / (S.zrange[1] - S.zrange[0]))), a = v[0] * 3;
    const slope = (normal[a] * 0.6 + normal[a + 1] + normal[a + 2] * 0.6) / Math.hypot(normal[a], normal[a + 1], normal[a + 2]);
    g.fillStyle = g.strokeStyle = `hsl(${180 - 151 * s} 45% ${Math.max(4, (18 + 22 * s) * slope)}%)`;
    g.beginPath(); p.forEach(([x, y]) => g.lineTo(x, y)); g.closePath(); g.fill(); g.stroke();
  }
}
function drawMini(v) {
  const k = mini.width / MINI;
  pen.clearRect(0, 0, mini.width, mini.height);
  pen.drawImage(back, 0, 0);
  const mark = (p, r, fill, edge = true) => {
    const [x, y] = onMini(p);
    pen.beginPath(); pen.arc(x, y, r * k, 0, 7); pen.fillStyle = fill; pen.fill();
    if (edge) { pen.lineWidth = k; pen.strokeStyle = "#000"; pen.stroke(); }
  };
  for (const g of S.routes) for (const [wide, style] of [[4, "#000"], [2, g.color]]) {
    pen.beginPath(); g.at.forEach((p) => pen.lineTo(...onMini(p)));
    pen.lineWidth = wide * k; pen.strokeStyle = style; pen.stroke();
  }
  S.shapes.forEach((g) => (g.name || g.at.length === 1) && mark(g.at[0][0][0], 4, g.color));
  for (const g of S.points) for (const p of g.at) mark(p, g.at.length > 50 ? 1.5 : 3, g.color, g.at.length <= 50);
  const [x, y] = onMini(world(cam.at)), [ex, ey] = onMini(world(v.eye)), far = Math.max(14 * k, Math.hypot(x - ex, y - ey));
  const turn = Math.atan2(-v.back[2], -v.back[0]);          // a wedge from the camera towards what it looks at
  const cx = x - Math.cos(turn) * far, cy = y - Math.sin(turn) * far;
  pen.beginPath(); pen.moveTo(cx, cy); pen.arc(cx, cy, far, turn - 0.5, turn + 0.5); pen.closePath();
  pen.fillStyle = "#ffffff38"; pen.fill(); pen.lineWidth = k; pen.strokeStyle = "#ffffffcc"; pen.stroke();
}

// ---------------------------------------------------------------- one frame --
let asked = 0;
const draw = () => { asked ||= requestAnimationFrame(frame); };       // only when something changed
function frame() {
  asked = 0;
  const scale = Math.min(devicePixelRatio, 2), w = Math.round(innerWidth * scale), h = Math.round(innerHeight * scale);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const v = look();
  gl.viewport(0, 0, w, h);
  gl.clearColor(0.043, 0.051, 0.063, 1);
  gl.depthMask(true);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
  const use = (prog, array, alpha) => {
    gl.useProgram(prog.p); gl.bindVertexArray(array);
    gl.uniformMatrix4fv(prog.u("uView"), false, v.m); gl.uniform1f(prog.u("uAlpha"), alpha); gl.uniform2f(prog.u("uScreen"), w / scale, h / scale);
  };
  const see = !!glass?.checked;
  if (S.caves.length) {
    use(SOLID, caveArray, 1);
    gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 1); gl.drawArrays(gl.TRIANGLES, 0, caveFloor.length / 9); gl.disable(gl.POLYGON_OFFSET_FILL);
    use(LINE, caveLineArray, 0.6); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, caveLines.length / 10);
    if (see) gl.clear(gl.DEPTH_BUFFER_BIT);      // the land goes over the cave like glass
  }
  use(LAND, landArray, see ? 0.22 : 1);
  gl.uniform2f(LAND.u("uHeights"), (S.zrange[0] - mid[2]) / 100, (S.zrange[1] - mid[2]) / 100);
  gl.uniform4f(LAND.u("uArea"), (area[0] - mid[0]) / 100, (area[1] - mid[1]) / 100, (area[2] - area[0]) / 100, (area[3] - area[1]) / 100);
  gl.uniform1i(LAND.u("uPicture"), paint?.checked ? 1 : 0);
  gl.uniform1i(LAND.u("uWire"), 0);
  gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1, 1);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, trisBuffer);
  if (see) {                                     // its nearest side only, so hills behind hills don't add up
    gl.colorMask(false, false, false, false); gl.drawElements(gl.TRIANGLES, tris.length, gl.UNSIGNED_INT, 0); gl.colorMask(true, true, true, true);
  }
  gl.drawElements(gl.TRIANGLES, tris.length, gl.UNSIGNED_INT, 0);
  gl.disable(gl.POLYGON_OFFSET_FILL);
  use(SOLID, solidArray, 1); gl.drawArrays(gl.TRIANGLES, 0, solid.length / 9);
  gl.depthMask(false);
  use(LAND, landArray, see ? 0.12 : 0.3); gl.uniform1i(LAND.u("uWire"), 1);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, wireBuffer); gl.drawElements(gl.LINES, wire.length, gl.UNSIGNED_INT, 0);
  use(WATER, sheetArray, 0.85); gl.drawArrays(gl.TRIANGLES, 0, sheets.length / 3);
  for (const hidden of [true, false]) {        // faint where the land is in front, then in full where it isn't
    hidden ? gl.disable(gl.DEPTH_TEST) : gl.enable(gl.DEPTH_TEST);
    use(LINE, lineArray, hidden ? (see ? 0.9 : 0.15) : 1); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, lines.length / 10);
    use(DOT, dotArray, hidden ? (see ? 0.9 : 0.28) : 1); gl.uniform1f(DOT.u("uSize"), 12 * scale); gl.drawArrays(gl.POINTS, 0, dots.length / 6);
  }
  for (const [p, div] of labels) {
    const clip = [0, 1, 3].map((r) => v.m[r] * p[0] + v.m[4 + r] * p[1] + v.m[8 + r] * p[2] + v.m[12 + r]);
    div.style.display = clip[2] > 0 ? "" : "none";
    div.style.transform = `translate(${(clip[0] / clip[2] + 1) / 2 * innerWidth + 10}px,${(1 - clip[1] / clip[2]) / 2 * innerHeight - 9}px)`;
  }
  drawMini(v);
}

// ---------------------------------------------------------------- mouse and keys --
let drag = null, pointer = null;
canvas.onpointerdown = (e) => { drag = { x: e.clientX, y: e.clientY, move: e.button !== 0 || e.shiftKey }; canvas.setPointerCapture(e.pointerId); };
canvas.onpointerup = canvas.onpointercancel = () => { if (drag?.move) { settle(); draw(); } drag = null; };
canvas.onpointermove = (e) => {
  if (!drag) {                               // what is under the cursor, looked up once per frame at most
    pointer ??= requestAnimationFrame(() => {
      const p = under(pointerAt[0], pointerAt[1]);
      pointer = null;
      readout.style.display = p ? "" : "none";
      if (!p) return;
      const [x, y, z] = world(p), at = (v, k) => ((v - area[k]) / (area[k + 2] - area[k]) * 100).toFixed(1);
      readout.textContent = `${S.area ? `lat ${at(y, 1)}, lon ${at(x, 0)}   ·   ` : ""}x ${x.toFixed(0)}, y ${y.toFixed(0)}, z ${z.toFixed(0)}`;
    });
    pointerAt = [e.clientX, e.clientY];
    return;
  }
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  drag.x = e.clientX; drag.y = e.clientY;
  if (drag.move) {
    const f = 2 * FOV * cam.dist / innerHeight, s = Math.sin(cam.yaw), c = Math.cos(cam.yaw);
    cam.at[0] -= (dx * c + dy * s) * f; cam.at[2] -= (-dx * s + dy * c) * f;
  } else {
    cam.yaw -= dx * 0.005;
    cam.pitch = Math.min(1.55, Math.max(0.03, cam.pitch + dy * 0.005));
  }
  draw();
};
let pointerAt = [0, 0];
canvas.oncontextmenu = (e) => e.preventDefault();
canvas.onwheel = (e) => { e.preventDefault(); cam.dist = Math.min(25000, Math.max(5, cam.dist * Math.exp(e.deltaY * 0.0012))); settle(); draw(); };
canvas.ondblclick = (e) => { const p = under(e.clientX, e.clientY); if (p) { cam.at = p; cam.dist = Math.max(30, cam.dist * 0.5); settle(); draw(); } };
mini.onclick = (e) => {
  const r = mini.getBoundingClientRect(), f = (v, k) => area[k] + v * (area[k + 2] - area[k]);
  goTo(...local([f((e.clientX - r.left) / r.width, 0), f((e.clientY - r.top) / r.height, 1), 0]).filter((_v, k) => k !== 1));
};
addEventListener("keydown", (e) => { if (e.key.toLowerCase() === "r" && !e.ctrlKey && !e.metaKey) { Object.assign(cam, structuredClone(start)); draw(); } });
addEventListener("resize", draw);
if (!S.focus) goTo(0, 0);
frame();
document.body.dataset.ready = "1";
window.terrainView = { cam, draw, goTo, local };        // for the console
})();
