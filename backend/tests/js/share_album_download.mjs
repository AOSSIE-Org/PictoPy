/**
 * Drives the download button from a rendered share page in a stub DOM.
 *
 * Regression: the fallback path used to read `lbImage.src` after the fetch had
 * settled, so switching slides while the request was in flight saved the next
 * photo under the previous photo's filename.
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

let rejectFetch = null;
const fetchCalls = [];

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
  URL: { createObjectURL: () => "blob:test", revokeObjectURL() {} },
  fetch(url) {
    fetchCalls.push(url);
    return new Promise((_, reject) => {
      rejectFetch = reject;
    });
  },
  setTimeout,
  console,
};

vm.createContext(sandbox);
for (const script of scripts) vm.runInContext(script, sandbox);

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const problems = [];

const grid = document.getElementById("grid");
const download = document.getElementById("lbDownload");
const next = document.getElementById("lbNext");
const image = document.getElementById("lbImage");

// Open the first photo in the lightbox.
grid.listeners.click[0]({
  target: { closest: () => ({ dataset: { index: "0" } }) },
});
const clickedSrc = image.src;

// Start a download, then move to the second photo before the request settles.
download.listeners.click[0]();
next.listeners.click[0]();
const afterSwitchSrc = image.src;

if (afterSwitchSrc === clickedSrc) problems.push("the slide never changed");
if (fetchCalls[0] !== clickedSrc) {
  problems.push(`fetch(${fetchCalls[0]}) should be ${clickedSrc}`);
}

if (rejectFetch) rejectFetch(new Error("offline"));
await tick();
await tick();

const saved = downloads[0];
if (!saved) {
  problems.push("nothing was saved");
} else {
  if (saved.href !== clickedSrc) {
    problems.push(`saved ${saved.href}, expected ${clickedSrc}`);
  }
  if (saved.name !== "Trip_to_Goa_1") {
    problems.push(`saved as ${saved.name}, expected Trip_to_Goa_1`);
  }
}

console.log(
  JSON.stringify(
    { clickedSrc, afterSwitchSrc, fetchCalls, downloads, problems },
    null,
    2
  )
);
process.exit(problems.length ? 1 : 0);
