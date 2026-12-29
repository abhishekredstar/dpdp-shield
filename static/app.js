const $ = (id) => document.getElementById(id);

// Fake identifiers. The Aadhaar is a UIDAI sandbox number and the card is a standard test number.
const SAMPLES = {
  support: ["support", "Hi, mera refund 5 din se pending hai. Aadhaar 9999 4105 7058, PAN ABCPE1234F, paise rahul.demo@okaxis pe bhej do please. Kab tak aayega?"],
  "KYC-help": ["KYC-help", "KYC reject ho gaya. PAN bnzpm2501f, a/c no 50100234567891, mobile +91 98765 43210, email priya.demo@example.com. Ab kya karu?"],
  general: ["payments", "Hi, my name is Asha Rao, DOB 14/08/1998. My card 4111 1111 1111 1111 was declined and I can't log in, password is Asha@1234. Passport M1234567. Please help!"],
  clean: ["support", "Bhai app me login nahi ho raha, OTP aata hi nahi. Kya karu?"],
};

const newId = () => "u_" + Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
const userId = localStorage.getItem("dpdp_user") || newId();
localStorage.setItem("dpdp_user", userId);
$("user").textContent = userId;

let masked = Number(sessionStorage.getItem("dpdp_masked")) || 0;
$("counter").textContent = masked;

function useSample(key) {
  [$("purpose").value, $("message").value] = SAMPLES[key];
  onType();
}
// Buttons are wired up here. The first sample loads at the end of the file.
document.querySelectorAll("[data-sample]").forEach((b) => (b.onclick = () => useSample(b.dataset.sample)));

function el(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function show(id, ...nodes) {
  $(id).classList.remove("empty");
  $(id).replaceChildren(...nodes);
}

const calm = matchMedia("(prefers-reduced-motion: reduce)");
const wait = (ms) => new Promise((done) => setTimeout(done, calm.matches ? 0 : ms));

// Text with each finding wrapped in a <mark>.
// Python counts code points, JavaScript counts UTF-16 units. Emoji differ.
function highlight(text, findings) {
  const chars = Array.from(text);
  const nodes = [];
  let pos = 0;
  for (const f of findings) {
    nodes.push(chars.slice(pos, f.start).join(""), el("mark", chars.slice(f.start, f.end).join("")));
    pos = f.end;
  }
  return [...nodes, chars.slice(pos).join("")];
}

/* Live detection: a copy of the text sits behind the transparent textarea and carries the marks. */
let live = { text: "", findings: [] };
let liveTimer;

// Keep the marks that the latest edit did not touch, so they don't flicker between checks.
function carryOver(before, after, findings) {
  const a = Array.from(before), b = Array.from(after);
  const most = Math.min(a.length, b.length);
  let head = 0, tail = 0;
  while (head < most && a[head] === b[head]) head++;
  while (tail < most - head && a[a.length - 1 - tail] === b[b.length - 1 - tail]) tail++;
  const shift = b.length - a.length;
  return findings.flatMap((f) => {
    if (f.end <= head) return [f];
    if (f.start >= a.length - tail) return [{ ...f, start: f.start + shift, end: f.end + shift }];
    return [];
  });
}

function drawLive(text, findings) {
  live = { text, findings };
  $("backdrop").replaceChildren(...highlight(text, findings), "\n");
  alignBackdrop();
}

function alignBackdrop() {
  $("backdrop").style.width = `${$("message").clientWidth}px`; // leaves room for a scrollbar
  $("backdrop").style.height = `${$("message").clientHeight}px`;
  $("backdrop").scrollTop = $("message").scrollTop;
}

function onType() {
  const text = $("message").value;
  drawLive(text, carryOver(live.text, text, live.findings));
  clearTimeout(liveTimer);
  if (!text) $("live").textContent = "Personal details light up as you type.";
  else liveTimer = setTimeout(() => checkLive(text), 300);
}

async function checkLive(text) {
  let note;
  let findings = [];
  try {
    const response = await fetch("/mask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text }),
    });
    if (!response.ok) throw new Error();
    ({ findings } = await response.json());
    const names = [...new Set(findings.map((f) => NAMES[f.type]))];
    note = names.length ? `Spotted: ${names.join(", ")}` : "Nothing personal spotted so far.";
  } catch {
    note = "Live check is unavailable. Your message is still checked when you send it.";
  }
  if ($("message").value !== text) return; // a newer edit has its own check
  drawLive(text, findings);
  $("live").textContent = note;
}

