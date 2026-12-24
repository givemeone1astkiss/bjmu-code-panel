"""Read the running Panel's resource view without opening remote connections."""

import re
from collections import Counter, defaultdict

from .records import iso


def arguments(sp):
    cmd = sp.add_parser("resources", help="Find potential capacity in the latest Panel sample")
    cmd.add_argument("--platform", help="bjmu, ssh, local or a configured SSH host ID")
    cmd.add_argument("--partition", help="BJMU Slurm partition name")
    cmd.add_argument("--type", dest="kind", type=str.upper, choices=("GPU", "CPU"))
    cmd.add_argument("--model", help="GPU model, e.g. A100 or L40S")
    cmd.add_argument("--min-gpus", type=int, help="Minimum idle GPUs of one model on one machine")
    cmd.add_argument(
        "--all",
        dest="details",
        action="store_true",
        help="Include busy cards, per-card metrics and individual compute nodes",
    )


def query(**options):
    from . import server
    from .cli import own_service

    if not own_service(server):
        raise ValueError("Coding Panel is stopped. Run panel start and retry after sampling.")
    response = server.call("/api/snapshot", view="resources")
    doc = response.get("snapshot", response)
    if doc.get("service") != "Coding Panel":
        raise ValueError("Invalid Panel snapshot")
    return summarize(doc, **options)


def free(total, allocated):
    if type(total) is int and type(allocated) is int and 0 <= allocated <= total:
        return total - allocated
    return None


def cluster_nodes(host):
    # One physical machine may belong to several partitions. Keep all valid routes.
    machines = {}
    for part in host.get("partitions", []):
        name = part["name"]
        if not name or name in ("__unassigned__", "(null)", "Unassigned"):
            continue
        for node in part["members"]:
            key = node.get("machine_id") or node["name"]
            _, partitions = machines.setdefault(key, (node, set()))
            partitions.add(name)
    for node, partitions in machines.values():
        yield node, sorted(partitions)


def idle(card):
    # Require positive evidence of idle state. A zero load or an invisible owner alone
    # cannot establish that a GPU is available.
    used = card.get("used")
    return (
        card.get("owners") == []
        and not card.get("tasks")
        and not card.get("reserved")
        and type(card.get("load")) in (int, float)
        and card["load"] == 0
        and type(used) in (float, int)
        and 0 <= used <= 16
    )


def gpu_rows(location, cards, fallback, budget, details, pattern, minimum, total=None):
    counts = Counter(g.get("index") for g in cards)
    # Check all physical cards against Slurm before grouping by model or filtering.
    candidates = {
        g["index"]
        for g in cards
        if type(g.get("index")) is int
        and g["index"] >= 0
        and (total is None or g["index"] < total)
        and counts[g["index"]] == 1
        and idle(g)
    }
    if len(candidates) > budget:
        candidates.clear()
    groups = defaultdict(list)
    for card in cards:
        model = card.get("name") or fallback or "Unknown"
        if "/" in model:
            model = "Unknown"
        if not pattern or pattern.search(model):
            groups[model].append(card)
    for model, group in groups.items():
        indices = sorted(g["index"] for g in group if g.get("index") in candidates)
        if len(indices) < minimum:
            continue
        result = dict(location, model=model, candidate_gpus=len(indices), idle_indices=indices)
        if details:
            result["cards"] = [
                dict(
                    index=g.get("index"),
                    util_pct=g.get("load"),
                    used_mib=g.get("used"),
                    total_mib=g.get("total"),
                )
                for g in group
            ]
        yield result


