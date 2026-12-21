"""The hand-written "semantic layer": what the schema MEANS to the business.

A database knows column names and types; it does not know that priority 1 is the most
urgent, or what the business calls an "open ticket". The LLM can't guess these, and
guessing wrong produces confident, plausible, wrong SQL. This file is where a human
writes the meaning down once.

Production note: real systems keep this in a data catalog / dbt docs / COMMENT ON
statements and review it like code. A Python module is the simplest honest version.
"""

from sqlintellect.prompting.models import GlossaryEntry

TABLE_DESCRIPTIONS = {
    "users": "People: employees who raise tickets, and support agents who work them (agents have group_id set).",
    "assignment_groups": "Support teams (e.g. Network Operations) that own incidents, requests and assets.",
    "configuration_items": "Tracked IT assets (servers, laptops, applications, network devices, databases) that incidents and changes refer to.",
    "incidents": "Tickets for something broken or degraded. One row per incident. The core fact table for support questions.",
    "incident_slas": "One SLA record per incident: when resolution was due, when it completed, and whether the SLA was breached.",
    "sla_definitions": "Lookup of SLA targets: resolution time allowed per priority level.",
    "requests": "Service requests: a user asking for something (a laptop, access). Parent of request_items.",
    "request_items": "Line items of a request: which catalog item and how many.",
    "catalog_items": "The service catalog: things that can be requested, with typical fulfilment time.",
    "changes": "Planned modifications to infrastructure, with type (standard/normal/emergency), risk and outcome.",
    "hr_cases": "HR service cases raised by employees (relocation, payroll queries...). Only NON-confidential cases are visible to this assistant.",
}

COLUMN_DESCRIPTIONS = {
    ("incidents", "priority"): "1 = critical (most urgent), 2 = high, 3 = medium, 4 = low (least urgent). Lower number = MORE urgent.",
    ("incidents", "state"): "new, in_progress, on_hold are OPEN; resolved, closed are finished.",
    ("incidents", "opened_at"): "When the incident was created.",
    ("incidents", "resolved_at"): "NULL while the incident is still open.",
    ("incidents", "group_id"): "Assignment group the incident is routed to. Can be NULL (unrouted).",
    ("incidents", "assigned_to_id"): "Agent working the incident (users.id). NULL when unassigned.",
    ("incidents", "caller_id"): "The user who reported the incident (users.id).",
    ("incidents", "ci_id"): "Affected asset. NULL for about half of all incidents, so use LEFT JOIN to keep them.",
    ("incident_slas", "breached"): "true if resolved after due_at, or still unresolved past due_at.",
    ("sla_definitions", "target_minutes"): "Minutes allowed to resolve, per priority.",
    ("users", "group_id"): "Set only for support agents; NULL for ordinary employees.",
    ("users", "department"): "Free text with inconsistent casing (e.g. 'Finance' and 'FINANCE'); compare with lower().",
    ("users", "active"): "false for people who have left.",
    ("requests", "state"): "submitted, approved, in_fulfilment are pending; delivered, cancelled are finished.",
    ("changes", "state"): "draft, approved, implemented, failed, cancelled.",
    ("changes", "change_type"): "standard (pre-approved), normal, emergency.",
    ("configuration_items", "environment"): "production, staging, development; can be NULL.",
    ("request_items", "quantity"): "Number of units ordered for this line.",
    ("hr_cases", "case_type"): "Kind of HR case.",
}

# Never show example values for these (personal data, or all-unique free text).
NO_SAMPLES = {("assignment_groups", "description"), ("users", "full_name"), ("users", "email"), ("incidents", "short_description"),
              ("incidents", "number"), ("requests", "number"), ("changes", "number"), ("hr_cases", "summary"),
              ("configuration_items", "name")}

# Tables whose 'name' column is not a lookup list of business entities.
NO_LOOKUP = {"configuration_items"}

