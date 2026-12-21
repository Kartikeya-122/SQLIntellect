"""Deterministic synthetic SENSITIVE data (Phase 6): compensation and HR cases.

Kept separate from generator.py so the ITSM data (and every Phase 5 eval number) is
byte-identical whether or not these tables exist.
"""

from __future__ import annotations

import random
from datetime import timedelta

from faker import Faker

from sqlintellect.datagen.generator import NOW, START, Rows

CASE_TYPES = {"relocation": 0.25, "payroll_query": 0.30, "grievance": 0.15, "disciplinary": 0.10, "medical_leave": 0.20}
CONFIDENTIAL = {"grievance", "disciplinary", "medical_leave"}
SUMMARIES = {
    "relocation": ["Moving to the {loc} office", "Relocation package question for {loc}"],
    "payroll_query": ["Overtime missing from last payslip", "Tax code looks wrong", "Expense reimbursement delayed"],
    "grievance": ["Complaint about manager conduct", "Dispute over denied leave"],
    "disciplinary": ["Repeated policy violation", "Formal warning for misconduct"],
    "medical_leave": ["Long-term sick leave", "Phased return after surgery"],
}
LOCS = ["London", "Pune", "Austin", "Berlin", "Singapore", "Toronto"]


def generate_sensitive(user_ids: list[int], seed: int = 42, n_cases: int = 300) -> Rows:
    rng = random.Random(seed + 6)
    fake = Faker("en_GB")
    fake.seed_instance(seed + 6)
    comp = [{"user_id": u, "annual_salary": round(rng.uniform(28_000, 160_000), 2),
             "bonus_pct": round(rng.choice([0, 0, 2.5, 5, 7.5, 10, 15]), 1),
             "bank_account": fake.iban(), "performance_rating": rng.choices([1, 2, 3, 4, 5], [5, 15, 45, 25, 10])[0]}
            for u in user_ids]
    cases = []
    span = int((NOW - START).total_seconds())
    for i in range(1, n_cases + 1):
        ct = rng.choices(list(CASE_TYPES), list(CASE_TYPES.values()))[0]
        cases.append({"id": i, "user_id": rng.choice(user_ids), "case_type": ct, "confidential": ct in CONFIDENTIAL,
                      "opened_at": START + timedelta(seconds=rng.randrange(span)),
                      "summary": rng.choice(SUMMARIES[ct]).format(loc=rng.choice(LOCS))})
    return {"employee_compensation": comp, "hr_cases": cases}
