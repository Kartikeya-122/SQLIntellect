"""Few-shot example pool. Every SQL here is executed against the real database in
tests/test_prompting_integration.py, so the model is never taught a broken pattern.

Each example demonstrates a *trap* in this schema, not just syntax:
  open-state filters, the breached flag join, priority direction, LEFT JOIN for the
  optional ci_id, dates anchored on the data's "today", and when to ask for clarification.
"""

from sqlintellect.prompting.models import FewShotExample, SQLDraft


def _ex(question: str, reasoning: str, sql: str, tables: list[str], explanation: str) -> FewShotExample:
    return FewShotExample(question=question, tables=tables, draft=SQLDraft(
        reasoning=reasoning, needs_clarification=False, sql=" ".join(sql.split()), tables_used=tables,
        explanation=explanation, confidence=0.9))


EXAMPLES: list[FewShotExample] = [
    _ex("How many open incidents does each assignment group have?",
        "Open means state in new/in_progress/on_hold. Join incidents to assignment_groups on group_id.",
        """SELECT ag.name AS assignment_group, COUNT(*) AS open_incidents
           FROM incidents i JOIN assignment_groups ag ON ag.id = i.group_id
           WHERE i.state IN ('new','in_progress','on_hold')
           GROUP BY ag.name ORDER BY open_incidents DESC""",
        ["incidents", "assignment_groups"],
        "Number of currently open incidents for each team, largest first."),
    _ex("Which 5 assignment groups have the most breached SLAs?",
        "Breaches live in incident_slas.breached; join to incidents for the group, then to assignment_groups for the name.",
        """SELECT ag.name AS assignment_group, COUNT(*) AS breached_slas
           FROM incident_slas s
           JOIN incidents i ON i.id = s.incident_id
           JOIN assignment_groups ag ON ag.id = i.group_id
           WHERE s.breached = true
           GROUP BY ag.name ORDER BY breached_slas DESC LIMIT 5""",
        ["incident_slas", "incidents", "assignment_groups"],
        "The five teams with the most incidents that missed their SLA."),
    _ex("What is the average resolution time in hours for critical incidents, per month in 2026?",
        "Critical is priority 1. Resolution time only exists for resolved incidents (resolved_at not null). Group by month with date_trunc.",
        """SELECT date_trunc('month', opened_at)::date AS month,
                  ROUND(AVG(EXTRACT(EPOCH FROM (resolved_at - opened_at)) / 3600)::numeric, 1) AS avg_hours
           FROM incidents
           WHERE priority = 1 AND resolved_at IS NOT NULL AND opened_at >= DATE '2026-01-01'
           GROUP BY 1 ORDER BY 1""",
        ["incidents"],
        "Average hours to resolve priority 1 incidents, month by month in 2026."),
    _ex("List support agents who have never been assigned an incident.",
        "An agent is a user with group_id set. Anti-join: agents with no incident pointing at them via assigned_to_id. NOT EXISTS is clearer than LEFT JOIN ... IS NULL.",
        """SELECT u.id, u.full_name FROM users u
           WHERE u.group_id IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM incidents i WHERE i.assigned_to_id = u.id)
           ORDER BY u.id LIMIT 50""",
        ["users", "incidents"],
        "Support agents who have no incidents assigned to them."),
    _ex("What are the most requested catalog items by total quantity?",
        "Quantity lives on request_items; join to catalog_items for the name and sum the quantity.",
        """SELECT c.name AS catalog_item, SUM(ri.quantity) AS total_quantity
           FROM request_items ri JOIN catalog_items c ON c.id = ri.catalog_item_id
           GROUP BY c.name ORDER BY total_quantity DESC LIMIT 10""",
        ["request_items", "catalog_items"],
        "Catalog items ranked by the total number of units requested."),
    _ex("How many incidents are there per configuration item type, including incidents with no configuration item?",
        "ci_id is NULL for many incidents, so an inner join would silently drop them. Use LEFT JOIN and COALESCE the label.",
        """SELECT COALESCE(ci.ci_type, 'no CI') AS ci_type, COUNT(*) AS incidents
           FROM incidents i LEFT JOIN configuration_items ci ON ci.id = i.ci_id
           GROUP BY 1 ORDER BY incidents DESC""",
        ["incidents", "configuration_items"],
        "Incident counts per asset type, with incidents that have no asset shown as 'no CI'."),
    _ex("Show unassigned high priority incidents opened in the last 7 days.",
        "High priority is priority 1 or 2. Relative dates are measured from the data's latest date {as_of}, not the real clock.",
        """SELECT number, priority, state, opened_at FROM incidents
           WHERE assigned_to_id IS NULL AND priority IN (1, 2)
             AND opened_at >= DATE '{as_of}' - INTERVAL '7 days'
           ORDER BY opened_at DESC LIMIT 100""",
        ["incidents"],
        "Priority 1-2 incidents from the last 7 days that nobody is working on yet."),
    _ex("How many changes failed, by risk level?",
        "Failed means changes.state = 'failed'. Group by risk.",
        """SELECT risk, COUNT(*) AS failed_changes FROM changes
           WHERE state = 'failed' GROUP BY risk ORDER BY failed_changes DESC""",
        ["changes"],
        "How many changes failed, split by their risk level."),
    FewShotExample(
        question="Which team is performing best?", tables=["incidents", "incident_slas", "assignment_groups"],
        draft=SQLDraft(
            reasoning="'Performing best' has no agreed metric: several materially different answers exist, so ask instead of guessing.",
            needs_clarification=True,
            clarifying_question="What does 'best' mean for a team?",
            interpretations=["Lowest SLA breach rate", "Fastest average resolution time", "Most incidents resolved"],
            sql="", tables_used=[], confidence=0.0)),
    FewShotExample(
        question="What was the average temperature in the server room?", tables=[],
        draft=SQLDraft(
            reasoning="The database has no temperature or facilities data, so the question cannot be answered from it.",
            needs_clarification=False, sql="", tables_used=[], confidence=0.0,
            explanation="The database has no temperature data, so this cannot be answered.")),
]


def render_sql(example: FewShotExample, as_of: str) -> FewShotExample:
    """Fill the {as_of} placeholder so examples use the dataset's real 'today'."""
    return example.model_copy(update={"draft": example.draft.model_copy(update={
        "sql": example.draft.sql.replace("{as_of}", as_of),
        "reasoning": example.draft.reasoning.replace("{as_of}", as_of)})})
