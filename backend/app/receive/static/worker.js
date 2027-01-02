"use strict";

// Hashing and encryption for upload.html. Browsers only offer their own over
// HTTPS, and doing it here keeps the page responsive.
importScripts("noble.js");

const NONCE_BYTES = 12;
const TAG_BYTES = 16;

const encode = (text) => new TextEncoder().encode(text);

/** The counterpart of receive_seal_open() on the computer. */
function seal(key, content, label) {
  const sealed = new Uint8Array(NONCE_BYTES + content.length + TAG_BYTES);
  const nonce = crypto.getRandomValues(sealed.subarray(0, NONCE_BYTES));
  noble.chacha20poly1305(key, nonce, encode(label)).encrypt(content, sealed.subarray(NONCE_BYTES));
  return sealed;
}

const JOBS = {
  hash: ({ content }) => noble.sha256(content),

  /** A ticket that says who asks and is good for this request only, and the body that goes with it. */
  seal({ key, phone, request, body }) {
    const ticket = Array.from(seal(key, encode(phone), request), (byte) => byte.toString(16).padStart(2, "0")).join("");
    const content = typeof body === "string" ? encode(body) : body;
    return { ticket, sealed: content.length ? seal(key, content, ticket) : null };
  },
};

onmessage = ({ data: { id, job, details } }) => {
  const result = JOBS[job](details);
  postMessage({ id, result }, result.sealed ? [result.sealed.buffer] : []);
};
