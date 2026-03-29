"""DOM snapshot extraction via injected JavaScript."""

from __future__ import annotations

SNAPSHOT_JS = """
window.snapshotDOM = function snapshotDOM(el) {
    if (el.nodeType === Node.TEXT_NODE) {
        const text = el.textContent.trim();
        return text ? { text: text } : null;
    }
    if (el.nodeType !== Node.ELEMENT_NODE) return null;
    const tag = el.tagName.toLowerCase();
    if (tag === "script" || tag === "style") return null;

    const node = { tag: tag };
    if (el.id) node.id = el.id;

    const classes = Array.from(el.classList).sort();
    if (classes.length) node.class = classes;

    const children = [];
    for (const child of el.childNodes) {
        const snap = snapshotDOM(child);
        if (snap) children.push(snap);
    }
    if (children.length) node.children = children;

    return node;
};
"""


def inject_snapshot_fn(driver) -> None:
    """Inject the snapshotDOM function into the page."""
    driver.execute_script(SNAPSHOT_JS)


def capture(driver, selector: str = "#app") -> dict:
    """Capture a normalized DOM snapshot as a dict."""
    return driver.execute_script(
        f"return window.snapshotDOM(document.querySelector('{selector}'));"
    )