GLOSSARY = [
    GlossaryEntry(term="team", aliases=["teams", "group", "groups", "assignment group", "assignment groups"],
                  definition="A team is a row in assignment_groups (use its name column). Incidents link to it via incidents.group_id.",
                  tables=["assignment_groups"], evidence_columns=["assignment_groups.*"]),
    GlossaryEntry(term="open incident", aliases=["open ticket", "open incidents", "open tickets", "backlog", "unresolved", "still open"],
                  definition="state IN ('new','in_progress','on_hold') (equivalently resolved_at IS NULL).", tables=["incidents"],
                  evidence_columns=["incidents.state", "incidents.resolved_at"]),
    GlossaryEntry(term="finished incident", aliases=["resolved incident", "closed incident", "completed"],
                  definition="state IN ('resolved','closed').", tables=["incidents"],
                  evidence_columns=["incidents.state", "incidents.resolved_at"]),
    GlossaryEntry(term="breached SLA", aliases=["sla breach", "breached", "breaches", "missed sla", "sla violation"],
                  definition="incident_slas.breached = true. Join incident_slas.incident_id = incidents.id to group by incident attributes.",
                  tables=["incident_slas", "incidents"],
                  evidence_columns=["incident_slas.breached", "incident_slas.due_at"]),
    GlossaryEntry(term="high priority", aliases=["urgent", "important"],
                  definition="priority IN (1, 2). Remember priority 1 is the MOST urgent.", tables=["incidents"],
                  evidence_columns=["incidents.priority"]),
    GlossaryEntry(term="critical", aliases=["p1", "priority 1", "sev1"], definition="priority = 1.", tables=["incidents"],
                  evidence_columns=["incidents.priority"]),
    GlossaryEntry(term="resolution time", aliases=["time to resolve", "mttr", "how long to resolve", "resolve time"],
                  definition="resolved_at - opened_at, only for incidents where resolved_at IS NOT NULL. For hours: EXTRACT(EPOCH FROM (resolved_at - opened_at)) / 3600.",
                  tables=["incidents"], evidence_columns=["incidents.resolved_at"]),
    GlossaryEntry(term="unassigned", aliases=["not assigned", "nobody assigned"], definition="assigned_to_id IS NULL.", tables=["incidents"],
                  evidence_columns=["incidents.assigned_to_id"]),
    GlossaryEntry(term="agent", aliases=["support agent", "engineer", "technician"],
                  definition="A user with users.group_id IS NOT NULL.", tables=["users", "assignment_groups"],
                  evidence_columns=["users.group_id", "incidents.assigned_to_id"]),
    GlossaryEntry(term="pending request", aliases=["pending requests", "open request", "open requests"],
                  definition="requests.state IN ('submitted','approved','in_fulfilment').", tables=["requests"],
                  evidence_columns=["requests.state", "requests.closed_at"]),
    GlossaryEntry(term="failed change", aliases=["failed changes", "change failure"], definition="changes.state = 'failed'.", tables=["changes"],
                  evidence_columns=["changes.state"]),
    GlossaryEntry(term="production", aliases=["prod"], definition="configuration_items.environment = 'production'.", tables=["configuration_items"],
                  evidence_columns=["configuration_items.environment"]),
    GlossaryEntry(term="active user", aliases=["current employee", "current staff"], definition="users.active = true.", tables=["users"],
                  evidence_columns=["users.active"]),
]

# Genuinely undecided business terms: the right response is to ASK, not to guess.
AMBIGUOUS = [
    GlossaryEntry(term="recent", aliases=["recently", "lately"], definition="No agreed window.",
                  interpretations=["last 7 days", "last 30 days", "last 90 days"], tables=[]),
    GlossaryEntry(term="best team", aliases=["top team", "worst team", "best performing", "worst performing", "best group", "top group",
                                             "best performing team", "worst group", "most effective"],
                  definition="No agreed performance metric.",
                  interpretations=["fewest breached SLAs / lowest breach rate", "fastest average resolution time", "most incidents resolved"],
                  tables=["incidents", "incident_slas", "assignment_groups"]),
    GlossaryEntry(term="slow", aliases=["slowest", "taking too long", "fast", "fastest"], definition="No agreed measure of speed.",
                  interpretations=["longest resolution time in absolute hours", "longest relative to the SLA target", "oldest still-open incidents"],
                  tables=["incidents"]),
    GlossaryEntry(term="busy", aliases=["busiest", "workload", "overloaded"], definition="No agreed measure of load.",
                  interpretations=["most incidents ever received", "most currently open incidents", "most incidents per agent"],
                  tables=["incidents", "assignment_groups"]),
]