$("message").addEventListener("input", onType);
$("message").addEventListener("scroll", alignBackdrop);
new ResizeObserver(alignBackdrop).observe($("message"));

/* The Checkpoint: You, Shield, Gemini. */
function moveTo(stop, status) {
  $("rail").dataset.at = stop;
  $("status").textContent = status;
}

function maskedNodes(masked) {
  return masked.split(/(\[[A-Z_]+_MASKED\])/).map((part, n) => (n % 2 ? el("span", part, "bar-mask") : part));
}

async function inspect(text, data) {
  const { findings } = data;
  const paper = $("paper-masked");
  const count = `${findings.length} ${findings.length === 1 ? "detail" : "details"}`;
  $("stamp").hidden = $("why").hidden = true;
  $("reply").classList.add("empty");
  $("reply").textContent = "Gemini answers using only the masked version.";
  show("original", ...highlight(text, findings));

  if (!calm.matches) {
    // The copy is inspected on top of the original, then slides to its own place.
    $("checkpoint").setAttribute("aria-busy", "true");
    $("masked-title").textContent = "Copy under inspection";
    show("masked", ...highlight(text, findings));
    const from = $("paper-original").getBoundingClientRect();
    const to = paper.getBoundingClientRect();
    paper.style.transform = `translate(${from.left - to.left}px, ${from.top - to.top}px)`;
    paper.className = "card inspecting";
    $("checkpoint").scrollIntoView({ block: "start", behavior: "smooth" });
    moveTo("shield", "Checking for personal data…");
    const marks = [...$("masked").querySelectorAll("mark")];
    marks.forEach((m, i) => m.style.setProperty("--d", `${350 + (i / marks.length) * 400}ms`));
    await wait(900);
    const gap = Math.min(130, 650 / marks.length);
    for (const [i, m] of marks.entries()) {
      m.replaceWith(el("span", `[${findings[i].type}_MASKED]`, "bar-mask slam"));
      await wait(gap);
    }
    await wait(150);
    paper.className = "card leaving";
    paper.style.transform = "";
  }

  // The final text always comes from the server's masked version.
  show("masked", ...maskedNodes(data.masked));
  $("masked-title").textContent = "What Gemini received";
  moveTo("gemini", `${findings.length ? `${count} blacked out.` : "Nothing to black out."} Waiting for Gemini…`);
  await wait(450);
  paper.className = "card";
  $("stamp").textContent = findings.length ? `${findings.length} redacted` : "Nothing found";
  $("stamp").hidden = false;
  $("checkpoint").removeAttribute("aria-busy");

  $("why").hidden = false;
  $("reasons").replaceChildren(...(findings.length ? findings.map((f) => {
    const li = document.createElement("li");
    li.append(el("b", NAMES[f.type]), el("span", f.reason));
    return li;
  }) : [el("li", "No personal data found.")]));

  if (findings.length) {
    masked += findings.length;
    sessionStorage.setItem("dpdp_masked", masked);
    $("counter").textContent = masked;
    $("counter").classList.remove("bump");
    void $("counter").offsetWidth; // restart the animation
    $("counter").classList.add("bump");
  }
}

// The whole reply is in the page at once, so screen readers get it in one piece. Words fade in one by one.
function typeOut(text) {
  const words = text.split(/(?<=\s)/);
  const gap = Math.min(35, 1500 / words.length);
  show("reply", ...words.map((word, i) => {
    const span = el("span", word, "typed");
    span.style.setProperty("--d", `${i * gap}ms`);
    return span;
  }));
}

