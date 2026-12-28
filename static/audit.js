const $ = (id) => document.getElementById(id);
const you = (localStorage.getItem("dpdp_user") || "").slice(0, 6) + "…";

function el(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

async function refresh() {
  if (document.hidden) return;
  try {
    const response = await fetch("/audit/data");
    if (!response.ok) throw new Error();
    const data = await response.json();
    const seen = Object.keys(NAMES).filter((t) => data.by_type[t]);
    const counts = seen.map((t) => data.by_type[t]);
    const max = Math.max(1, ...counts);
    $("no-types").hidden = seen.length > 0;
    $("calls").textContent = data.calls;
    $("users").textContent = data.users;
    $("items").textContent = counts.reduce((a, b) => a + b, 0);
    $("types").replaceChildren(...seen.flatMap((type, i) => {
      const dd = el("dd", "");
      const bar = el("i", "");
      bar.style.width = `${(counts[i] / max) * 85}%`;
      dd.append(bar, String(counts[i]));
      return [el("dt", NAMES[type]), dd];
    }));
    $("rows").replaceChildren(...data.rows.map((r) => {
      const tr = document.createElement("tr");
      if (r.user === you) tr.className = "you";
      const items = Object.entries(r.counts).map(([t, n]) => `${NAMES[t]} × ${n}`).join(", ");
      const hash = document.createElement("td");
      hash.append(el("code", r.hash));
      tr.append(el("td", new Date(r.ts).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "medium" })),
        el("td", r.user), el("td", r.purpose), el("td", items || "None found"), hash);
      return tr;
    }));
    $("status").textContent = data.calls
      ? `Showing the latest ${data.rows.length} of ${data.calls}. Updates every 5 seconds.`
      : "No calls logged yet. Send a message on the demo page and it will appear here.";
  } catch {
    $("status").textContent = "Could not load the log. Retrying in 5 seconds.";
  }
}

refresh();
setInterval(refresh, 5000);
document.addEventListener("visibilitychange", refresh);
