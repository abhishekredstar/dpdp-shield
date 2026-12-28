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
}
useSample("support");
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

function render(text, data) {
  // Python counts code points, JavaScript counts UTF-16 units. Emoji differ.
  const chars = Array.from(text);
  const original = [];
  let pos = 0;
  for (const f of data.findings) {
    original.push(chars.slice(pos, f.start).join(""), el("mark", chars.slice(f.start, f.end).join("")));
    pos = f.end;
  }
  show("original", ...original, chars.slice(pos).join(""));

  let i = 0;
  show("masked", ...data.masked.split(/(\[[A-Z_]+_MASKED\])/).map((part, n) => {
    if (n % 2 === 0) return part;
    const bar = el("span", part, "bar-mask");
    bar.style.setProperty("--i", i++);
    return bar;
  }));

  $("why").hidden = false;
  $("reasons").replaceChildren(...(data.findings.length ? data.findings.map((f) => {
    const li = document.createElement("li");
    li.append(el("b", NAMES[f.type]), el("span", f.reason));
    return li;
  }) : [el("li", "No personal data found.")]));

  if (data.findings.length) {
    masked += data.findings.length;
    sessionStorage.setItem("dpdp_masked", masked);
    $("counter").textContent = masked;
    $("counter").classList.remove("bump");
    void $("counter").offsetWidth; // restart the animation
    $("counter").classList.add("bump");
  }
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
  button.disabled = true;
  button.textContent = "Masking and sending…";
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
    render(text, (await lines.next()).value);
    masking = false;
    document.querySelector(".compare").scrollIntoView({ block: "nearest" });
    button.textContent = "Waiting for Gemini…";
    $("reply").textContent = "Gemini is reading the masked version…";
    $("reply").classList.add("empty", "waiting");
    const { reply, error } = (await lines.next()).value;
    show("reply", reply || error);
  } catch (error) {
    if (!masking) show("reply", "The connection dropped before Gemini replied. Send again.");
    else $("form-error").textContent = error instanceof TypeError || error instanceof SyntaxError
      ? "Could not reach the server. Check your connection and try again." : error.message;
    $("form-error").hidden = !masking;
  } finally {
    $("reply").classList.remove("waiting");
    button.disabled = false;
    button.textContent = label;
  }
};

$("erase").onclick = async () => {
  const box = $("erased");
  $("erase").disabled = true;
  try {
    const response = await fetch(`/users/${userId}`, { method: "DELETE" });
    if (!response.ok) throw new Error();
    const { rows_deleted: n, rows_remaining: left } = await response.json();
    box.className = "done";
    box.textContent = n
      ? `Erased ${n} ${n === 1 ? "record" : "records"}. ${left} remain for your ID.`
      : "Nothing to erase. No records are stored for your ID.";
  } catch {
    box.className = "error";
    box.textContent = "Erasure failed, so your records may still be stored. Please try again.";
  }
  box.hidden = false;
  $("erase").disabled = false;
};
