"""Deterministic synthetic ITSM data.

Pure Python: returns {table_name: [row dicts]} with no database involved, so it
is fast to unit-test. Same seed -> byte-identical data, which is what makes
eval results reproducible later.

Realism choices (and the deliberate mess) are documented in
docs/learning/phase-00-setup-and-database.md.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from faker import Faker

Rows = dict[str, list[dict]]

# "Now" is frozen so the dataset does not drift between runs.
NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)
START = NOW - timedelta(days=730)  # two years of history

GROUPS = [
    ("Service Desk", "First-line support"), ("Network Operations", "LAN/WAN/VPN"),
    ("Database Admins", "Database platforms"), ("Application Support", "Business applications"),
    ("Infrastructure", "Servers and storage"), ("Security Operations", "Security incidents"),
    ("End User Computing", "Laptops and peripherals"), ("Cloud Platform", "Cloud workloads"),
]
DEPARTMENTS = ["Finance", "Sales", "Engineering", "HR", "Legal", "Marketing", "Operations", "Support"]
LOCATIONS = ["London", "Pune", "Austin", "Berlin", "Singapore", "Toronto"]
CI_TYPES = {"server": 0.25, "laptop": 0.35, "application": 0.2, "network_device": 0.1, "database": 0.1}
CATEGORIES = {"software": 0.30, "hardware": 0.20, "network": 0.18, "access": 0.17, "database": 0.05, "security": 0.10}
PRIORITIES = {1: 0.04, 2: 0.16, 3: 0.50, 4: 0.30}
SLA_MINUTES = {1: 240, 2: 480, 3: 1440, 4: 4320}
CATALOG = [
    ("New laptop", "hardware", 72), ("Laptop replacement", "hardware", 72), ("Monitor", "hardware", 48),
    ("Software licence", "software", 24), ("VPN access", "access", 8), ("Shared drive access", "access", 8),
    ("New starter bundle", "bundle", 96), ("Mobile phone", "hardware", 120), ("Headset", "hardware", 48),
    ("Database access", "access", 24), ("Cloud sandbox", "cloud", 48), ("Password reset token", "access", 4),
]
SYMPTOMS = {
    "software": ["Application crashes on start", "Cannot install update", "Licence expired", "Slow performance"],
    "hardware": ["Laptop will not boot", "Screen flickering", "Keyboard unresponsive", "Battery drains fast"],
    "network": ["VPN keeps disconnecting", "No wifi in building", "Slow file transfers", "DNS errors"],
    "access": ["Cannot log in", "Account locked", "Need access to shared folder", "MFA not working"],
    "database": ["Query timeouts", "Replication lag", "Connection pool exhausted"],
    "security": ["Phishing email reported", "Suspicious login alert", "Malware warning on laptop"],
}


def _pick(rng: random.Random, weights: dict):
    return rng.choices(list(weights), weights=list(weights.values()))[0]


def _random_time(rng: random.Random) -> datetime:
    """Business-hours-weighted, weekday-heavy timestamps with mild growth over time."""
    while True:
        # Triangular skew toward recent dates: ticket volume grew over the 2 years.
        day = START + timedelta(days=rng.triangular(0, 730, 600))
        if day.weekday() >= 5 and rng.random() < 0.8:  # weekends are quiet
            continue
        hour = int(rng.triangular(0, 24, 11))
        return day.replace(hour=hour, minute=rng.randrange(60), second=rng.randrange(60), microsecond=0)


def generate(seed: int = 42, n_users: int = 1500, n_cis: int = 3000, n_incidents: int = 25000,
             n_requests: int = 8000, n_changes: int = 3000) -> Rows:
    rng = random.Random(seed)
    fake = Faker("en_GB")
    Faker.seed(seed)
    rows: Rows = {}

    rows["assignment_groups"] = [
        {"id": i + 1, "name": n, "description": d} for i, (n, d) in enumerate(GROUPS)
    ]
    gids = [g["id"] for g in rows["assignment_groups"]]

    # --- users (the first ~120 are support staff belonging to a group) ---
    users, used_emails = [], set()
    for uid in range(1, n_users + 1):
        name = fake.name()
        email = f"{name.lower().replace(' ', '.').replace(chr(39), '')}@example.test"
        while email in used_emails:  # emails are UNIQUE
            email = f"{uid}.{email}"
        used_emails.add(email)
        dept = rng.choice(DEPARTMENTS)
        if rng.random() < 0.02:
            dept = dept.upper()  # MESSY: inconsistent casing, e.g. "FINANCE"
        users.append({
            "id": uid, "full_name": name, "email": email, "department": dept,
            "location": rng.choice(LOCATIONS) if rng.random() > 0.03 else None,  # MESSY: some NULLs
            # ~5% have no manager; others point at an earlier user so the graph has no cycles
            "manager_id": rng.randint(1, uid - 1) if uid > 1 and rng.random() > 0.05 else None,
            "group_id": rng.choice(gids) if uid <= 120 else None,
            "active": rng.random() > 0.07,
        })
    rows["users"] = users
    agent_ids = [u["id"] for u in users if u["group_id"] and u["active"]]

    # --- configuration items ---
    cis = []
    for cid in range(1, n_cis + 1):
        t = _pick(rng, CI_TYPES)
        cis.append({
            "id": cid, "name": f"{t[:3]}-{fake.word()}-{cid:04d}", "ci_type": t,
            "environment": rng.choices(["production", "staging", "development", None], [60, 15, 20, 5])[0],
            "status": rng.choices(["in_use", "retired", "in_maintenance"], [85, 10, 5])[0],
            "owner_group_id": rng.choice(gids),
        })
    rows["configuration_items"] = cis

    rows["sla_definitions"] = [
        {"id": p, "name": f"P{p} resolution", "priority": p, "target_minutes": m} for p, m in SLA_MINUTES.items()
    ]

    # --- incidents + their SLA records ---
    incidents, slas = [], []
    times = sorted(_random_time(rng) for _ in range(n_incidents))
    for i, opened in enumerate(times, start=1):
        cat = _pick(rng, CATEGORIES)
        prio = _pick(rng, PRIORITIES)
        age_days = (NOW - opened).days
        # Older tickets are almost always finished; recent ones are often still open.
        open_prob = 0.02 if age_days > 60 else 0.35 if age_days > 7 else 0.8
        is_open = rng.random() < open_prob
        # Resolution time is log-normal around the SLA target: realistic long tail.
        mins = rng.lognormvariate(0, 0.9) * SLA_MINUTES[prio] * 0.7
        resolved = None if is_open else min(opened + timedelta(minutes=mins), NOW)
        state = (rng.choice(["new", "in_progress", "on_hold"]) if is_open
                 else rng.choice(["resolved", "closed", "closed"]))
        incidents.append({
            "id": i, "number": f"INC{i:07d}", "caller_id": rng.randint(1, n_users),
            "assigned_to_id": None if state == "new" and rng.random() < 0.7 else rng.choice(agent_ids),
            "group_id": rng.choice(gids) if rng.random() > 0.02 else None,  # MESSY: unrouted tickets
            "ci_id": rng.randint(1, n_cis) if rng.random() < 0.45 else None,  # MESSY: most have no CI
            "priority": prio, "category": cat, "state": state,
            "short_description": rng.choice(SYMPTOMS[cat]),
            "opened_at": opened, "resolved_at": resolved,
        })
        due = opened + timedelta(minutes=SLA_MINUTES[prio])
        # Breached = resolved late, or still open past the due date.
        breached = (resolved or NOW) > due
        slas.append({
            "id": i, "incident_id": i, "sla_id": prio, "due_at": due,
            "completed_at": resolved, "breached": breached,
        })
    rows["incidents"], rows["incident_slas"] = incidents, slas

    # --- catalog, requests, request items ---
    rows["catalog_items"] = [
        {"id": i + 1, "name": n, "category": c, "fulfilment_hours": h} for i, (n, c, h) in enumerate(CATALOG)
    ]
    requests, items = [], []
    item_id = 1
    for rid in range(1, n_requests + 1):
        opened = _random_time(rng)
        state = _pick(rng, {"delivered": 0.7, "in_fulfilment": 0.1, "approved": 0.05,
                            "submitted": 0.05, "cancelled": 0.1})
        closed = (opened + timedelta(hours=rng.uniform(4, 200))
                  if state in ("delivered", "cancelled") else None)
        if closed and closed > NOW:
            closed = NOW
        requests.append({
            "id": rid, "number": f"REQ{rid:07d}", "requested_by_id": rng.randint(1, n_users),
            "group_id": rng.choice(gids), "state": state, "opened_at": opened, "closed_at": closed,
        })
        for _ in range(rng.choices([1, 2, 3], [70, 22, 8])[0]):
            items.append({
                "id": item_id, "request_id": rid, "catalog_item_id": rng.randint(1, len(CATALOG)),
                "quantity": rng.choices([1, 2, 5], [88, 10, 2])[0],
                "state": "delivered" if state == "delivered" else state,
            })
            item_id += 1
    rows["requests"], rows["request_items"] = requests, items

    # --- changes ---
    changes = []
    for cid in range(1, n_changes + 1):
        start = _random_time(rng)
        ctype = _pick(rng, {"standard": 0.55, "normal": 0.40, "emergency": 0.05})
        changes.append({
            "id": cid, "number": f"CHG{cid:07d}",
            "ci_id": rng.randint(1, n_cis) if rng.random() > 0.03 else None,
            "requested_by_id": rng.choice(agent_ids), "change_type": ctype,
            "risk": rng.choices(["low", "medium", "high"], [60, 30, 10])[0],
            "state": _pick(rng, {"implemented": 0.65, "approved": 0.1, "draft": 0.08,
                                 "failed": 0.07, "cancelled": 0.10}),
            "planned_start": start, "planned_end": start + timedelta(hours=rng.choice([1, 2, 4, 8])),
        })
    rows["changes"] = changes
    return rows
