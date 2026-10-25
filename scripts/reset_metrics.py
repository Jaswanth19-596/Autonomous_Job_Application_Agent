"""Explicit one-time reset of collected metrics; application records are retained.

Run: python -m scripts.reset_metrics. No LangSmith source traces are deleted.
"""
from pathlib import Path
import sqlite3
from dotenv import load_dotenv
from openpyxl import load_workbook
from utilities.langsmith_metrics import connect

ROOT = Path(__file__).resolve().parents[1]
LEGACY_COLUMNS = {
    "application_elapsed_seconds", "application_started_at", "application_finished_at",
    "application_cost_usd", "application_tool_calls", "llm_call_count", "total_tokens",
    "human_intervention_count", "applied_at", "total_input_tokens", "total_output_tokens",
    "total_cost_usd", "tool_call_count", "node_timings", "retry_count",
}
LEGACY_STATE = {"application_metrics", "application_started_at", "application_elapsed_seconds"}


def clear_workbook(path):
    book = load_workbook(path)
    cleared = 0
    try:
        for sheet in book:
            for cell in sheet[1]:
                if cell.value in LEGACY_COLUMNS:
                    # Clear metric values in place to preserve unrelated columns,
                    # formulas, tables, and formatting. Headers remain for compatibility.
                    for row in range(2, sheet.max_row + 1):
                        target = sheet.cell(row, cell.column)
                        if target.value is not None:
                            target.value = None
                            cleared += 1
        if cleared:
            book.save(path)
    finally:
        book.close()
    return cleared


def clear_checkpoints(path):
    if not path.exists():
        return 0
    import json
    import ormsgpack
    changed = 0
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA secure_delete=ON")
        for rowid, kind, blob in conn.execute("SELECT rowid,type,checkpoint FROM checkpoints").fetchall():
            if kind == "msgpack":
                checkpoint = ormsgpack.unpackb(blob, ext_hook=ormsgpack.Ext, option=ormsgpack.OPT_NON_STR_KEYS)
            elif kind == "json":
                checkpoint = json.loads(blob)
            else:
                raise ValueError(f"Unsupported checkpoint format: {kind}")
            values = checkpoint.get("channel_values", {})
            if LEGACY_STATE.intersection(values):
                for field in LEGACY_STATE:
                    values.pop(field, None)
                new_kind = kind
                new_blob = (ormsgpack.packb(checkpoint, option=ormsgpack.OPT_NON_STR_KEYS)
                            if kind == "msgpack" else json.dumps(checkpoint).encode())
                conn.execute("UPDATE checkpoints SET type=?,checkpoint=? WHERE rowid=?", (new_kind, new_blob, rowid))
                changed += 1
        conn.executemany("DELETE FROM writes WHERE channel=?", [(field,) for field in LEGACY_STATE])
    return changed


def main():
    load_dotenv()
    with connect() as conn:
        conn.execute("DELETE FROM application_metrics")
        conn.execute("DELETE FROM jobs")
        conn.execute("DELETE FROM pending_metrics")
    print("Cleared metrics database")
    for path in (ROOT / "data").glob("*.xlsx"):
        print(f"Cleared {clear_workbook(path)} local metric cells: {path.relative_to(ROOT)}")
    print(f"Cleared metric state in {clear_checkpoints(ROOT / 'my_database.db')} checkpoints")
    for name in ("application_timings.jsonl", "llm_calls.log"):
        path = ROOT / "logs" / name
        if path.exists():
            path.unlink()
            print(f"Removed legacy metrics log: {name}")



if __name__ == "__main__":
    main()
