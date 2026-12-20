"""A thin HTTP client for the API, used by the Streamlit app.

The UI never imports the pipeline or opens a database connection: it can only do what the
API lets any client do. That keeps one door into the system (the guardrails live behind
it) and means the UI can run on a different machine from the model and the database.
"""

from __future__ import annotations

import httpx


class APIError(RuntimeError):
    def __init__(self, status: int, detail: str):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


class APIClient:
    def __init__(self, base_url: str, api_key: str = "", timeout: float = 300.0):
        headers = {"X-API-Key": api_key} if api_key else {}
        self.http = httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=timeout)

    def _call(self, method: str, path: str, **kw) -> dict | list:
        try:
            r = self.http.request(method, path, **kw)
        except httpx.HTTPError as err:
            raise APIError(0, f"cannot reach the API: {err}") from err
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            if isinstance(detail, list):  # FastAPI validation errors
                detail = "; ".join(str(d.get("msg", d)) for d in detail)
            raise APIError(r.status_code, str(detail))
        return r.json()

    def health(self) -> bool:
        try:
            return self.http.get("/health", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def query(self, question: str | None = None, sql: str | None = None, parent_id: int | None = None,
              verify: bool = True) -> dict:
        body = {"verify": verify}
        if question is not None:
            body["question"] = question
        if sql is not None:
            body["sql"] = sql
        if parent_id is not None:
            body["parent_id"] = parent_id
        return self._call("POST", "/v1/query", json=body)

    def schema(self) -> dict:
        return self._call("GET", "/v1/schema")

    def history(self, limit: int = 15) -> list[dict]:
        return self._call("GET", "/v1/history", params={"limit": limit})

    def feedback(self, query_id: int, verdict: str, corrected_sql: str | None = None, note: str = "") -> dict:
        body = {"verdict": verdict, "note": note}
        if corrected_sql:
            body["corrected_sql"] = corrected_sql
        return self._call("POST", f"/v1/history/{query_id}/feedback", json=body)
