"use strict";

const context = $("#detail").dataset;
const key = [context.account,context.region,context.name].map(encodeURIComponent).join("/");
const inspection = $("#inspect");

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function inspect(title, content) {
  $("#dialog-title").textContent = title;
  $("pre", inspection).textContent = content;
  inspection.showModal();
}

function paginate(parent, items, page, go) {
  const size = 15;
  const start = page * size;
  const end = Math.min(items.length, start + size);
  const footer = element("footer");
  const label = items.length ? (start + 1) + "–" + end + " of " + items.length : "No matching records";
  footer.append(element("span",label));
  if (items.length > size) {
    const buttons = element("div");
    for (const [text,step,disabled] of [["Previous",-1,!start],["Next",1,end >= items.length]]) {
      const button = element("button",text);
      button.disabled = disabled;
      button.onclick = () => {
        const container = parent.parentElement;
        go(page + step);
        const enabled = $$("footer button:not(:disabled)", container);
        (enabled.find(b => b.textContent === text) || enabled[0])?.focus();
      };
      buttons.append(button);
    }
    footer.append(buttons);
  }
  parent.replaceChildren(footer);
  return items.slice(start,end);
}

$$("[data-filter]").forEach(input => {
  const container = input.closest(".records");
  const rows = $$("tbody tr",container);
  function show(page) {
    const matches = rows.filter(row => row.textContent.toLowerCase().includes(input.value.trim().toLowerCase()));
    const selected = new Set(paginate($(".page",container),matches,page,show));
    rows.forEach(row => row.hidden = !selected.has(row));
  }
  input.oninput = () => show(0);
  show(0);
});

function nodeGroup(node) {
  const labels = node.metadata.labels || {};
  const pool = labels["karpenter.sh/nodepool"] || labels["karpenter.sh/provisioner-name"];
  const compute = labels["eks.amazonaws.com/compute-type"];
  if (labels["eks.amazonaws.com/nodegroup"]) return labels["eks.amazonaws.com/nodegroup"];
  if (compute === "auto") return pool ? "Auto Mode · " + pool : "Auto Mode";
  if (pool) return "Karpenter · " + pool;
  return compute || "Unassigned";
}

function nodeStatus(node) {
  const ready = node.status?.conditions?.find(c => c.type === "Ready")?.status;
  return ready === "True" ? "Ready" : ready === "False" ? "Not ready" : "Unknown";
}

function addresses(item) {
  return item.status?.loadBalancer?.ingress?.map(entry => entry.hostname || entry.ip).join(", ");
}

function duration(item) {
  const ms = Date.parse(item.status?.completionTime) - Date.parse(item.status?.startTime);
  return Number.isFinite(ms) && ms >= 0 ? Math.round(ms / 1000) + "s" : null;
}

const ready = row => (row.status?.readyReplicas ?? 0) + "/" + (row.spec?.replicas ?? "—");
const volumes = {
  Status: row => row.status?.phase,
  Capacity: row => row.status?.capacity?.storage || row.spec?.capacity?.storage,
  "Access modes": row => row.spec?.accessModes?.join(", "),
  "Storage class": row => row.spec?.storageClassName,
};

