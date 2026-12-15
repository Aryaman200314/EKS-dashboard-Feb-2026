"""Only retain the fields used for workload inventory, including on legacy cache reads."""

RESOURCES = {
    "pods": "Pods",
    "services": "Services",
    "ingresses": "Ingresses",
    "nodes": "Nodes",
    "deployments": "Deployments",
    "replica_sets": "Replica sets",
    "daemon_sets": "Daemon sets",
    "stateful_sets": "Stateful sets",
    "jobs": "Jobs",
    "cron_jobs": "Cron jobs",
    "hpas": "Horizontal pod autoscalers",
    "priority_classes": "Priority classes",
    "config_maps": "Config maps",
    "secrets": "Secrets",
    "endpoints": "Endpoints",
    "persistent_volume_claims": "Persistent volume claims",
    "persistent_volumes": "Persistent volumes",
    "storage_classes": "Storage classes",
    "csi_nodes": "CSI nodes",
    "csi_drivers": "CSI drivers",
}


def pick(source, keys):
    if not isinstance(source, dict):
        return {}
    return {
        key: source[key]
        for key in keys.split()
        if key in source and isinstance(source[key], (str, int, float, bool))
    }


def project(kind, item):
    meta = item.get("metadata") or {}
    row = {"metadata": pick(meta, "name namespace creationTimestamp uid")}
    if kind in ("secrets", "config_maps"):
        return row | pick(item, "type")
    row.update(
        pick(
            item,
            "age restarts type value globalDefault provisioner reclaimPolicy volumeBindingMode",
        )
    )
    spec = item.get("spec") or {}
    status = item.get("status") or {}
    row["spec"] = pick(
        spec,
        "nodeName type clusterIP replicas completions schedule suspend minReplicas maxReplicas volumeName storageClassName persistentVolumeReclaimPolicy ingressClassName attachRequired podInfoOnMount",
    )
    row["status"] = pick(
        status,
        "phase podIP hostIP replicas availableReplicas readyReplicas updatedReplicas desiredNumberScheduled currentNumberScheduled numberReady updatedNumberScheduled numberAvailable succeeded startTime completionTime lastScheduleTime currentReplicas desiredReplicas",
    )
    for key in ("capacity", "allocatable"):
        for source in ("spec", "status"):
            fields = (item.get(source) or {}).get(key)
            if fields:
                row[source][key] = pick(fields, "storage cpu memory pods")
    for key, fields in [("claimRef", "namespace name"), ("scaleTargetRef", "kind name")]:
        if spec.get(key):
            row["spec"][key] = pick(spec[key], fields)
    for key, fields in [
        ("ports", "name port targetPort protocol"),
        ("rules", "host"),
        ("drivers", "name"),
    ]:
        if spec.get(key):
            row["spec"][key] = [pick(v, fields) for v in spec[key]]
    if spec.get("accessModes"):
        row["spec"]["accessModes"] = [x for x in spec["accessModes"] if isinstance(x, str)]
    if kind == "endpoints":
        row["subsets"] = [
            {"addresses": [pick(a, "ip hostname") for a in s.get("addresses") or []]}
            for s in item.get("subsets") or []
            if isinstance(s, dict)
        ]
    if kind in {"services", "ingresses"}:
        ingress = (status.get("loadBalancer") or {}).get("ingress") or []
        if ingress:
            row["status"]["loadBalancer"] = {
                "ingress": [pick(host, "ip hostname") for host in ingress]
            }
    if kind == "cron_jobs":
        # Count references without retaining their contents. Older cached projections
        # might have been processed already, so preserve the count on subsequent reads.
        count = status.get("activeCount")
        row["status"]["activeCount"] = (
            count if type(count) is int else len(status.get("active") or [])
        )
    if kind == "pods" and "containerStatuses" in status:
        row["restarts"] = sum(c.get("restartCount", 0) for c in status["containerStatuses"] or [])
    if kind == "nodes":
        labels = meta.get("labels") or {}
        row["metadata"]["labels"] = pick(
            labels,
            "node.kubernetes.io/instance-type karpenter.sh/provisioner-name karpenter.sh/nodepool eks.amazonaws.com/compute-type eks.amazonaws.com/nodegroup topology.kubernetes.io/zone",
        )
        row["metadata"]["labels"].update(
            {key: "" for key in labels if key.startswith("node-role.kubernetes.io/")}
        )
        row["status"]["addresses"] = [
            pick(address, "type address")
            for address in status.get("addresses") or []
            if isinstance(address, dict) and address.get("type") == "InternalIP"
        ]
        row["status"]["nodeInfo"] = pick(
            status.get("nodeInfo") or {}, "osImage kernelVersion kubeletVersion architecture"
        )
        row["status"]["conditions"] = [
            pick(c, "type status") for c in status.get("conditions") or []
        ]
    return row


def public_workloads(raw):
    if not isinstance(raw, dict):
        return None
    data = {
        key: [project(key, obj) for obj in raw[key] if isinstance(obj, dict)]
        for key in RESOURCES
        if isinstance(raw.get(key), list)
    }
    data["error"] = (
        "Workload collection unavailable. Check network access and permissions."
        if raw.get("error")
        else None
    )
    data["unavailable"] = [key for key in RESOURCES if key in (raw.get("unavailable") or [])]
    return data
