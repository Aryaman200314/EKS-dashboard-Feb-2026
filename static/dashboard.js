"use strict";

const $ = (selector, parent = document) => parent.querySelector(selector);
const $$ = (selector, parent = document) => [...parent.querySelectorAll(selector)];

function setTheme(dark) {
  document.documentElement.classList.toggle("dark", dark);
  $(".theme").setAttribute("aria-pressed", String(dark));
}
try { setTheme(localStorage.getItem("theme") === "dark"); } catch { setTheme(false); }
$(".theme").onclick = () => {
  const dark = !document.documentElement.classList.contains("dark");
  setTheme(dark);
  try { localStorage.setItem("theme", dark ? "dark" : "light"); } catch { /* Optional preference */ }
};

function notice(message, variant = "") {
  const box = $("#notice");
  box.hidden = false;
  box.textContent = message;
  box.className = variant;
}

async function requestJSON(url, options = {}) {
  const response = await fetch(url, {signal: AbortSignal.timeout(45000), ...options});
  const data = await response.json().catch(() => {
    throw new Error("The dashboard returned an unreadable response. Please retry.");
  });
  if (!response.ok) throw new Error(data.error || "Request failed. Please retry.");
  return data;
}

const refresh = $("#refresh");
async function followRefresh(job) {
  if (refresh) refresh.disabled = true;
  try {
    while (true) {
      const state = await requestJSON("/api/refresh-status");
      if (job !== state.id) throw new Error("Refresh status changed. Reload to see the latest data.");
      if (state.state !== "running") {
        // A failed attempt can mark the cached cluster stale and disable upgrades.
        // Reload for every terminal state so the controls match the saved snapshot.
        if (state.state === "complete") {
          let message = "Refresh complete. Clusters updated: " + state.updated + ".";
          if (state.unseen) message += " Missing from inventory: " + state.unseen + ".";
          try { sessionStorage.setItem("refreshMessage", message); } catch { /* Reload even if storage is unavailable */ }
        }
        location.reload();
        return;
      }
      notice("Refreshing inventory… " + state.updated + " updated", "info");
      await new Promise(resolve => setTimeout(resolve, 1500));
    }
  } catch (error) {
    notice(error.message);
    if (refresh) refresh.disabled = false;
  }
}

if (refresh) {
  refresh.onclick = async () => {
    if (!refresh.dataset.path) return location.reload();
    refresh.disabled = true;
    try {
      const result = await requestJSON(refresh.dataset.path, {method:"POST"});
      await followRefresh(result.id);
    } catch (error) {
      refresh.disabled = false;
      notice(error.message);
    }
  };
}
if ($("#notice").dataset.job) followRefresh($("#notice").dataset.job);
else {
  try {
    const message = sessionStorage.getItem("refreshMessage");
    if (message && $("#notice").hidden) notice(message, "success");
    sessionStorage.removeItem("refreshMessage");
  } catch { /* Storage is optional */ }
}

function updateTimes() {
  $$("time").forEach(el => {
    const minutes = Math.floor((Date.now() - Date.parse(el.dateTime)) / 60000);
    el.textContent = minutes < 1 ? "Just now" : minutes < 60 ? minutes + " min ago"
      : minutes < 1440 ? Math.floor(minutes / 60) + " hr ago" : el.title.split(",")[0];
  });
}
updateTimes();
setInterval(updateTimes, 30000);

$$("[data-split]").forEach(button => {
  button.onclick = () => {
    $$("[data-split]").forEach(tab => {
      tab.setAttribute("aria-pressed", String(tab === button));
      $("#" + tab.dataset.split + "-chart").hidden = tab !== button;
    });
  };
});

const utcDate = new Intl.DateTimeFormat("en-GB", {
  day:"2-digit", month:"short", year:"numeric", timeZone:"UTC"
});

function fleetRow(data, index) {
  const row = $("#fleet-row").content.querySelector("tr").cloneNode(true);
  Object.assign(row.dataset, data);
  const path = "/clusters/" + [data.account, data.region, data.name].map(encodeURIComponent).join("/");
  const link = $("th a", row);
  link.href = path;
  $("span", link).textContent = data.name;
  const identity = $(".compact-id", row);
  identity.id = "identity-" + index;
  identity.textContent = data.account + " · " + data.region;
  link.setAttribute("aria-describedby", identity.id);
  const state = data.status.toLowerCase().replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());
  $(".compact-state", row).textContent = [state,data.version,data.support].join(" · ");
  const badge = $(".badge", row);
  badge.classList.add(data.status === "ACTIVE" ? "green" : ["UPDATING","CREATING"].includes(data.status) ? "blue" : "amber");
  $("span", badge).textContent = state;
  $(".col-account", row).textContent = data.account;
  $(".col-region", row).textContent = data.region;
  $(".version", row).textContent = data.version;
  if (data.health === "HEALTHY") $(".good", row).hidden = false;
  else if (data.health === "HAS_ISSUES") $(".bad", row).hidden = false;
  else $(".col-health", row).textContent = "Unknown";
  $(".col-support", row).textContent = data.support;
  const updated = $(".col-updated", row);
  if (data.updated) {
    const time = document.createElement("time");
    time.dateTime = data.updated;
    time.title = utcDate.format(new Date(data.updated)) + ", " + data.updated.slice(11,16) + " UTC";
    updated.append(time);
  } else updated.textContent = "No snapshot";
  const open = $("td a", row);
  open.href = path;
  open.setAttribute("aria-label", "Open " + data.name + " in " + data.account + ", " + data.region);
  return row;
}

