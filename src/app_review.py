"""What a Compose file holds, as a person reads it: for `mlsk app inspect` and for the questions of the wizard.

Only the display. What is accepted stays the list of findings (app_import, app_risk), whose texts are stable.
"""
from __future__ import annotations

import app_risk
from terminal_format import blank_line, columns
from terminal_format import output as print

LONGEST = 90
HIGH_TITLE = "High risk, these can control the whole server:"


def _value(item) -> str:
    """One entry of a setting in one line: `./data:/data`, also when it was written as a mapping."""
    if isinstance(item, dict):
        if item.get("source") and item.get("target"):
            text = f"{item['source']}:{item['target']}"
        else:
            text = str(item.get("path") or item.get("context") or ", ".join(f"{key}={value}" for key, value in item.items()))
    else:
        text = str(item)
    text = " ".join(text.split())
    return text if len(text) <= LONGEST else text[:LONGEST - 3] + "..."


def _settings(service: dict, finding: str) -> list[str]:
    """What stands behind a finding such as `uses volumes`: one line per entry."""
    key = finding.removeprefix("uses ")
    if key == "environment interpolation":
        return ["takes values from .env"]
    if key == finding or ":" in key:
        return [key]
    value = service.get(key)
    entries = value if isinstance(value, list) else [value]
    return [f"{key}: {_value(item)}" for item in entries] if value else [key]


def _rows(document: dict, findings: list[str]) -> list[tuple[str, str]]:
    """(service, text) for `columns`; the name of a service stands only at its first line."""
    services, found = document.get("services", {}), {}
    for item in findings:
        name, separator, text = item.removesuffix(app_risk.HIGH_MARK).partition(": ")
        if separator and name in services:
            lines = [text] if app_risk.is_high(item) else _settings(services[name], text)
            if app_risk.is_high(item) and "security_opt" in text:
                lines += _settings(services[name], "uses security_opt")
            found.setdefault(name, []).extend(lines)
        else:
            found.setdefault("", []).append(item.replace("Compose ", "the file ", 1))
    return [(name if number == 0 and name else " ", text) for name, lines in found.items() for number, text in enumerate(lines)]


def show_high(document: dict, findings: list[str]) -> None:
    columns(_rows(document, app_risk.high(findings)), indent="    ")


def show_other(document: dict, findings: list[str]) -> None:
    columns(_rows(document, [item for item in findings if not app_risk.is_high(item)]), indent="    ")


def container_ports(service: dict) -> list[str]:
    """The ports inside the container: `80` of `8085:80`. The wizard asks for the one of the web page."""
    found = []
    for item in [*(service.get("ports") or []), *(service.get("expose") or [])]:
        text = str(item.get("target", "")) if isinstance(item, dict) else str(item).rpartition(":")[2]
        text = text.split("/")[0]
        if text and text not in found:
            found.append(text)
    return found


def web_port(service: dict) -> int | None:
    """The port of the web page, when the Compose file leaves no choice: the only one under `ports`, or without any there under `expose`."""
    for key in ("ports", "expose"):
        items = [item for item in service.get(key) or [] if not (item.get("protocol") == "udp" if isinstance(item, dict) else str(item).endswith("/udp"))]
        found = container_ports({key: items})
        if found:
            return int(found[0]) if len(found) == 1 and found[0].isdigit() else None
    return None


def _service_rows(document: dict) -> list[tuple[str, str]]:
    rows = []
    for name, service in document["services"].items():
        ports = container_ports(service)
        rows.append((name, str(service["image"]) if service.get("image") else "built from this folder"))
        if ports:
            rows.append((" ", f"port{'s' if len(ports) > 1 else ''} {', '.join(ports)} in the container"))
    return rows


def show_file(document: dict, findings: list[str], blockers: list[str]) -> None:
    """The whole file: what is missing or dangerous first, the services last."""
    sections = 0
    if blockers:
        print("  Missing, it cannot be added like this:")
        for item in blockers:
            print("    " + item)
        sections += 1
    for title, chosen, show in ((HIGH_TITLE, app_risk.high(findings), show_high),
                                ("The wizard also asks you about:" if app_risk.high(findings) else "The wizard asks you about:",
                                 [item for item in findings if not app_risk.is_high(item)], show_other)):
        if chosen:
            if sections:
                blank_line()
            print("  " + title)
            show(document, findings)
            sections += 1
    if sections:
        blank_line()
        print("  Services")
    columns(_service_rows(document), indent="    " if sections else "  ")
