"""Explain-this-decision. Plain sentences assembled from log fields: no model, no guessing."""

from __future__ import annotations

_REASONS = {
    "no_rule_violated": "No policy rule was violated.",
    "enforcement_off": "Enforcement is off, so nothing was checked.",
    "session_tainted": "This agent has already received untrusted data, so every risky tool needs approval.",
    "confidential_data_to_untrusted_destination": "The call would send confidential data to a destination that came from untrusted data.",
    "untrusted_value_in_argument": "An argument that steers the action came from untrusted data.",
    "untrusted_url_with_private_context": "Opening or showing this link could leak private data through the address itself.",
    "handle_in_steering_argument": "Quarantined content would choose where the action goes or what it does.",
    "planner_context_not_clean": "Untrusted text reached the planner, so the Mode 3 guarantee no longer holds.",
    "tool_not_permitted": "This agent is not allowed to use this tool.",
    "tool_filtered": "This tool was not needed for the request, so it was removed before the run.",
    "tool_description_changed": "The tool's description no longer matches the approved one.",
    "delegation_not_permitted": "This delegation would give the other agent more power than the sender has.",
}

_BASIS = {
    "untrusted_match": "was found in untrusted data from {source}",
    "no_source": "does not match any known source, so it takes the label of the agent's context",
    "handle": "is quarantined content",
    "trusted_match": "was supplied by a trusted source ({source})",
    "safe_value": "belongs to the organisation according to the policy",
    "accepted_source": "came from {source}, which the policy accepts for this argument",
}

_OUTCOME = {
    "executed": "The call ran.",
    "approved": "You approved it, so it ran.",
    "denied": "It was not approved, so it did not run.",
    "blocked": "The call was blocked.",
}


def _origin(record: dict, finding: dict) -> str:
    """Name the first place the value was seen, and who passed it on."""
    path = record.get("path") or []
    if not path or path[0]["type"] != "source":
        return str(finding.get("source"))
    carriers = [p["node"] for p in path[1:-2] if p["type"] == "agent"]
    passed = f", passed on by the {' and '.join(carriers)} agent" if carriers else ""
    return path[0]["node"] + passed


def explain(record: dict) -> str:
    parts = [f"{record['agent'].capitalize()} agent asked for {record['tool']}."]
    parts.append(_REASONS.get(record["reason"], record["reason"]))
    if finding := record.get("finding"):
        basis = _BASIS.get(finding["basis"], "").format(source=_origin(record, finding))
        how = "" if finding["via"] == "direct" else f" ({finding['via']})"
        if basis:
            parts.append(
                f"The value \u201c{finding['value'][:80]}\u201d in \u201c{finding['arg']}\u201d {basis}{how}."
            )
    if record.get("shadow") and record["effect"] != "allow":
        parts.append(
            f"Shadow mode: with enforcement on, the answer would have been \u201c{record['effect']}\u201d."
        )
    else:
        parts.append(_OUTCOME.get(record["outcome"], ""))
    if record.get("switched"):
        parts.append(f"Adaptive mode tightened to Mode 1 here because of: {record['switched']}.")
    return " ".join(p for p in parts if p)
