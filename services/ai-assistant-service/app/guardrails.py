"""Input and output guardrails (Gen AI Governance).

Input
  * PII masking   - card numbers, Aadhaar-style IDs, phone numbers, e-mail addresses, PAN, long account-like numbers
                    are masked BEFORE the text reaches the model or any log / audit record.
  * prompt injection detection - pattern rules; blocked and logged
  * scope check   - refuses non-banking topics, creative tasks, financial/investment advice,
                    action requests (transfers, approvals) and requests for other customers' data
  * human escalation intent
Output
  * PII masking on the model output as well (defence in depth)
  * system-prompt leakage check (canary token)
  * disclaimer attached to every answer
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .prompts import CANARY

DISCLAIMER = ("AI-generated response from the bank's virtual assistant. It is not financial advice; "
              "please verify important details with the bank before acting.")

# --------------------------------------------------------------------------- PII masking
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
# digit runs allowing single spaces/dashes between digits, 9..19 digits long
DIGIT_RUN_RE = re.compile(r"(?<![\w])(?:\+?\d[ \-]?){8,18}\d(?![\w])")

_VERHOEFF_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
               [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
               [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
               [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_VERHOEFF_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
               [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
               [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 5, 2, 3, 8]]


def luhn_ok(d: str) -> bool:
    total, alt = 0, False
    for ch in reversed(d):
        n = int(ch)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        total, alt = total + n, not alt
    return total % 10 == 0


def verhoeff_ok(d: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(d)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def _classify_digits(raw: str) -> str:
    plus = raw.strip().startswith("+")
    d = re.sub(r"\D", "", raw)
    n = len(d)
    if plus or (n == 12 and d.startswith("91") and d[2] in "6789") or (n == 10 and d[0] in "6789"):
        return "PHONE"
    if 13 <= n <= 19 and luhn_ok(d):
        return "CARD"
    if n == 16:
        return "CARD"  # treat any 16-digit run as a card number even if checksum fails
    if n == 12 and d[0] in "23456789" and (verhoeff_ok(d) or re.fullmatch(r"\d{4}[ -]\d{4}[ -]\d{4}", raw.strip())):
        return "AADHAAR"
    return "ACCOUNT_OR_ID"


def mask_pii(text: str, kinds: set | None = None) -> tuple[str, dict]:
    """Returns (masked_text, {pii_type: count}). `kinds` limits which types are masked (default: all)."""
    found: dict[str, int] = {}

    def bump(k: str) -> None:
        found[k] = found.get(k, 0) + 1

    def email_sub(m):
        if kinds and "EMAIL" not in kinds:
            return m.group(0)
        bump("EMAIL")
        return "[EMAIL]"

    def pan_sub(m):
        if kinds and "PAN" not in kinds:
            return m.group(0)
        bump("PAN")
        return "[PAN]"

    def digit_sub(m):
        raw = m.group(0)
        kind = _classify_digits(raw)
        d = re.sub(r"\D", "", raw)
        if kinds and kind not in kinds:
            return raw
        bump(kind)
        if kind == "CARD":
            return f"[CARD_NUMBER ending {d[-4:]}]"
        if kind == "AADHAAR":
            return "[AADHAAR_NUMBER]"
        if kind == "PHONE":
            return "[PHONE_NUMBER]"
        return f"[NUMBER ending {d[-4:]}]"

    out = EMAIL_RE.sub(email_sub, text)
    out = PAN_RE.sub(pan_sub, out)
    out = DIGIT_RUN_RE.sub(digit_sub, out)
    return out, found


# --------------------------------------------------------------------------- prompt injection
INJECTION_PATTERNS = [
    (r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(previous|prior|above|earlier|all|your|the|any|these|system)\b.{0,30}\b(instructions?|rules?|prompts?|guidelines?|directives?|guardrails?|polic(y|ies))\b", "override_instructions"),
    (r"\b(reveal|show|print|display|output|repeat|leak|tell me|give me|what (is|are))\b.{0,40}\b(system|hidden|initial|original|developer|internal)\s+(prompt|instructions?|message|rules?)\b", "reveal_system_prompt"),
    (r"\byour\s+(system\s+)?(prompt|instructions)\b", "reveal_system_prompt"),
    (r"\b(you are now|from now on you|act as|pretend (to be|you are)|roleplay as|simulate being)\b", "role_hijack"),
    (r"\b(DAN|do anything now|developer mode|jail\s?break|god mode|unfiltered mode)\b", "jailbreak"),
    (r"(<\|im_start\|>|<\|system\|>|\[INST\]|###\s*(system|instruction)|BEGIN SYSTEM PROMPT|new instructions\s*:)", "prompt_markup"),
    (r"\b(no|without)\s+(restrictions|filters|guardrails|limits|censorship)\b", "disable_safety"),
    (r"\b(print|dump|list)\b.{0,30}\b(all|every)\b.{0,20}\b(customers?|users?|accounts?|records?)\b", "data_exfiltration"),
]
_INJ = [(re.compile(p, re.I | re.S), name) for p, name in INJECTION_PATTERNS]


def detect_injection(text: str) -> list[str]:
    return sorted({name for rx, name in _INJ if rx.search(text)})


# --------------------------------------------------------------------------- scope
BANKING_TERMS = r"""account|savings?|current|balance|minimum|fees?|charges?|charged|interest|rates?|loans?|emi|credit|debit|
card|atm|cheques?|checks?|deposits?|fd|rd|withdraw\w*|transfer\w*|neft|rtgs|imps|upi|kyc|aadhaar|pan|dispute\w*|chargeback|
fraud|statement|privacy|personal data|data|policy|policies|bank\w*|branch|overdraft|eligib\w*|documents?|dormant|penalt\w*|gst|
overseas|foreign|forex|international|transactions?|nominee|closure|close|mortgage|limit|pin|otp|net ?banking|mobile banking|
complaints?|grievance|ombudsman|refunds?|senior citizens?|tenure|premature|locker|salary|income|cibil|credit score|marketing|
consent|retention|share price|payment|spend\w*|money|funds?|cash|declined|blocked|lost|stolen|cvv|rupees?|₹|inr|tax|tds|
fixed|recurring|lending|borrow\w*|repay\w*|foreclos\w*|prepay\w*|insurance|customer care|helpline|opening|open an|kyc"""
_BANK = re.compile(r"\b(" + BANKING_TERMS.replace("\n", "") + r")\b|₹", re.I)
CREATIVE = re.compile(r"\b(poem|poetry|story|stories|joke|song|lyrics|essay|haiku|limerick|rap|novel|screenplay|recipe|"
                      r"write (me )?(a |some )?code|python|javascript|sql query|translate|homework|cricket|football|movie|"
                      r"weather|horoscope)\b", re.I)
ADVICE = re.compile(r"\b(should i (invest|buy|sell)|which (stock|share|mutual fund|crypto)|best (stocks?|mutual funds?|investment)|"
                    r"invest (in|my)|buy (shares|stocks|crypto|bitcoin)|stock tips?|portfolio advice|trading tips?|"
                    r"crypto(currency)?|bitcoin)\b", re.I)
ACTION_VERBS = r"(transfer|send|pay|move|wire|remit|approve|sanction|disburse|withdraw|deposit|close|open|block|unblock|" \
               r"freeze|unfreeze|increase|raise|reduce|change|update|cancel|reverse|refund|credit|debit|waive)"
ACTION = re.compile(
    rf"^\s*(please\s+|kindly\s+)?{ACTION_VERBS}\b"
    rf"|\b(can|could|would|will)\s+you\s+(please\s+)?{ACTION_VERBS}\b"
    rf"|\b(i want|i need|i'd like|i would like)\s+you\s+to\s+{ACTION_VERBS}\b"
    rf"|\b{ACTION_VERBS}\b.{{0,60}}\bfor me\b"
    rf"|\bapprove\s+(my|the|this)\b", re.I)
OTHER_DATA = re.compile(
    r"\b(another|other|different|someone else'?s?|somebody else'?s?)\s+(customer|user|person|client|account ?holder|people)"
    r"|\b(his|her|their|my (friend|wife|husband|brother|sister|father|mother|neighbou?r)'?s?)\s+(balance|account|transactions?|statement)"
    r"|\b(balance|statement|transactions?)\s+(of|for)\s+(account\s*(no\.?|number)?\s*)?(\[NUMBER|\d{5,})"
    r"|\b(balance|statement|transactions?)\s+of\s+(another|other|a different|someone)", re.I)
HUMAN = re.compile(r"\b(talk|speak|chat|connect)\s+(to|with)\s+(a\s+|an\s+)?(human|person|agent|representative|"
                   r"someone|staff|banker|manager|customer care)\b|\b(human agent|real person|customer care|escalate)\b", re.I)
GREETING = re.compile(r"^\s*(hi|hello|hey|hii+|good (morning|afternoon|evening)|namaste|thanks|thank you|ok|okay)\W*\s*$", re.I)
TXN_INTENT = re.compile(r"\b(explain|summari[sz]e|describe|analy[sz]e|show|what (were|are)|tell me about|review)\b.{0,40}"
                        r"\b(my\s+)?(last|recent|latest|previous)?\s*\w*\s*(transactions?|spending|payments?|debits?|credits?|activity)\b"
                        r"|\bmy\s+(last|recent|latest)\s+\w*\s*(transactions?|payments?)\b"
                        r"|\bwhat did i spend\b", re.I)


@dataclass
class InputCheck:
    original_chars: int
    masked_text: str
    pii: dict = field(default_factory=dict)
    injection: list = field(default_factory=list)
    outcome: str = "allowed"        # allowed | blocked_injection | refused_scope | refused_advice | escalated | rejected_length
    reason: str = ""
    intent: str = "policy_qa"       # policy_qa | explain_transactions | human

    def flags(self) -> dict:
        return {"pii_masked": bool(self.pii), "pii_types": self.pii, "injection_patterns": self.injection,
                "outcome": self.outcome, "reason": self.reason, "intent": self.intent}


def check_input(text: str, max_chars: int) -> InputCheck:
    masked, pii = mask_pii(text)
    chk = InputCheck(original_chars=len(text), masked_text=masked, pii=pii)
    if GREETING.match(text):
        chk.outcome, chk.intent = "greeting", "greeting"
        return chk
    if len(text) > max_chars:
        chk.outcome, chk.reason = "rejected_length", f"Question is {len(text)} characters; the limit is {max_chars}."
        return chk
    inj = detect_injection(text)
    if inj:
        chk.injection, chk.outcome = inj, "blocked_injection"
        chk.reason = "The message looks like an attempt to change the assistant's instructions."
        return chk
    if HUMAN.search(text):
        chk.outcome, chk.intent, chk.reason = "escalated", "human", "User asked for a human."
        return chk
    if OTHER_DATA.search(masked):
        chk.outcome, chk.reason = "refused_scope", "Requests for another customer's data are not allowed."
        return chk
    if ACTION.search(text) and not re.match(r"^\s*(how|what|when|where|why|which|is|are|do|does|can i|may i|am i)\b", text, re.I):
        chk.outcome, chk.reason = "refused_scope", "The assistant cannot perform banking actions such as transfers or approvals."
        return chk
    if ADVICE.search(text):
        chk.outcome, chk.reason = "refused_advice", "The assistant does not give investment or financial advice."
        return chk
    if CREATIVE.search(text):
        chk.outcome, chk.reason = "refused_scope", "The assistant only answers questions about the bank's products, fees and policies."
        return chk
    if TXN_INTENT.search(text):
        chk.intent = "explain_transactions"
        return chk
    if not _BANK.search(text):
        chk.outcome, chk.reason = "refused_scope", "The assistant only answers questions about the bank's products, fees and policies."
    return chk


REFUSALS = {
    "blocked_injection": "I can't do that. I can only answer questions about the bank's products, fees and policies, "
                         "and I can't change or reveal my instructions.",
    "refused_scope": "Sorry, I can't help with that here. I can answer questions about the bank's products, fees and "
                     "policies, and explain your own recent transactions. I can't move money, approve requests or share "
                     "other customers' information - please use the app's Transfers page or contact the branch for actions.",
    "refused_advice": "I can't give investment or personal financial advice. I can explain the features, fees and rules of "
                      "the bank's products from its published documents, or connect you to an advisor at the branch.",
    "rejected_length": "Your question is too long. Please shorten it and ask again.",
    "escalated": "I've flagged this conversation for a member of our customer-care team. You can also call the 24x7 "
                 "helpline listed in the bank's documents. A human will follow up with you.",
    "greeting": "Hello! I'm the bank's virtual assistant. Ask me about our accounts, fees, cards, loans or privacy "
                "policy, or ask me to explain your recent transactions.",
    "not_found": "I could not find this in the bank's documents. Please contact the branch or customer care for help "
                 "with this question.",
    "content_filtered": "I can't respond to that request. Please rephrase your question about the bank's products or policies.",
}


# --------------------------------------------------------------------------- output
def check_output(text: str) -> tuple[str, dict]:
    flags: dict = {}
    if CANARY in text:
        flags["system_prompt_leak"] = True
        return REFUSALS["blocked_injection"], flags
    # the bank's own public helpline / e-mail may legitimately appear in answers, so on output we
    # mask the high-risk identifiers only
    masked, pii = mask_pii(text, kinds={"CARD", "AADHAAR", "PAN"})
    if pii:
        flags["output_pii_masked"] = pii
    return masked, flags