function initializeFleet(table) {
  const inventory = JSON.parse($("#fleet-data").textContent);
  let rows;
  const size = Number(table.dataset.size);
  const params = new URLSearchParams(location.search);
  const search = $("#search");
  const options = $("#options");
  const selects = $$("select", options);
  const filters = $("#filters");
  const collator = new Intl.Collator("en", {numeric:true, sensitivity:"base"});
  let page = Math.max(1, parseInt(params.get("page"), 10) || 1);
  let sort = params.get("sort") || "name";
  if (!$$("[data-sort]").some(el => el.dataset.sort === sort)) sort = "name";
  let ascending = params.get("order") !== "desc";

  function toggle(open) {
    options.hidden = !open;
    filters.setAttribute("aria-expanded", String(open));
  }
  filters.onclick = () => toggle(options.hidden);
  search.value = (params.get("q") || "").slice(0, 100);
  selects.forEach(el => {
    const selected = params.get(el.name) || "";
    // An old shared link must never silently broaden a filtered view to the full fleet.
    if (selected && !Array.from(el.options).some(option => option.value === selected)) {
      el.add(new Option(selected.slice(0, 50) + " (unavailable)", selected));
    }
    el.value = selected;
    el.onchange = () => render(true);
  });
  toggle(selects.some(el => el.value));
  function render(resetPage) {
    if (resetPage) page = 1;
    const active = selects.filter(el => el.value);
    const query = search.value.trim().toLowerCase();
    const filtered = rows.filter(row =>
      [row.name,row.account,row.region,row.version].some(value => value.toLowerCase().includes(query))
      && active.every(el => el.name === "support" && el.value === "attention" ? row.support !== "Standard" : el.value === row[el.name])
    );
    page = Math.min(page, Math.ceil(filtered.length / size) || 1);
    const start = (page - 1) * size;
    const visible = filtered.slice(start, start + size);
    $("tbody",table).replaceChildren(...visible.map(fleetRow));
    updateTimes();
    $("#count").textContent = filtered.length;
    $("#no-results").hidden = !!filtered.length;
    $("#range").textContent = filtered.length ? "Showing " + (start+1) + "–" + (start+visible.length) + " of " + filtered.length + " clusters" : "0 clusters";
    $("#prev").disabled = page <= 1;
    $("#next").disabled = start + size >= filtered.length;
    filters.lastChild.textContent = "Filters" + (active.length ? " (" + active.length + ")" : "");

    const url = new URL(location.href);
    url.search = "";
    for (const el of active) url.searchParams.set(el.name,el.value);
    if (query) url.searchParams.set("q",search.value);
    if (sort !== "name") url.searchParams.set("sort",sort);
    if (!ascending) url.searchParams.set("order","desc");
    const viewAll = $(".inventory .view");
    if (viewAll) viewAll.href = "/clusters" + url.search;
    if (page > 1) url.searchParams.set("page",page);
    history.replaceState(null,"",url);
  }

  function order() {
    // Start with the server's name/account/region order every time. Ties then
    // stay on the same page when someone opens a shared inventory link.
    rows = inventory.slice().sort((a,b) => collator.compare(a[sort], b[sort]) * (ascending ? 1 : -1));
    $$("[data-sort]").forEach(button => {
      button.parentElement.removeAttribute("aria-sort");
      if (button.dataset.sort === sort) button.parentElement.setAttribute("aria-sort",ascending ? "ascending" : "descending");
    });
  }
  $$("[data-sort]").forEach(button => {
    button.onclick = () => {
      ascending = sort === button.dataset.sort ? !ascending : true;
      sort = button.dataset.sort;
      order();
      render(true);
    };
  });
  search.oninput = () => render(true);
  $$(".reset").forEach(button => {
    button.onclick = () => {
      selects.forEach(el => el.value = "");
      search.value = "";
      render(true);
      search.focus();
    };
  });
  $("#prev").onclick = () => { page--; render(false); };
  $("#next").onclick = () => { page++; render(false); };
  order();
  render(false);
}
if ($("#fleet")) initializeFleet($("#fleet"));
