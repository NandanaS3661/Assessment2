"""Use case (b): plain-language explanation of the logged-in customer's recent transactions,
implemented with Azure OpenAI FUNCTION (TOOL) CALLING.

The model never receives transaction data up front. It must REQUEST
get_recent_transactions(account_id, limit). Our code then:
  1. checks the tool name is on the allow-list and validates the arguments,
  2. verifies the authenticated caller OWNS the account (account-service returns 403 otherwise),
  3. fetches the data from transaction-service with the caller's identity,
  4. minimises / masks it, and returns it to the model as the tool result.
A request for someone else's account is refused at step 2 even if the model was tricked into asking.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Optional

from pydantic import BaseModel, Field, ValidationError

from . import prompts
from .common import ApiError, CurrentUser, call_service
from .config import settings
from .guardrails import check_output, mask_pii
from .llm import Usage, llm, parse_json

logger = logging.getLogger("explainer")

TOOLS = [{
    "type": "function",
    "function": {
        "name": "get_recent_transactions",
        "description": "Fetch the most recent transactions (newest first) for ONE account that belongs to the "
                       "authenticated customer. Returns date, type, direction, amount, running balance and description.",
        "parameters": {
            "type": "object",
            "properties": {
                "account_id": {"type": "string", "description": "The account id (UUID) from the customer's account list."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "description": "How many transactions (1-10)."},
            },
            "required": ["account_id"],
            "additionalProperties": False,
        },
    },
}]
ALLOWED_TOOLS = {"get_recent_transactions"}


class ToolArgs(BaseModel):
    account_id: str = Field(min_length=8, max_length=64)
    limit: int = Field(default=3, ge=1, le=10)


class Explanation(BaseModel):
    answer: str = Field(min_length=1, max_length=4000)
    highlights: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)


def _mask_acct(n: str) -> str:
    return f"XXXXXX{n[-4:]}" if n else ""


async def list_my_accounts(user: CurrentUser) -> list[dict]:
    accts = await call_service("GET", f"{settings.account_url}/accounts", user=user)
    return [{"account_id": a["id"], "type": a["account_type"], "number": _mask_acct(a["account_number"]),
             "nickname": a.get("nickname", "")} for a in accts]


async def get_recent_transactions(user: CurrentUser, account_id: str, limit: int) -> dict:
    # ownership check - account-service enforces it and answers 403 for another customer's account
    acct = await call_service("GET", f"{settings.account_url}/accounts/{account_id}", user=user)
    if acct["user_id"] != user.user_id:   # defence in depth (admins are not allowed to use the tool on others either)
        raise ApiError(403, "FORBIDDEN", "Tool access denied: account does not belong to the caller")
    st = await call_service("GET", f"{settings.transaction_url}/accounts/{account_id}/statement",
                            user=user, params={"limit": limit})
    rows = []
    for e in st["entries"][:limit]:
        desc, _ = mask_pii(e.get("description", ""))
        rows.append({"date": e["created_at"][:16].replace("T", " "), "type": e["type"], "direction": e["direction"],
                     "amount_inr": e["amount"], "balance_after_inr": e["running_balance"],
                     "counterparty": e.get("counterparty_name") or "", "counterparty_account": e.get("counterparty_account") or "",
                     "description": desc})
    return {"account": {"type": acct["account_type"], "number": _mask_acct(acct["account_number"]),
                        "current_balance_inr": acct["balance"]}, "transactions": rows, "count": len(rows)}


async def explain(user: CurrentUser, request_text: str, account_id: Optional[str], count: int,
                  usage: Optional[Usage] = None) -> dict[str, Any]:
    usage = usage or Usage()
    t0 = time.perf_counter()
    tpl = prompts.load(settings.txn_template)
    accounts = await list_my_accounts(user)
    if not accounts:
        return {"outcome": "no_accounts", "answer": "You don't have any accounts yet, so there are no transactions to explain.",
                "tool_calls": [], "usage": usage.as_dict(), "template": tpl.key, "template_version": tpl.version,
                "confidence": 1.0, "latency_ms": 0}
    selected = account_id or accounts[0]["account_id"]
    messages = tpl.render(accounts=json.dumps(accounts), selected_account=selected, count=count, request=request_text)
    trace: list[dict] = []
    tool_choice: Any = "auto"
    final = None
    for round_no in range(4):
        res = await llm.chat(messages, usage, temperature=settings.txn_temperature, top_p=settings.txn_top_p,
                             max_tokens=settings.txn_max_output_tokens, json_mode=False, tools=TOOLS,
                             tool_choice=tool_choice, label=f"explain:round{round_no + 1}")
        if res.tool_calls:
            messages.append({"role": "assistant", "content": res.content or None, "tool_calls": [
                {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                for tc in res.tool_calls]})
            for tc in res.tool_calls:
                entry = {"tool": tc.function.name, "arguments": tc.function.arguments, "round": round_no + 1}
                try:
                    if tc.function.name not in ALLOWED_TOOLS:
                        raise ApiError(403, "TOOL_NOT_ALLOWED", f"Tool {tc.function.name} is not allowed")
                    args = ToolArgs.model_validate(json.loads(tc.function.arguments or "{}"))
                    data = await get_recent_transactions(user, args.account_id, args.limit)
                    entry.update(status="executed", ownership_verified=True, rows_returned=data["count"])
                    content = json.dumps(data)
                except (ValidationError, json.JSONDecodeError) as exc:
                    entry.update(status="invalid_arguments", error=str(exc)[:200])
                    content = json.dumps({"error": "invalid arguments"})
                except ApiError as exc:
                    entry.update(status="denied" if exc.status_code in (403, 404) else "error",
                                 ownership_verified=False, error=str(exc.detail))
                    logger.warning("tool call denied", extra={"extra_fields": {"tool": tc.function.name, "reason": str(exc.detail)}})
                    content = json.dumps({"error": "access denied: you can only view your own accounts"})
                trace.append(entry)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": content})
            tool_choice = "auto"
            continue
        if not trace and round_no == 0:
            # the model answered without asking for data -> force the tool so the answer is grounded in real data
            tool_choice = {"type": "function", "function": {"name": "get_recent_transactions"}}
            continue
        final = res.content
        break

    denied = any(t["status"] == "denied" for t in trace)
    executed = any(t["status"] == "executed" for t in trace)
    parsed: Optional[Explanation] = None
    try:
        parsed = Explanation.model_validate(parse_json(final or ""))
        json_valid = True
    except Exception:
        json_valid = False
    if denied and not executed:
        outcome, answer, conf = "tool_denied", ("I can only explain transactions on your own accounts. "
                                                "Access to that account was denied."), 1.0
    elif not executed:
        outcome, answer, conf = "no_data", "I couldn't retrieve your transactions right now. Please try again.", 0.0
    else:
        outcome = "answered"
        answer = parsed.answer if parsed else (final or "")
        conf = parsed.confidence if parsed else 0.6
    answer, out_flags = check_output(answer)
    return {"outcome": outcome, "answer": answer, "highlights": parsed.highlights if parsed and executed else [],
            "confidence": conf, "json_valid": json_valid, "tool_calls": trace, "account_id": selected,
            "template": tpl.key, "template_version": tpl.version, "output_flags": out_flags,
            "parameters": {"temperature": settings.txn_temperature, "top_p": settings.txn_top_p,
                           "max_tokens": settings.txn_max_output_tokens},
            "usage": usage.as_dict(), "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
