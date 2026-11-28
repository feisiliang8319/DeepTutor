// Keep local synthesis below the proxy budget and preserve every character.
// Array.from avoids cutting a Unicode surrogate pair in the middle.
export function splitSpeechText(text: string): string[] {
  const chars = Array.from(text);
  const chunks: string[] = [];
  const limit = 240;
  let start = 0;
  while (start < chars.length) {
    let end = Math.min(start + limit, chars.length);
    if (end < chars.length) {
      const floor = start + Math.floor(limit / 2);
      let boundary = -1;
      for (let i = end - 1; i >= floor; i--) {
        if (/[。！？.!?\n]/u.test(chars[i])) { boundary = i + 1; break; }
      }
      if (boundary < 0) {
        for (let i = end - 1; i >= floor; i--) {
          if (/\s/u.test(chars[i])) { boundary = i + 1; break; }
        }
      }
      if (boundary > start) end = boundary;
    }
    chunks.push(chars.slice(start, end).join(""));
    start = end;
  }
  return chunks;
}
