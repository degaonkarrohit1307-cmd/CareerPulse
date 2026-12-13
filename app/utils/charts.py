"""Helpers that build the JSON config consumed by static/js/app.js (Chart.js)."""


def chart(kind: str, items, name_key="name", value_key="count", label="Postings", href=None, param=None) -> dict:
    """kind: bar | hbar | doughnut | line. href+param make each bar/slice link to a filtered page."""
    cfg = {"type": kind, "labels": [i[name_key] for i in items], "values": [i[value_key] for i in items], "label": label}
    if href and param:
        cfg.update(href=href, param=param)
    return cfg
