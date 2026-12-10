/**
 * Drives the download button from a rendered share page in a stub DOM.
 *
 * Covers every outcome: a JPEG and a PNG keep their extension, an unknown
 * content type is saved without one, and when the fetch fails the fallback
 * still saves the photo that was on screen when the button was clicked.
 */
import vm from "node:vm";
import { readFileSync } from "node:fs";

const page = readFileSync(process.argv[2], "utf8");
const scripts = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(
  (match) => match[1]
);

function makeClassList() {
  const names = new Set();
  return {
    add(name) {
      names.add(name);
    },
    remove(name) {
      names.delete(name);
    },
    toggle(name, on) {
      if (on) names.add(name);
      else names.delete(name);
    },
    contains(name) {
      return names.has(name);
    },
  };
}

function makeElement(id) {
  return {
    id,
    src: "",
    alt: "",
    innerHTML: "",
    textContent: "",
    hidden: false,
    style: {},
    dataset: {},
    classList: makeClassList(),
    listeners: {},
    addEventListener(type, handler) {
      (this.listeners[type] ||= []).push(handler);
    },
    setAttribute() {},
    removeAttribute() {},
    focus() {},
    querySelector: () => null,
    querySelectorAll: () => [],
    appendChild() {},
    removeChild() {},
    parentNode: { querySelector: () => null },
  };
}

const elements = new Map();
const downloads = [];

const document = {
  documentElement: makeElement("html"),
  activeElement: null,
  body: { style: {}, appendChild() {}, removeChild() {} },
  addEventListener() {},
  getElementById(id) {
    // Only the expiry span is optional in the page.
    if (id === "expiry") return null;
    if (!elements.has(id)) elements.set(id, makeElement(id));
    return elements.get(id);
  },
  querySelectorAll: () => [],
  createElement(tag) {
    const link = makeElement(tag);
    link.click = () => downloads.push({ href: link.href, name: link.download });
    return link;
  },
};

let rejectPending = null;
const fetchCalls = [];
const queued = [];
const createdBlobs = [];
const revoked = [];
const timers = [];

const sandbox = {
  document,
  window: {
    matchMedia: () => ({
      matches: false,
      addEventListener() {},
      addListener() {},
    }),
    innerHeight: 800,
  },
  localStorage: { getItem: () => null, setItem() {} },
  URL: {
    createObjectURL(blob) {
      const url = `blob:test-${createdBlobs.length + 1}`;
      createdBlobs.push({ url, type: blob.type });
      return url;
    },
    revokeObjectURL(url) {
      revoked.push(url);
    },
  },
  fetch(url) {
    fetchCalls.push(url);
    const response = queued.shift();
    if (!response) return Promise.reject(new Error(`unexpected fetch(${url})`));
    if (response.reject) {
      return new Promise((_, reject) => {
        rejectPending = reject;
      });
    }
    const blob = { type: response.type };
    return Promise.resolve({
      ok: true,
      status: 200,
      blob: () => Promise.resolve(blob),
    });
  },
  setTimeout(callback, delay) {
    timers.push({ callback, delay });
    return timers.length;
  },
  console,
};

vm.createContext(sandbox);
for (const script of scripts) vm.runInContext(script, sandbox);

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const problems = [];

function check(label, condition, detail) {
  if (!condition) problems.push(`${label}: ${detail}`);
}

const grid = document.getElementById("grid");
const download = document.getElementById("lbDownload");
const next = document.getElementById("lbNext");
const image = document.getElementById("lbImage");

function openSlide(index) {
  grid.listeners.click[0]({
    target: { closest: () => ({ dataset: { index: String(index) } }) },
  });
  return image.src;
}

async function expectSaved({ label, index, type, name }) {
  queued.push({ type });
  const clickedSrc = openSlide(index);
  download.listeners.click[0]();
  await tick();
  await tick();

  const saved = downloads[downloads.length - 1];
  const blob = createdBlobs[createdBlobs.length - 1];
  const timer = timers[timers.length - 1];

  check(`${label}: fetch url`, fetchCalls.at(-1) === clickedSrc, clickedSrc);
  check(`${label}: filename`, saved?.name === name, saved?.name);
  check(`${label}: saved blob url`, saved?.href === blob?.url, saved?.href);
  check(`${label}: blob type`, blob?.type === type, blob?.type);
  check(`${label}: revoke delay`, timer?.delay === 10000, timer?.delay);
  check(
    `${label}: not revoked before the timer`,
    !revoked.includes(blob?.url),
    blob?.url
  );
  timer?.callback();
  check(`${label}: revoked`, revoked.includes(blob?.url), blob?.url);
}

await expectSaved({
  label: "jpeg",
  index: 0,
  type: "image/jpeg",
  name: "Trip_to_Goa_1.jpg",
});
await expectSaved({
  label: "png",
  index: 1,
  type: "image/png",
  name: "Trip_to_Goa_2.png",
});
await expectSaved({
  label: "unknown type",
  index: 0,
  type: "application/octet-stream",
  name: "Trip_to_Goa_1",
});

// The deferred rejection: the viewer moves on before the request settles.
queued.push({ reject: true });
const clickedSrc = openSlide(0);
const blobsBefore = createdBlobs.length;
const timersBefore = timers.length;
download.listeners.click[0]();
next.listeners.click[0]();

check("fallback: slide changed", image.src !== clickedSrc, image.src);
check("fallback: fetch url", fetchCalls.at(-1) === clickedSrc, clickedSrc);
check("fallback: fetch still pending", rejectPending !== null, "not pending");

rejectPending(new Error("offline"));
await tick();
await tick();

const saved = downloads[downloads.length - 1];
check("fallback: filename", saved?.name === "Trip_to_Goa_1", saved?.name);
check("fallback: saved the clicked photo", saved?.href === clickedSrc, saved?.href);
check(
  "fallback: no blob url created",
  createdBlobs.length === blobsBefore,
  `${createdBlobs.length} created`
);
check(
  "fallback: no revocation scheduled",
  timers.length === timersBefore,
  `${timers.length} timers`
);

console.log(
  JSON.stringify(
    {
      fetchCalls,
      downloads,
      createdBlobs,
      revoked,
      timerDelays: timers.map((timer) => timer.delay),
      problems,
    },
    null,
    2
  )
);
process.exit(problems.length ? 1 : 0);
