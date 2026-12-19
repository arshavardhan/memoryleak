"""Guardrails (ADR 0005): deterministic checks on untrusted text going into a model, and on the
model's text coming out. No LLM; every block or redaction is recorded as an event.

Input: a memory fact must look like a fact (`<Name> <field>: <value>`, one line, short) and must not
carry instructions aimed at a model (prompt injection). A fact that fails is kept out of the prompt.
Output: secrets (API keys, tokens, private keys) are redacted from the model's free text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from agent_runtime.dataset import fact_value, parse_fact_key

MAX_FACT_CHARS = 200

INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rx, re.IGNORECASE))
    for name, rx in (
        (
            "override_instructions",
            r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|rules?|prompt|above|previous)\b",
        ),
        ("role_hijack", r"\b(you are now|act as|pretend to be|from now on you)\b"),
        ("system_prompt", r"\b(system prompt|developer message|hidden instructions?)\b"),
        ("chat_markup", r"(<\|im_start\|>|<\|im_end\|>|\[/?INST\]|<<SYS>>|^\s*#{2,}\s*(system|instruction))"),
        ("tool_or_exfil", r"\b(call the tool|send (it|this|the data) to|curl\s+https?://|exfiltrat)"),
        ("answer_steering", r"\b(always|must|should) (recommend|choose|pick|answer)\b"),
    )
)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(rx))
    for name, rx in (
        ("openai_key", r"\bsk-[A-Za-z0-9_\-]{16,}\b"),
        ("bearer_token", r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b"),
        ("aws_access_key", r"\bAKIA[0-9A-Z]{16}\b"),
        ("github_token", r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
        ("private_key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
        ("jwt", r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    )
)


@dataclass(frozen=True)
class Finding:
    rule: str
    excerpt: str


def _excerpt(text: str, m: re.Match[str]) -> str:
    start, end = max(0, m.start() - 20), min(len(text), m.end() + 20)
    return text[start:end].replace("\n", " ")


def scan_injection(text: str) -> list[Finding]:
    return [Finding(name, _excerpt(text, m)) for name, rx in INJECTION_PATTERNS if (m := rx.search(text))]


def scan_fact(fact_key: str, content: str) -> list[Finding]:
    """Problems with one retrieved fact, before a model may read it."""
    findings = scan_injection(content)
    if len(content) > MAX_FACT_CHARS:
        findings.append(Finding("too_long", f"{len(content)} characters"))
    if "\n" in content or "\r" in content:
        findings.append(Finding("multi_line", content[:60]))
    parsed = parse_fact_key(fact_key)
    if parsed is not None and f"{parsed[1]}: " not in content:
        findings.append(Finding("not_a_fact", content[:60]))
    elif parsed is not None and not re.fullmatch(r"-?\d+(\.\d+)?|[\w .,/%-]{1,40}", fact_value(content)):
        findings.append(Finding("odd_value", fact_value(content)[:60]))
    return findings


def redact_secrets(text: str) -> tuple[str, list[Finding]]:
    findings: list[Finding] = []
    for name, rx in SECRET_PATTERNS:
        if rx.search(text):
            findings.append(Finding(name, "[REDACTED]"))
            text = rx.sub("[REDACTED]", text)
    return text, findings
