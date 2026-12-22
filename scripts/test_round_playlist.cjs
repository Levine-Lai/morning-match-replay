const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const contentScript = readFileSync(path.join(__dirname, "../browser-extension/round-playlist.js"), "utf8");
const queue = Array.from({ length: 10 }, (_, index) => [120000584100 + index, 970650400 + index, 310]);

function makeUrl(index) {
  const [match, clip] = queue[index];
  const url = new URL(`https://www.miguvideo.com/p/live/${match}?cid=${clip}`);
  url.hash = new URLSearchParams({
    morningRound: queue.map(item => item.join(".")).join(","),
    position: String(index),
  });
  return url;
}

function playerPage(url) {
  const listeners = new Map();
  const changes = [];
  const dataset = {};
  let progress;
  const document = {
    documentElement: { dataset },
    addEventListener: (type, handler) => listeners.set(type, handler),
    querySelector: () => ({ prepend: element => { progress = element; } }),
    getElementById: () => progress,
    createElement: () => ({ setAttribute() {} }),
  };

  class Video {
    constructor(duration, inPlayer) {
      this.duration = duration;
      this.inPlayer = inPlayer;
      this.dataset = {};
      this.ended = false;
    }
    closest() { return this.inPlayer; }
    hasAttribute() { return Object.hasOwn(this.dataset, "roundPlaying"); }
  }

  vm.runInNewContext(contentScript, {
    document, URL, URLSearchParams, HTMLVideoElement: Video,
    location: { href: url.href, replace: address => changes.push(address) },
  });

  function play(duration, inPlayer = true) {
    const target = new Video(duration, inPlayer);
    listeners.get("playing")?.({ target });
    return () => {
      target.ended = true;
      let intercepted = false;
      listeners.get("ended")?.({ target, stopImmediatePropagation() { intercepted = true; } });
      return intercepted;
    };
  }

  return { dataset, changes, play, progress: () => progress?.textContent };
}

test("each selected clip advances once, through all ten matches", () => {
  for (let index = 0; index < queue.length; index++) {
    const page = playerPage(makeUrl(index));
    assert.equal(page.dataset.miguRound, "1");
    assert.equal(page.play(15)(), false, "ordinary ads are left to the provider");
    assert.equal(page.play(310, false)(), false, "other players do not affect the queue");
    const end = page.play(310);
    assert.equal(page.progress(), `整轮集锦 ${index + 1} / 10`);
    assert.equal(end(), true);
    assert.equal(end(), false);
    if (index < queue.length - 1) {
      assert.deepEqual(page.changes.map(url => url.href), [makeUrl(index + 1).href]);
    } else {
      assert.equal(page.changes.length, 0);
      assert.equal(page.progress(), "整轮集锦已播完");
    }
  }
});

test("a normal Migu link and a different clip do not start a queue", () => {
  const normal = makeUrl(0);
  normal.hash = "";
  const wrongClip = makeUrl(0);
  wrongClip.searchParams.set("cid", "1");
  for (const address of [normal, wrongClip]) {
    const page = playerPage(address);
    assert.equal(page.dataset.miguRound, undefined);
    assert.equal(page.play(310)(), false);
    assert.deepEqual(page.changes, []);
  }
});