def summarize(
    doc, platform=None, partition=None, kind=None, model=None, min_gpus=None, details=False
):
    if min_gpus is not None and min_gpus < 1:
        raise ValueError("--min-gpus must be positive")
    if min_gpus is not None or model:
        if kind == "CPU":
            raise ValueError("GPU filters require --type GPU")
        kind = "GPU"
    minimum = min_gpus or (0 if details else 1)
    pattern = (
        re.compile(r"(?<![a-z0-9])" + re.escape(model) + r"(?![a-z0-9])", re.I) if model else None
    )
    now = doc["now"]
    config = doc["display"].get("partitions", {})
    sources, gpu, cpu = {}, [], []
    pools = defaultdict(list)
    for host in doc["resources"]:
        name = host["host"]
        category = name if name in ("bjmu", "local") else "ssh"
        if platform and platform.lower() not in (name.lower(), category):
            continue
        if partition and category != "bjmu":
            continue
        age = now - host["sampled"] if host.get("sampled") else None
        state = "online"
        if host.get("loading"):
            state = "loading"
        elif host.get("online") is not True:
            state = "offline"
        elif host.get("stale") or age is None or not 0 <= age <= max(host["interval"] * 2.5, 25):
            state = "stale"
        sources[name] = dict(state=state, age_s=round(age, 1) if age is not None else None)
        if category == "bjmu" and host.get("error"):
            sources[name].update({k: host[k] for k in ("error", "failures", "retry") if k in host})
        if state != "online":
            continue
        if category != "bjmu":
            cards = host.get("gpu") or []
            if kind != "CPU":
                gpu.extend(
                    gpu_rows(
                        dict(platform=name), cards, None, len(cards), details, pattern, minimum
                    )
                )
            if kind != "GPU":
                ram, used = host.get("memory"), host.get("mem_used")
                cpu.append(
                    dict(
                        platform=name,
                        cores=host.get("cores"),
                        util_pct=host.get("cpu"),
                        free_ram_gib=round(ram - used, 2) if ram and used is not None else None,
                    )
                )
            continue
        for node, parts in cluster_nodes(host):
            if partition and partition not in parts:
                continue
            cores = free(node.get("cores"), node.get("cpu"))
            capacity = free(node.get("gpus"), node.get("gpu"))
            status = (node.get("state") or "").upper()
            eligible = bool(
                status in ("IDLE", "MIX", "MIXED")
                and not node.get("stale")
                and cores
                and (status == "IDLE" or node.get("cpu") or node.get("gpu"))
            )
            loc = dict(
                platform="bjmu",
                node=node["name"],
                partitions=parts,
                state=status,
                unallocated_cpus=cores,
            )
            if kind != "GPU":
                if details:
                    cpu.append(dict(loc, candidate=eligible))
                elif eligible:
                    pools[tuple(parts)].append((cores, node["name"]))
            if kind == "CPU" or type(node.get("gpus")) is not int or node["gpus"] <= 0:
                continue
            models = {config.get(p, {}).get("gpuModel") for p in parts} - {None, ""}
            fallback = node.get("model") or (models.pop() if len(models) == 1 else None)
            cards = node.get("devices") or []
            budget = (capacity or 0) if eligible else 0
            if details and not cards:
                cards = [dict(index=i) for i in range(node["gpus"])]
            gpu.extend(
                gpu_rows(
                    dict(loc, unallocated_gpus=capacity),
                    cards,
                    fallback,
                    budget,
                    details,
                    pattern,
                    minimum,
                    total=node["gpus"],
                )
            )
    if not sources and platform:
        raise ValueError("No matching platform in Panel")
    for parts, values in pools.items():
        cores, node = max(values)
        cpu.append(
            dict(
                platform="bjmu",
                partitions=list(parts),
                candidate_nodes=len(values),
                best_node=node,
                max_unallocated_cpus=cores,
            )
        )
    result = dict(
        as_of=iso(now),
        sources=sources,
        advisory="Snapshot only. Verify load, permissions and scheduler access before use.",
    )
    if kind != "CPU":
        result["gpu"] = sorted(gpu, key=lambda row: -row["candidate_gpus"])
    if kind != "GPU":
        result["cpu"] = cpu
    return result
