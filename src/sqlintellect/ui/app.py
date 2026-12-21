"""SQLIntellect: the Streamlit front end.

Run the API first:   uv run uvicorn sqlintellect.api.app:app_factory --factory
Then this:           uv run streamlit run src/sqlintellect/ui/app.py

Streamlit re-runs this whole script on every click, so anything that must survive a click
lives in `st.session_state`. Callbacks (`on_click`) run BEFORE the re-run, which is why
the ask/feedback actions are callbacks: they set state, then the page redraws from it.
"""

from __future__ import annotations

import os

import streamlit as st

from sqlintellect.ui.client import APIClient, APIError
from sqlintellect.ui.safe_text import md_escape as esc  # every string the page did not write itself

BAND = {"high": ("🟢", "High"), "medium": ("🟡", "Medium"), "low": ("🔴", "Low"), "unverified": ("⚪", "Unverified")}
SEVERITY_ICON = {"critical": "🔴", "major": "🟠", "minor": "🟡", "info": "⚪"}
SEVERITY_ORDER = {"critical": 0, "major": 1, "minor": 2, "info": 3}

st.set_page_config(page_title="SQLIntellect", page_icon="🛡️", layout="wide")


@st.cache_resource
def api() -> APIClient:
    return APIClient(os.environ.get("API_BASE_URL", "http://localhost:8000"), os.environ.get("API_KEY", ""))


def _ss(key, default=None):
    return st.session_state.get(key, default)


# ---------------------------------------------------------------- actions (callbacks)

def run_query(**kw) -> None:
    st.session_state.error = ""
    try:
        st.session_state.result = api().query(**kw)
        st.session_state.selected_history = None
        st.session_state.flash = ""
    except APIError as err:
        st.session_state.error = {429: "Slow down: too many questions. ", 503: "The server is busy. ",
                                  502: "The language model did not respond. "}.get(err.status, "") + esc(err.detail)


def ask_clicked() -> None:
    q = (_ss("question") or "").strip()
    if q:
        run_query(question=q, verify=_ss("verify", True))


def pick_interpretation(interpretation: str) -> None:
    base = (_ss("result") or {}).get("question") or _ss("question", "")
    st.session_state.question = f"{base} ({interpretation})"
    run_query(question=st.session_state.question, verify=_ss("verify", True))


def run_edited(result_id: int, sql: str | None = None) -> None:
    # Read the text box NOW, from session_state. Values passed through `args=` are bound when the
    # page was last DRAWN, so they would be the SQL from before the user's edit (a bug the
    # headless test caught: the "edited" run silently re-ran the original).
    run_query(sql=sql if sql is not None else st.session_state[f"edit_{result_id}"], parent_id=result_id)


def send_feedback(result_id: int, verdict: str, with_correction: bool = False) -> None:
    corrected_sql = st.session_state.get(f"fix_{result_id}") if with_correction else None  # read at click time, see run_edited
    try:
        api().feedback(result_id, verdict, corrected_sql)
        st.session_state.flash = "Thanks. Recorded for review; nothing changes until a human approves it."
    except APIError as err:
        st.session_state.flash = f"Feedback not accepted: {esc(err.detail)}"


# ---------------------------------------------------------------- rendering

def render_confidence(c: dict) -> None:
    icon, label = BAND[c["band"]]
    score = "n/a" if c["score"] is None else f"{c['score']:.2f}"
    st.markdown(f"### {icon} Confidence: {label} ({score})")
    st.caption("An estimate from independent checks, not a guarantee. The model's own confidence "
               f"({c.get('model_self_confidence')}) is shown for contrast and is not used.")
    if c.get("capped_by"):
        st.warning("Score capped by: " + ", ".join(c["capped_by"]))
    findings = sorted((f for s in c["signals"] for f in s["findings"] if f["severity"] != "info"),
                      key=lambda f: SEVERITY_ORDER[f["severity"]])
    for f in findings:
        st.markdown(f"{SEVERITY_ICON[f['severity']]} **{f['code']}**: {esc(f['message'])}")
    with st.expander("Breakdown by check"):
        for s in c["signals"]:
            if not s["applicable"] or s["score"] is None:
                st.markdown(f"**{s['name']}**: not applicable. {esc(s['summary'])}")
            else:
                st.progress(min(max(s["score"], 0.0), 1.0),
                            text=f"{s['name']}: {s['score']:.2f} (weight {s['weight']:.2f}, {s['elapsed_ms']:.0f} ms)")
                st.caption(esc(s["summary"]))
            if s["name"] == "back_translation" and s["evidence"].get("back_translated_question"):
                st.caption(f"The SQL, translated back to English: “{esc(s['evidence']['back_translated_question'])}”")
            if s["name"] == "agreement" and s["evidence"].get("alternative_sql"):
                st.caption("An independent second attempt wrote:")
                st.code(s["evidence"]["alternative_sql"], language="sql")


def render_guardrails(v: dict | None) -> None:
    if not v:
        return
    failed = [r for r in v["results"] if not r["passed"]]
    if failed:
        st.error("**Blocked by guardrails**")
        for r in failed:
            st.markdown(f"- `{r['rule']}`: {esc(r['reason'])}")
    for note in v["notes"]:
        st.info(f"Guardrail rewrite: {esc(note)}")
    with st.expander("All guardrail checks"):
        st.markdown("\n".join(f"- {'✅' if r['passed'] else '❌'} `{r['rule']}`" for r in v["results"]))
        if v.get("explain_cost") is not None:
            st.caption(f"Planner cost estimate: {v['explain_cost']:,.0f}")