async function* readLines(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n");
    buffer = parts.pop();
    for (const part of parts) yield JSON.parse(part);
  }
}

$("form").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("message").value;
  const button = $("send");
  const label = button.textContent;
  let masking = true;
  button.disabled = $("erase").disabled = true;
  button.textContent = "Masking…";
  $("form-error").hidden = $("erased").hidden = true;
  try {
    const response = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, purpose: $("purpose").value, consent: true, user_id: userId, stream: true }),
    });
    if (!response.ok) {
      const { detail } = await response.json();
      throw new Error(typeof detail === "string" ? detail : "That message could not be processed.");
    }
    // Two lines of JSON: the masked result at once, then Gemini's reply.
    const lines = readLines(response);
    const first = (await lines.next()).value;
    masking = false;
    button.textContent = "Sending the masked copy…";
    const second = lines.next(); // Gemini works while the animation plays
    second.catch(() => {}); // handled at the await below
    await inspect(text, first);
    button.textContent = "Waiting for Gemini…";
    $("reply").textContent = "Gemini is reading the masked version…";
    $("reply").classList.add("empty", "waiting");
    const { reply, error } = (await second).value;
    if (reply) {
      moveTo("you", first.findings.length ? "Reply received. Gemini never saw the blacked-out details." : "Reply received.");
      typeOut(reply);
    } else {
      moveTo("gemini", "The masked copy was ready, but no reply came back.");
      show("reply", error);
    }
  } catch (error) {
    if (!masking) {
      moveTo("gemini", "The connection dropped.");
      show("reply", "The connection dropped before Gemini replied. Send again.");
    } else $("form-error").textContent = error instanceof TypeError || error instanceof SyntaxError
      ? "Could not reach the server. Check your connection and try again." : error.message;
    $("form-error").hidden = !masking;
  } finally {
    $("reply").classList.remove("waiting");
    button.disabled = $("erase").disabled = false;
    button.textContent = label;
  }
};

/* Erase: the shredder runs only after the server confirms the deletion. */
async function shred() {
  if (calm.matches) return;
  $("strips").replaceChildren(...Array.from({ length: 14 }, (_, i) => {
    const strip = document.createElement("i");
    strip.style.setProperty("--turn", `${((i * 37) % 50) - 25}deg`);
    strip.style.setProperty("--d", `${(i * 53) % 260}ms`);
    return strip;
  }));
  $("shredder").hidden = false;
  $("shredder").scrollIntoView({ block: "nearest", behavior: "smooth" });
  await wait(1900);
  $("shredder").hidden = true;
}

function clearPapers() {
  for (const [id, text] of Object.entries(BLANK)) {
    $(id).textContent = text;
    $(id).classList.add("empty");
  }
  $("why").hidden = $("stamp").hidden = true;
  moveTo("you", "Send a message to see it go through the checkpoint.");
}
const BLANK = Object.fromEntries(["original", "masked", "reply"].map((id) => [id, $(id).textContent]));

$("erase").onclick = async () => {
  const box = $("erased");
  box.hidden = true;
  $("erase").disabled = $("send").disabled = true;
  try {
    const response = await fetch(`/users/${userId}`, { method: "DELETE" });
    if (!response.ok) throw new Error();
    const { rows_deleted: n, rows_remaining: left } = await response.json();
    if (n) {
      await shred();
      clearPapers();
    }
    box.className = "done";
    box.textContent = n
      ? `Erased ${n} ${n === 1 ? "record" : "records"}. ${left} remain for your ID.`
      : "Nothing to erase. No records are stored for your ID.";
  } catch {
    box.className = "error";
    box.textContent = "Erasure failed, so your records may still be stored. Please try again.";
  }
  box.hidden = false;
  $("erase").disabled = $("send").disabled = false;
};

useSample("support");
