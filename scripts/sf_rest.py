"""Small Salesforce REST client for the Gift-to-Ledger demo scripts (same client as the other Riverbend Salesforce demos).

Python 3 standard library only. Every call goes through `sf api request rest`,
so the sf CLI handles authentication and no token or secret touches this project.
"""

from __future__ import annotations

import json
import subprocess
import urllib.parse
from typing import Any

API_VERSION = "v62.0"
BATCH_SIZE = 200


class SalesforceError(RuntimeError):
    """Raised when a Salesforce call fails or returns record-level errors."""


class SalesforceClient:
    def __init__(self, org_alias: str) -> None:
        result = subprocess.run(["sf", "org", "display", "-o", org_alias, "--json"],
                                capture_output=True, text=True, check=False)
        try:
            self.username = json.loads(result.stdout)["result"]["username"]
        except (json.JSONDecodeError, KeyError) as exc:
            raise SalesforceError(f"Could not read org '{org_alias}' from the sf CLI: {result.stderr.strip()}") from exc
        self.org_alias = org_alias

    def _call(self, method: str, path: str, body: Any = None) -> Any:
        url = path if path.startswith("/services/") else f"/services/data/{API_VERSION}{path}"
        command = ["sf", "api", "request", "rest", url, "-X", method, "-o", self.org_alias]
        payload = None
        if body is not None:
            command += ["-b", "-"]
            payload = json.dumps(body)
        result = subprocess.run(command, input=payload, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            raise SalesforceError(f"{method} {url} failed: {result.stdout.strip()[:2000]} {result.stderr.strip()[-500:]}")
        return json.loads(result.stdout) if result.stdout.strip() else None

    def query(self, soql: str) -> list[dict]:
        records: list[dict] = []
        page = self._call("GET", "/query?q=" + urllib.parse.quote(soql))
        records.extend(page["records"])
        while not page["done"]:
            page = self._call("GET", page["nextRecordsUrl"])
            records.extend(page["records"])
        return records

    def _check(self, sobject: str, action: str, records: list[dict], results: list[dict]) -> None:
        failures = [
            (rec.get("Dataset_Id__c") or rec.get("Id"), res["errors"])
            for rec, res in zip(records, results) if not res["success"]
        ]
        if failures:
            lines = "\n".join(f"  {key}: {errs}" for key, errs in failures[:20])
            raise SalesforceError(f"{action} {sobject}: {len(failures)} record(s) failed\n{lines}")

    def upsert(self, sobject: str, records: list[dict], external_id: str = "Dataset_Id__c") -> int:
        """Upsert by external ID in batches of 200. Returns the number of records created."""
        created = 0
        for start in range(0, len(records), BATCH_SIZE):
            batch = [{"attributes": {"type": sobject}, **r} for r in records[start:start + BATCH_SIZE]]
            results = self._call("PATCH", f"/composite/sobjects/{sobject}/{external_id}",
                                 {"allOrNone": False, "records": batch})
            self._check(sobject, "Upsert", batch, results)
            created += sum(1 for r in results if r.get("created"))
        return created


def quote_list(values: list[str]) -> str:
    """Render a SOQL IN list. Values are dataset IDs and Salesforce IDs, escaped anyway."""
    return ",".join("'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'" for v in values)