// Keep useful fields visible in the table. Values always go through textContent.
const resourceColumns = {
  pods: {
    Status: row => row.status?.phase,
    Restarts: row => row.restarts,
    Node: row => row.spec?.nodeName,
  },
  nodes: {
    Status: nodeStatus,
    "Instance type": row => row.metadata.labels?.["node.kubernetes.io/instance-type"],
    "Node group / compute": nodeGroup,
    Kubelet: row => row.status?.nodeInfo?.kubeletVersion,
    "Internal IP": row => row.status?.addresses?.find(a => a.type === "InternalIP")?.address,
    Roles: row => Object.keys(row.metadata.labels || {}).filter(name => name.startsWith("node-role.kubernetes.io/")).map(name => name.split("/")[1]).join(", "),
  },
  deployments: {
    Ready: ready,
    "Up-to-date": row => row.status?.updatedReplicas,
    Available: row => row.status?.availableReplicas,
  },
  replica_sets: {Ready: ready, Current: row => row.status?.replicas},
  stateful_sets: {Ready: ready},
  daemon_sets: {
    Desired: row => row.status?.desiredNumberScheduled,
    Current: row => row.status?.currentNumberScheduled,
    Ready: row => row.status?.numberReady,
    "Up-to-date": row => row.status?.updatedNumberScheduled,
    Available: row => row.status?.numberAvailable,
  },
  jobs: {
    Completions: row => (row.status?.succeeded ?? 0) + "/" + (row.spec?.completions ?? 1),
    Duration: duration,
  },
  cron_jobs: {
    Schedule: row => row.spec?.schedule,
    Suspended: row => row.spec?.suspend,
    Active: row => row.status?.activeCount,
    "Last schedule": row => row.status?.lastScheduleTime,
  },
  hpas: {
    Reference: row => [row.spec?.scaleTargetRef?.kind,row.spec?.scaleTargetRef?.name].filter(Boolean).join("/"),
    "Min pods": row => row.spec?.minReplicas,
    "Max pods": row => row.spec?.maxReplicas,
    Replicas: row => row.status?.currentReplicas,
  },
  priority_classes: {Value: row => row.value, "Global default": row => row.globalDefault},
  services: {
    Type: row => row.spec?.type,
    "Cluster IP": row => row.spec?.clusterIP,
    "External address": addresses,
    Ports: row => row.spec?.ports?.map(p => p.port + ":" + (p.targetPort ?? p.port) + "/" + (p.protocol || "TCP")).join(", "),
  },
  endpoints: {
    Addresses: row => row.subsets?.flatMap(s => s.addresses || []).map(a => a.ip || a.hostname).join(", "),
  },
  ingresses: {
    Class: row => row.spec?.ingressClassName,
    Hosts: row => row.spec?.rules?.map(rule => rule.host || "*").join(", "),
    Address: addresses,
  },
  persistent_volume_claims: {...volumes, Volume: row => row.spec?.volumeName},
  persistent_volumes: {
    ...volumes,
    "Reclaim policy": row => row.spec?.persistentVolumeReclaimPolicy,
    Claim: row => [row.spec?.claimRef?.namespace,row.spec?.claimRef?.name].filter(Boolean).join("/"),
  },
  storage_classes: {
    Provisioner: row => row.provisioner,
    "Reclaim policy": row => row.reclaimPolicy,
    "Volume binding": row => row.volumeBindingMode,
  },
  csi_nodes: {Drivers: row => row.spec?.drivers?.map(driver => driver.name).join(", ")},
  csi_drivers: {
    "Attach required": row => row.spec?.attachRequired,
    "Pod info on mount": row => row.spec?.podInfoOnMount,
  },
};

let inventory;
const kindSelect = $("#kind");
const namespace = $("#namespace");
const group = $("#node-group");
const podNode = $("#pod-node");

function fillOptions(select, values) {
  const choices = [...new Set(values.filter(Boolean))].sort();
  select.replaceChildren(select.options[0], ...choices.map(name => new Option(name, name)));
  select.hidden = !choices.length;
}