def render_result(r: dict) -> None:
    status = r["status"]
    if status == "clarification":
        st.info(f"**I need to know what you mean.** {esc(r['clarifying_question'])}")
        for i in r["interpretations"]:
            st.button(esc(i), key=f"interp_{r['id']}_{i}", on_click=pick_interpretation, args=(i,))
        return
    if status == "cannot_answer":
        st.warning("The database can't answer that question. " + esc(r["explanation"]))
        return

    if r["source"] == "user":
        st.caption("Ran your edited SQL through the same guardrails as model-written SQL.")
    if r["explanation"] and status == "ok":
        st.markdown(f"**{esc(r['explanation'])}**")

    if status == "ok" and r["execution"]:
        ex = r["execution"]
        st.dataframe({c: [row[i] for row in ex["rows"]] for i, c in enumerate(ex["columns"])}, width="stretch")
        st.caption(f"{ex['row_count']} row(s){' (truncated)' if ex['truncated'] else ''}, {ex['elapsed_ms']} ms")
    if r["error"]:
        st.error(esc(r["error"]))
    render_guardrails(r["validation"])
    if r.get("confidence"):
        render_confidence(r["confidence"])

    sql = r["sql"] or ""
    if sql:
        st.markdown("**SQL**")
        st.code(sql, language="sql")
        if r["executed_sql"] and r["executed_sql"] != sql:
            with st.expander("SQL that actually ran (rewritten by the guardrails)"):
                st.code(r["executed_sql"], language="sql")
        with st.expander("Edit and re-run the SQL"):
            st.caption("Edited SQL is checked by every guardrail again, exactly like model-written SQL.")
            st.text_area("SQL", value=sql, key=f"edit_{r['id']}", height=140, label_visibility="collapsed")
            st.button("Run edited SQL", key=f"run_{r['id']}", on_click=run_edited, args=(r["id"],))

    st.divider()
    left, right, _ = st.columns([1, 1, 6])
    left.button("👍 Correct", key=f"up_{r['id']}", on_click=send_feedback, args=(r["id"], "correct"))
    right.button("👎 Wrong", key=f"down_{r['id']}", on_click=send_feedback, args=(r["id"], "incorrect"))
    with st.expander("It's wrong: suggest the right SQL (optional)"):
        st.text_area("Correct SQL", value=r.get("executed_sql") or sql, key=f"fix_{r['id']}", height=120)
        st.button("Send correction", key=f"send_{r['id']}", on_click=send_feedback, args=(r["id"], "incorrect", True))
    if _ss("flash"):
        st.success(st.session_state.flash)


def render_history_item(h: dict) -> None:
    icon, label = BAND.get(h["band"] or "unverified")
    st.subheader(f"History #{h['id']}")
    st.markdown(f"**{esc(h['question']) or '(edited SQL)'}**  \nstatus `{h['status']}` · {icon} {label}"
                f"{'' if h['confidence'] is None else f' ({h['confidence']:.2f})'} · feedback: {h['feedback'] or 'none'}")
    if h["sql"]:
        st.code(h["sql"], language="sql")
        st.button("Re-run this SQL", key=f"rerun_{h['id']}", on_click=run_edited, args=(h["id"], h["sql"]))
    for f in h["findings"]:
        st.markdown(f"{SEVERITY_ICON[f['severity']]} **{f['code']}**: {esc(f['message'])}")
    st.caption("Result rows are not stored; re-running shows them again.")


def select_history(i: int) -> None:
    st.session_state.selected_history = i


# ---------------------------------------------------------------- page

st.title("🛡️ SQLIntellect")
st.caption("Ask questions about the IT service-management data. Every query passes safety guardrails, "
           "and every answer shows how far to trust it.")

with st.sidebar:
    if not api().health():
        st.error("The API is not reachable. Start it with:\n\n`uv run uvicorn sqlintellect.api.app:app_factory --factory`")
        st.stop()
    st.success("API connected")
    st.header("History")
    try:
        items = api().history()
    except APIError as err:
        items = []
        st.error(esc(err.detail))
    st.session_state["_history"] = {h["id"]: h for h in items}
    for h in items:
        icon = BAND.get(h["band"] or "unverified")[0]
        label = f"{icon} #{h['id']} {esc((h['question'] or 'edited SQL')[:34])}"
        st.button(label, key=f"hist_{h['id']}", on_click=select_history, args=(h["id"],), width="stretch")
    with st.expander("Tables you can ask about"):
        try:
            for t in api().schema()["tables"]:
                st.markdown(f"**{esc(t['name'])}**: {esc(t['description'])}")
        except APIError as err:
            st.error(esc(err.detail))

st.text_input("Your question", key="question", placeholder="How many open incidents does each team have?")
c1, c2 = st.columns([1, 5])
c1.button("Ask", type="primary", on_click=ask_clicked)
c2.checkbox("Run hallucination checks (slower, shows confidence)", value=True, key="verify")

if _ss("error"):
    st.error(st.session_state.error)
sel = _ss("selected_history")
if sel and sel in _ss("_history", {}):
    render_history_item(st.session_state["_history"][sel])
elif _ss("result"):
    render_result(st.session_state.result)
