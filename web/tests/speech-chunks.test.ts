import assert from "node:assert/strict";
import test from "node:test";
import {splitSpeechText} from "../components/teaching/speech-chunks";

test("long English, Chinese and emoji retain all input within synthesis budget", () => {
  for (const text of ["An inherited trait is passed down through families. ".repeat(100), "遗传与环境共同影响生物的性状。后天技能需要学习！".repeat(100), "😀".repeat(700), "x".repeat(701)]) {
    const chunks = splitSpeechText(text);
    assert.equal(chunks.join(""), text);
    assert.ok(chunks.length > 1);
    assert.ok(chunks.every(c => Array.from(c).length > 0 && Array.from(c).length <= 240));
    assert.ok(chunks.every(c => !/[\uD800-\uDBFF]$|^[\uDC00-\uDFFF]/u.test(c)));
  }
});
test("prefer sentence boundaries, then words, and handle empty and short text", () => {
  const sentence = "This is a complete sentence. ";
  const chunks = splitSpeechText(sentence.repeat(30));
  assert.ok(chunks.slice(0,-1).every(c => c.trimEnd().endsWith(".")));
  assert.deepEqual(splitSpeechText(""), []);
  assert.deepEqual(splitSpeechText("Hello!"), ["Hello!"]);
});
