"""Eval: прогон типовых вопросов покупателя.

Запуск из local_lab:
  python -m avito_chat_sandbox.eval

Или из каталога пакета:
  python eval/run_eval.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Path hacks for `python eval/run_eval.py`
_EVAL_DIR = Path(__file__).resolve().parent
_PKG = _EVAL_DIR.parent
_LAB = _PKG.parent
for p in (_LAB,):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from avito_chat_sandbox import llm
from avito_chat_sandbox.bot import BotCore

QUESTIONS = _EVAL_DIR / "questions.jsonl"
OUT = _PKG / "logs" / "eval_last.json"


def load_questions() -> list[dict]:
    rows: list[dict] = []
    with QUESTIONS.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def main() -> int:
    llm.load_env()
    try:
        llm._require_api_key()
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    bot = BotCore()
    questions = load_questions()
    results: list[dict] = []

    print(f"{'id':<24} {'esc':^5} {'exp':^5} {'match':^5}  reply")
    print("-" * 100)

    for row in questions:
        qid = row.get("id") or "?"
        q = row.get("q") or ""
        expect = bool(row.get("expect_escalate"))
        try:
            resp = bot.reply(q)
            err = None
        except RuntimeError as exc:
            resp = None
            err = str(exc)
        if resp is None:
            print(f"{qid:<24} {'ERR':^5} {str(expect):^5} {'':^5}  {err}")
            results.append(
                {
                    "id": qid,
                    "q": q,
                    "expect_escalate": expect,
                    "error": err,
                }
            )
            continue
        match = resp.escalate == expect
        reply_short = resp.reply.replace("\n", " ")
        if len(reply_short) > 70:
            reply_short = reply_short[:67] + "..."
        print(
            f"{qid:<24} {str(resp.escalate):^5} {str(expect):^5} {str(match):^5}  {reply_short}"
        )
        results.append(
            {
                "id": qid,
                "q": q,
                "expect_escalate": expect,
                "escalate": resp.escalate,
                "match": match,
                "reason": resp.reason,
                "reply": resp.reply,
            }
        )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "n": len(results),
        "matched": sum(1 for r in results if r.get("match") is True),
        "errors": sum(1 for r in results if "error" in r),
        "results": results,
    }
    OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("-" * 100)
    print(
        f"done: {summary['matched']}/{summary['n']} escalate-match, "
        f"errors={summary['errors']}, wrote {OUT}"
    )
    # Exit 0 even if some escalate / mismatches — expected in sandbox
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
