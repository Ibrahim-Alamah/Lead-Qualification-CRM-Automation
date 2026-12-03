"""
JSONL TraceWriter (app/governance/trace_writer.py).

Produces one clean, isolated JSONL trace file per agent run_id:
- Each event is serialized as a single valid JSON line with run_id, seq, timestamp, event_type,
  and sanitized payload (strictly redacting API keys, signatures, nonces, jtis, approval tokens).
- Atomic line append with flush + fsync and error resilience so write failures never corrupt
  existing JSONL lines or crash unauthorized-write guards.
- Supports reading and validating JSONL trace files for auditing and Capstone deliverables.
"""

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from app.governance.audit_log import sanitize_payload


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JSONLTraceWriter:
    """Isolated per-run JSONL trace writer and reader."""

    def __init__(self, traces_dir: Union[str, Path], run_id: str, filename: Optional[str] = None):
        self.traces_dir = Path(traces_dir)
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        safe_run = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in run_id)
        self.trace_path = self.traces_dir / (filename or f"{safe_run}.jsonl")
        self._lock = threading.Lock()
        self._seq: int = 0
        self.write_errors: int = 0

    def write_event(
        self,
        event_type: str,
        payload: Optional[Dict[str, Any]] = None,
        *,
        is_mock: bool = False,
        status: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Append one sanitized JSONL line for this run_id.
        Returns the written record, or None if an I/O error occurred (recorded in write_errors).
        """
        with self._lock:
            self._seq += 1
            record: Dict[str, Any] = {
                "run_id": self.run_id,
                "seq": self._seq,
                "timestamp": _utc_now(),
                "event_type": event_type,
                "is_mock": is_mock,
            }
            if status is not None:
                record["status"] = status
            if payload is not None:
                record["payload"] = sanitize_payload(payload)

            line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            encoded = line.encode("utf-8")

            try:
                fd = os.open(
                    str(self.trace_path),
                    os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                    0o644,
                )
                try:
                    os.write(fd, encoded)
                    os.fsync(fd)
                finally:
                    os.close(fd)
                return record
            except OSError:
                self.write_errors += 1
                return None

    @staticmethod
    def read_trace(trace_path: Union[str, Path]) -> List[Dict[str, Any]]:
        """Read and parse a JSONL trace file, validating every non-empty line is valid JSON."""
        path = Path(trace_path)
        if not path.exists():
            return []
        events: List[Dict[str, Any]] = []
        with open(path, "r", encoding="utf-8") as f:
            for line_no, raw_line in enumerate(f, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    obj = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Corrupted JSONL at {path}:{line_no}") from exc
                events.append(obj)
        return events
