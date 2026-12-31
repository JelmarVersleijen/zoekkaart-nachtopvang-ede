// The long arrays in data.js (grid cells, streets and outlines) are compressed. This unpacks them. The Python code that
// packs them is in outputs.py.
"use strict";

async function unpack(DATA) {
  const text = atob(DATA.arrays.gzip);
  const packed = new Uint8Array(text.length);
  for (let i = 0; i < text.length; i++) packed[i] = text.charCodeAt(i);
  const stream = new Blob([packed]).stream().pipeThrough(new DecompressionStream("gzip"));
  const source = new Uint8Array(await new Response(stream).arrayBuffer());

  let position = 0;
  for (const [name, type, count] of DATA.arrays.contents) {
    const TypedArray = globalThis[type];
    const width = TypedArray.BYTES_PER_ELEMENT;
    // First all lowest bytes, then all bytes above those, and so on
    const bytes = new Uint8Array(count * width);
    for (let b = 0; b < width; b++) {
      for (let i = 0; i < count; i++) bytes[i * width + b] = source[position++];
    }
    const [group, column] = name.split(".");
    DATA[group][column] = new TypedArray(bytes.buffer);
  }
  DATA.cells.green_ha = Float32Array.from(DATA.cells.green_ha, (tenths) => tenths / 10);
  delete DATA.arrays;
}
