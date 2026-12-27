#!/usr/bin/env python3
"""Stands in for Claude Code in the rehearsal, so that nothing is spent (#975).

The verifier's review asks its model by running ``claude``. This program is put
first on the PATH, answers in the same form, and asks nobody. It finds a fault
in the finished counter, whose own test passes, so the rehearsal can see that
such a fault is kept and does not hold the work up. Each question is written to
the folder named by ``REHEARSAL_QUESTIONS``.
"""

import json
import os
import sys
import uuid
from pathlib import Path

question = sys.stdin.read()
asked = Path(os.environ["REHEARSAL_QUESTIONS"])
asked.mkdir(parents=True, exist_ok=True)
(asked / f"{uuid.uuid4()}.txt").write_text(question)

answer = (
    "CRITERION 1\n   CODE: it does.\n✅ CRITERION 1: met\n\nVALIDATION RESULT: PASS"
)
if "return len(parse(text))" in question:
    answer = (
        "❌ CRITERION 1: count('a,b,c') is 3\n   SEVERITY: MINOR\n"
        "   EVIDENCE: counter.py:5\n   QUOTE: `return len(parse(text))`\n"
        "   EXPLANATION: made up for the rehearsal.\n"
        "   REMEDIATION: none is needed.\n\nVALIDATION RESULT: FAIL"
    )
counts = {"inputTokens": 1, "outputTokens": 1, "costUSD": 0.0}
print(
    json.dumps(
        {
            "type": "result",
            "is_error": False,
            "result": answer,
            "session_id": str(uuid.uuid4()),
            "modelUsage": {"stand-in": counts},
        }
    )
)