function drawResources(nodes, data, page = 0) {
  const kind = nodes ? "nodes" : kindSelect.value;
  const target = $(nodes ? "#nodes-list" : "#resources-list");
  const query = $(nodes ? "#node-search" : "#resource-search").value.trim().toLowerCase();
  const items = data[kind] || [];
  if (target.dataset.kind !== kind) {
    if (nodes) fillOptions(group, items.map(nodeGroup));
    else {
      fillOptions(namespace, items.map(row => row.metadata.namespace));
      fillOptions(podNode, kind === "pods" ? items.map(row => row.spec?.nodeName) : []);
    }
    target.dataset.kind = kind;
  }
  target.replaceChildren();
  if (data.stale) target.append(element("p","Refresh failed. Showing the previous snapshot.","warning"));
  if (data.unavailable?.includes(kind) || data.error) {
    target.append(element("p",data.error || "Collection unavailable for this resource type.","empty"));
    return;
  }
  const matching = items.filter(item => {
    if (nodes && group.value && nodeGroup(item) !== group.value) return false;
    if (!nodes && namespace.value && item.metadata.namespace !== namespace.value) return false;
    if (kind === "pods" && podNode.value && item.spec?.nodeName !== podNode.value) return false;
    return (item.metadata.name || "").toLowerCase().includes(query);
  });
  if (!matching.length) {
    target.append(element("p",items.length ? "No matches. Try a different filter." : "No records in this snapshot.","empty"));
    return;
  }
  const pages = element("div");
  const subset = paginate(pages, matching, page, number => drawResources(nodes, data, number));
  const table = element("table");
  table.setAttribute("aria-label", nodes ? "Nodes" : kindSelect.selectedOptions[0].text);
  const columns = {
    ...(!nodes && !namespace.hidden ? {Namespace: row => row.metadata.namespace} : {}),
    ...resourceColumns[kind],
    Created: row => row.metadata.creationTimestamp?.slice(0,10),
  };
  const header = table.createTHead().insertRow();
  for (const label of ["Name", ...Object.keys(columns)]) {
    const cell = element("th",label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = table.createTBody();
  for (const item of subset) {
    const row = body.insertRow();
    const name = item.metadata.name || "Unnamed";
    const button = element("button",name,"link");
    button.onclick = () => inspect(name,JSON.stringify(item,null,2));
    row.insertCell().append(button);
    for (const getValue of Object.values(columns)) {
      const value = getValue(item);
      row.insertCell().textContent = value == null || value === "" ? "—" : value;
    }
  }
  const scroll = element("div",null,"scroll");
  scroll.append(table);
  target.append(scroll,pages);
}

function loading(target) {
  target.replaceChildren(element("p","Loading…","empty loading"));
}
function failed(target,error,retry) {
  const box = element("div",null,"empty");
  const button = element("button","Retry","link");
  button.onclick = retry;
  box.append(document.createTextNode(error.message + " "),button);
  target.replaceChildren(box);
}

async function loadResources(nodes) {
  const target = $(nodes ? "#nodes-list" : "#resources-list");
  if (!inventory) {
    inventory = requestJSON("/api/workloads/" + key);
  }
  if (!target.dataset.kind) loading(target);
  try {
    drawResources(nodes,await inventory);
  } catch (error) {
    inventory = null;
    failed(target,error,() => loadResources(nodes));
  }
}

kindSelect.onchange = () => { $("#resource-search").value = ""; loadResources(false); };
namespace.onchange = podNode.onchange = $("#resource-search").oninput = () => loadResources(false);
group.onchange = $("#node-search").oninput = () => loadResources(true);

function plot(label, data) {
  const points = data.timestamps.map((time,i) => [Date.parse(time), data.values[i]])
    .filter(([time,value]) => Number.isFinite(time) && Number.isFinite(value)).sort((a,b) => a[0]-b[0]);
  if (!points.length) return null;
  const card = element("article");
  const unit = data.unit && !["Count","None"].includes(data.unit) ? " (" + data.unit + ")" : "";
  const name = label.replaceAll("_"," ") + unit;
  const title = element("button",name,"link");
  title.onclick = () => inspect(name, points.map(([x,y]) => new Date(x).toISOString() + "   " + y).join("\n"));
  const values = points.map(p => p[1]);
  const high = Math.max(...values);
  const low = Math.min(...values);
  const start = points[0][0];
  const end = points.at(-1)[0];
  const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 300 95");
  svg.setAttribute("aria-hidden","true");
  const line = document.createElementNS(svg.namespaceURI,"polyline");
  const xy = points.map(([x,y]) => (5 + 290*(x-start)/(end-start || 1)) + "," + (high === low ? 47 : 90 - 85*(y-low)/(high-low)));
  line.setAttribute("points",xy.length === 1 ? "148,47 152,47" : xy.join(" "));
  svg.append(line);
  const clock = x => new Date(x).toISOString().slice(11,16);
  const fmt = x => x.toLocaleString(undefined,{maximumSignificantDigits:5});
  card.append(title,element("strong",fmt(values.at(-1))),svg,
    element("p",clock(start) + " – " + clock(end) + " UTC · Min " + fmt(low) + " · Max " + fmt(high)));
  return card;
}

async function loadCharts(id) {
  const panel = $("#" + id + " .series");
  if (!panel || panel.dataset.loaded) return;
  panel.dataset.loaded = "true";
  loading(panel);
  try {
    const path = id === "observability" ? "metrics" : id;
    const result = await requestJSON("/api/" + path + "/" + key);
    const charts = Object.entries(result).map(([name,series]) => plot(name,series)).filter(Boolean);
    panel.replaceChildren(...charts);
    if (!charts.length) panel.append(element("p","No samples available for the last six hours.","empty"));
  } catch (error) {
    delete panel.dataset.loaded;
    failed(panel,error,() => loadCharts(id));
  }
}

const tabs = $$("[data-tab]");
function showTab() {
  const selected = tabs.find(tab => tab.hash === location.hash) || tabs[0];
  for (const tab of tabs) {
    $(tab.hash).hidden = tab !== selected;
    tab.removeAttribute("aria-current");
  }
  selected.setAttribute("aria-current","location");
  const strip = selected.parentElement;
  strip.scrollLeft = selected.offsetLeft - (strip.clientWidth-selected.offsetWidth)/2;
  const id = selected.dataset.tab;
  if (id === "compute" || id === "resources") loadResources(id === "compute");
  else if (["observability","control-plane-logs"].includes(id)) loadCharts(id);
}
tabs.forEach(tab => {
  tab.onclick = event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    history.pushState(null,"",tab.hash);
    showTab();
  };
});
addEventListener("popstate",showTab);
showTab();

const confirmUpgrade = $("#confirm");
$$("[data-upgrade]").forEach(button => {
  button.onclick = () => {
    const group = button.dataset.upgrade;
    $("p",confirmUpgrade).textContent = "This starts an AWS update for " + group + " in " + context.name + " (" + context.account + ", " + context.region + "). Pods may be rescheduled.";
    confirmUpgrade.returnValue = "";
    confirmUpgrade.onclose = async () => {
      if (confirmUpgrade.returnValue !== "upgrade") return;
      button.disabled = true;
      try {
        const result = await requestJSON("/api/upgrade-nodegroup", {
          method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({accountId:context.account, region:context.region, clusterName:context.name,nodegroupName:group})
        });
        notice(result.message + " Update ID " + result.updateId,"success");
      } catch (error) {
        notice(error.message);
        button.disabled = false;
      }
      $("#notice").scrollIntoView({block:"nearest"});
    };
    confirmUpgrade.showModal();
  };
});
