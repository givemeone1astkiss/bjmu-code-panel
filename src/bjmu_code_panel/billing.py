"""CNY estimates for individual allocations, shared by the CLI and Worktop."""

from decimal import ROUND_HALF_UP, Decimal


def tariff(task, display):
    platform = task["platform"]
    if platform == "local":
        return "host", 0
    if platform != "bjmu":
        host = display["servers"].get(platform)
        return (
            ("host", None)
            if host is None
            else (host.get("billingUnit", "host"), host.get("hourlyRate", 0))
        )

    cluster = display["cluster"]
    partition = task.get("partition")
    base = display["partitions"].get(partition, {})
    node_id = task.get("node") or ""
    if not node_id and not partition and not task.get("slurm"):
        # Older direct-login records use loginXX-<process> as their reference.
        alias = task.get("ref", "").partition("-")[0]
        if alias in cluster["loginNodes"]:
            node_id = alias
    nodes = node_id.split(",")
    kind = task.get("compute_type") or (
        "GPU" if task.get("gpu_count") or task.get("gpu_requested") else ""
    )
    rates = set()
    for name in nodes:
        node = display["nodes"].get(name.strip(), {})
        login = name.strip() in cluster["loginNodes"] and not partition
        default = cluster["loginHourlyRate"] if login else None
        rate = node.get("hourlyRate", base.get("hourlyRate", default))
        unit = node.get("billingUnit", base.get("billingUnit", "host" if login else kind.lower()))
        rates.add((unit or None, rate))
    # Slurm totals alone cannot split a heterogeneous allocation across prices.
    return rates.pop() if len(rates) == 1 else (None, None)


def charge(rate, units, seconds):
    if rate == 0 or seconds == 0:
        return 0
    if rate is None or not units or seconds is None:
        return None
    amount = Decimal(str(rate)) * units * Decimal(str(seconds)) / 3600
    return float(amount.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def estimate(task):
    if "estimated_s" in task:
        return task["estimated_s"]
    # Older tasks can still have a verified estimate in their last running event.
    start = task.get("started")
    if start:
        eta = task.get("eta_at")
        if not eta:
            for event in reversed(task.get("events", [])):
                changes = event.get("changes", {})
                if event.get("status") == "running" and "eta_at" in changes:
                    eta = changes["eta_at"]
                    break
        if eta and eta > start:
            return round(eta - start, 3)
    return None


def price(task, display, finished):
    """Derive budget from predicted runtime. Never infer an estimate from actual cost."""
    if finished and task.get("cost_cny") is not None:
        return
    unit, rate = tariff(task, display)
    if unit == "host":
        allocated = requested = 1
    else:
        allocated = task.get(f"{unit}_count")
        requested = task.get(f"{unit}_requested")
    seconds = estimate(task)
    task.update(estimated_s=seconds, billing_unit=unit, hourly_rate_cny=rate)
    if not finished or task.get("budget_cny") is None:
        count = requested if task["status"] == "queued" else allocated
        task["budget_cny"] = charge(rate, count or requested or allocated, seconds)
    actual = task.get("billed_seconds")
    if actual is None and (task.get("started") or task.get("elapsed_s")):
        actual = task.get("elapsed_s")
    task["cost_cny"] = charge(rate, allocated, actual) if finished else None


def totals(tasks):
    """A missing amount must not silently become zero in a combined report."""
    result = {}
    for field in ("budget_cny", "cost_cny"):
        values = [t.get(field) for t in tasks]
        result[field] = None if None in values else round(sum(values), 4)
    return result
