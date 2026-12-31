"""Opt-in MO2 developer tool. Copy only this file beside keybind_manager."""

import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple


class Target(NamedTuple):
    """Identity confirmed by the maintainer before any dialog opens."""

    instance: str
    profile: str
    version: str
    build: str


class CheckFailed(Exception):
    """Report only controlled diagnostics, never raw paths or scan text."""


def require(condition, reason):
    if not condition:
        raise CheckFailed(reason)


class PrivateStore:
    """A disposable copy. Even closing the dialog cannot write to MO2."""

    def __init__(self, values):
        self.data = deepcopy(values)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


def _wait(dialog, previous=None, timeout=120):
    """Pump Qt until a fresh result arrives and the worker has finished."""
    from PyQt6.QtCore import QEventLoop
    from PyQt6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        require(dialog.isVisible(), "Dialog closed during scan")
        if dialog.rescan_btn.isEnabled():
            require(not dialog._status, "Scan failed. Inspect MO2 logs")
            if dialog.result is not None and dialog.result is not previous:
                return
        time.sleep(0.01)
    raise CheckFailed("Scan timed out")


@contextmanager
def _opened(make, settings, guard):
    """Always close our own dialog, including when a scan fails."""
    guard()
    d = make(PrivateStore(settings))
    try:
        d.setModal(True)
        d.show()
        require(
            d.initial_status.isVisible()
            and d.initial_progress.isVisible()
            and d.initial_profile.isVisible()
            and not d.filter_box.isVisible()
            and not d.scope_sidebar.isVisible()
            and not d.add_filter_button.isVisible()
            and not d.visibility_button.isVisible()
            and not d.detail.isVisible()
            and not d.footer_text.isVisible(),
            "Initial scan page exposes the main interface",
        )
        _wait(d)
        require(
            not d.initial_status.isVisible()
            and d.filter_box.isVisible()
            and d.detail.isVisible()
            and d.footer_text.isVisible(),
            "Main interface did not appear after initial scan",
        )
        guard()
        yield d
    finally:
        d.reject()
        d.deleteLater()


def _choices(d):
    """Compare actual controls on reopen, including transient defaults."""
    return (
        d.devices,
        d.grouping.currentText(),
        d.filter_box.text(),
        d.key_filter,
        d.key_groups,
        d.modifiers,
        d.conflicts_only.isChecked(),
        d.assume_defaults.isChecked(),
        d.selected_save,
        frozenset(d._hidden),
        d.selection_text.toolTip(),
        d.sidebar.selection,
        d.sources,
        d.set_ins,
        d._category,
    )


def _choice_changes(before, after):
    """Describe differing persisted or transient controls without values."""
    names = (
        "device",
        "grouping",
        "search",
        "keys",
        "key groups",
        "modifiers",
        "conflicts only",
        "assumed defaults",
        "save",
        "hidden contexts",
        "mod choices",
        "sidebar",
        "sources",
        "set in",
        "category",
    )
    return ", ".join(name for name, old, new in zip(names, before, after) if old != new)


def _totals(d):
    from keybind_manager.scanner import summary

    return asdict(summary(d.result))


def _generic_saved_metrics(result):
    from keybind_manager.model import BindStatus

    kinds = ("Papyrus keymap", "Papyrus JSON keymap", "MCM saved keymap")
    by_kind = {}
    owners = set()
    for kind in kinds:
        rows = [b for b in result.binds if b.source.kind == kind]
        kind_owners = {b.mod for b in rows}
        owners.update(kind_owners)
        by_kind[kind] = {
            "rows": len(rows),
            "assigned": sum(
                b.chord is not None and b.status is BindStatus.SET_IN_GAME for b in rows
            ),
            "unbound": sum(b.status is BindStatus.UNBOUND for b in rows),
            "owners": len(kind_owners),
        }
    partial = {c.mod for c in result.cant_read if c.partial}
    return {
        "by_kind": by_kind,
        "rows": sum(metrics["rows"] for metrics in by_kind.values()),
        "owners": len(owners),
        "partial_owners": len(owners & partial),
    }


def _source_metrics(result):
    """Report exact winning row counts without owner names or file paths."""
    from collections import Counter

    from keybind_manager.model import BindStatus, SetIn

    return {
        "rows": len(result.binds),
        "by_source": dict(sorted(Counter(b.source.kind for b in result.binds).items())),
        "by_set_in": dict(sorted(Counter(b.source.set_in.value for b in result.binds).items())),
        "saved_unbound": sum(
            b.source.set_in is SetIn.SAVE and b.status is BindStatus.UNBOUND for b in result.binds
        ),
    }


def _facet_counts(facet):
    from PyQt6.QtCore import Qt

    return {
        item.data(0, Qt.ItemDataRole.UserRole): int(item.text(1))
        for index in range(facet.tree.topLevelItemCount())
        for item in [facet.tree.topLevelItem(index)]
    }


def _check_source_counts(d, source_counts, set_in_counts):
    from keybind_manager.view import SET_IN_CHOICES, SOURCE_CHOICES

    sources = _facet_counts(d.source_facet)
    provenance = _facet_counts(d.set_in_facet)
    require(SOURCE_CHOICES <= sources.keys(), "Supported source choices missing")
    require(SET_IN_CHOICES <= provenance.keys(), "Supported Set in choices missing")
    require(
        {value: count for value, count in sources.items() if count} == source_counts,
        "Source counts differ",
    )
    disk = provenance.pop("File/Disk")
    require(
        {value: count for value, count in provenance.items() if count} == set_in_counts,
        "Set in counts differ",
    )
    require(
        disk == sum(set_in_counts.values()) - set_in_counts.get("Save game", 0),
        "File/Disk count differs",
    )


def _choose_facet(d, tab, facet, labels):
    from PyQt6.QtCore import Qt

    d.open_filters(tab)
    for label in labels:
        matches = facet.tree.findItems(label, Qt.MatchFlag.MatchExactly, 0)
        require(len(matches) == 1, "Source facet choice missing")
        item = matches[0]
        facet.tree.setCurrentItem(item)
        facet.tree.scrollToItem(item)
        _press(facet.tree, Qt.Key.Key_Space)
    d.filter_panel.done_button.click()


def _source_browsing(d, report, guard, *, saved=False):
    """Verify populated counts, live facets and rescan for the current save state."""
    from collections import Counter

    from PyQt6.QtWidgets import QApplication, QToolButton

    from keybind_manager.model import BindStatus, SetIn

    label = "source_saved" if saved else "source_baseline"
    metrics = report[label] = _source_metrics(d.result)
    baseline, policy, save_path = _totals(d), d.assume_defaults.isChecked(), d.selected_save
    _check_source_counts(d, metrics["by_source"], metrics["by_set_in"])

    chosen = (
        next((b for b in d.result.binds if b.source.set_in is SetIn.SAVE), None)
        if saved
        else d.result.binds[0]
    )
    require(chosen is not None, "No saved source for filter check")
    source, provenance = chosen.source.kind, chosen.source.set_in.value
    sources = [source]
    other = next((value for value in metrics["by_source"] if value != source), None)
    if other is not None:
        sources.append(other)
    _choose_facet(d, "Source", d.source_facet, sources)
    expected = [b for b in d.result.binds if b.source.kind in sources]
    require(d.sources == set(sources), "Source choices not selected")
    require(set(d.model.rows) == {b.id for b in expected}, "Source OR selection differs")
    _check_source_counts(d, metrics["by_source"], Counter(b.source.set_in.value for b in expected))
    _choose_facet(d, "Set in", d.set_in_facet, [provenance])
    require(d.set_ins == {provenance}, "Set in choice not selected")
    combined = {b.id for b in expected if b.source.set_in.value == provenance}
    require(set(d.model.rows) == combined, "Combined source and Set in filters differ")
    require(_totals(d) == baseline, "Source filters changed analysis")
    metrics["combined_rows"] = len(combined)

    before, filters = d.result, _choices(d)
    guard()
    d.rescan_btn.click()
    _wait(d, before)
    guard()
    require(
        _choices(d) == filters and _totals(d) == baseline, "Source-filtered rescan changed state"
    )
    require(len(d.model.rows) == len(combined), "Source-filtered rescan changed matches")
    require(
        _source_metrics(d.result)
        == {k: metrics[k] for k in ("rows", "by_source", "by_set_in", "saved_unbound")},
        "Source totals changed on rescan",
    )
    metrics["rescan"] = "pass"

    QApplication.processEvents()
    remove = next(
        (
            b
            for b in d.chip_row.findChildren(QToolButton, "filterChipRemove")
            if b.property("facet") == "source"
        ),
        None,
    )
    require(
        remove is not None and remove.isVisible() and not remove.size().isEmpty(),
        "Source chip removal missing",
    )
    remove.click()
    require(not d.sources and d.set_ins == {provenance}, "Source removal changed Set in filter")
    expected = [b for b in d.result.binds if b.source.set_in.value == provenance]
    require(set(d.model.rows) == {b.id for b in expected}, "Source removal changed Set in matches")
    if saved:
        require(
            sum(b.status is BindStatus.UNBOUND for b in expected) == metrics["saved_unbound"],
            "Saved clears not included",
        )
    metrics["chip_removal"] = "pass"

    d.filter_box.setText(f'source:"{source}" AND setin:"{provenance}"')
    deadline = time.monotonic() + 3
    while d._filter_timer.isActive() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    require(not d._filter_timer.isActive(), "Source query timed out")
    require(
        set(d.model.rows) == {b.id for b in expected if b.source.kind == source},
        "Source query differs",
    )
    d.clear_filters_btn.click()
    require(
        not d.sources and not d.set_ins and not d.filter_box.text(), "Clear left source filters"
    )
    require(
        d.selected_save == save_path and d.assume_defaults.isChecked() == policy,
        "Clear changed save or analysis",
    )
    require(
        _totals(d) == baseline and len(d.model.rows) == baseline["binds"],
        "Clear changed source population",
    )
    disk_ids = {b.id for b in d.result.binds if b.source.set_in is not SetIn.SAVE}
    saved_ids = {b.id for b in d.result.binds if b.source.set_in is SetIn.SAVE}
    _choose_facet(d, "Set in", d.set_in_facet, ["File/Disk"])
    require(d.set_ins == {"File/Disk"}, "File/Disk choice not selected")
    require(set(d.model.rows) == disk_ids, "File/Disk matches differ")
    _choose_facet(d, "Set in", d.set_in_facet, ["Save game"])
    require(d.set_ins == {"File/Disk", "Save game"}, "Combined provenance choices differ")
    require(
        set(d.model.rows) == disk_ids | saved_ids and len(d.model.rows) == baseline["binds"],
        "Combined File/Disk and Save game matches differ",
    )
    _choose_facet(d, "Set in", d.set_in_facet, ["File/Disk"])
    require(d.set_ins == {"Save game"}, "Save game choice not retained")
    require(set(d.model.rows) == saved_ids, "Save game matches differ")
    _check_source_counts(
        d,
        Counter(b.source.kind for b in d.result.binds if b.id in saved_ids),
        metrics["by_set_in"],
    )
    d.clear_filters_btn.click()
    require(
        not d.set_ins
        and len(d.model.rows) == baseline["binds"]
        and _totals(d) == baseline
        and d.selected_save == save_path
        and d.assume_defaults.isChecked() == policy,
        "Clear after provenance group selection changed state",
    )
    metrics["status"] = "pass"


def _press(widget, key):
    """Send real key events without requiring Qt6Test.dll in MO2."""
    from PyQt6.QtCore import QCoreApplication, QEvent, Qt
    from PyQt6.QtGui import QKeyEvent

    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        event = QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier)
        QCoreApplication.sendEvent(widget, event)


def _check_device(d, name):
    """Select a device through its checklist row and keyboard interaction."""
    from PyQt6.QtCore import Qt

    tree = d.device.tree
    (item,) = tree.findItems(name, Qt.MatchFlag.MatchExactly)
    tree.setCurrentItem(item)
    _press(tree, Qt.Key.Key_Space)


def _table_groups(d, report):
    """Exercise folded headers and their rendered conflict bands in the actual host."""
    from PyQt6.QtCore import QEventLoop, QItemSelectionModel, Qt
    from PyQt6.QtWidgets import QApplication

    from keybind_manager.model import Severity
    from keybind_manager.ui import theme
    from keybind_manager.ui.bind_model import COL_ACTION, ID_ROLE

    grouping, geometry = d.grouping.currentText(), d.saveGeometry()
    baseline = _totals(d)
    widths = []
    try:
        d.grouping.setCurrentText("Key")
        groups = d.model.groups
        require(bool(groups), "Key grouping has no sections")
        for row, group in groups.items():
            compact = group.key_code is not None
            require(
                d.model.index(row, 0).data() == group.heading
                and all(d.model.rows[b.id].modifiers_only == compact for b in group.binds),
                "Key group presentation is incorrect",
            )
        d.collapse_groups.trigger()
        require(
            all(not d.tree.isExpanded(d.model.index(row, 0)) for row in groups),
            "Collapse All left an expanded section",
        )
        require(
            _totals(d) == baseline and len(d.model.rows) == baseline["binds"],
            "Collapsing changed the scan totals",
        )

        conflicts = [row for row, group in groups.items() if group.severity is Severity.CONFLICT]
        report["conflict_key_groups"] = len(conflicts)
        if len(conflicts) >= 2:
            adjacent = conflicts[:3]
            require(adjacent == list(range(len(adjacent))), "Conflict groups are not adjacent")
            d.showNormal()
            for width in (1280, 1800):
                d.resize(width, 860)
                d.tree.scrollToTop()
                d.tree.horizontalScrollBar().setValue(0)
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                viewport = d.tree.viewport()
                for row in adjacent:
                    header = d.tree.visualRect(d.model.index(row, 0)).intersected(viewport.rect())
                    require(not header.isEmpty(), "A conflict section header is not visible")
                    image = viewport.grab(header).toImage()
                    x = image.width() - round(12 * image.devicePixelRatio())
                    require(
                        x >= 0 and image.pixelColor(x, image.height() // 2) == theme.color("head"),
                        "Conflict section header has the wrong background",
                    )
                widths.append(d.width())
            report["dense_conflict_headers"] = "pass"
        else:
            report["dense_conflict_headers"] = "skip — fewer than two confirmed-conflict groups"
        report["group_header_widths"] = widths

        first = d.model.index(next(iter(groups)), 0)
        d.tree.setCurrentIndex(first)
        _press(d.tree, Qt.Key.Key_Space)
        require(d.tree.isExpanded(first), "Space did not expand the section")
        _press(d.tree, Qt.Key.Key_Left)
        require(not d.tree.isExpanded(first), "Left did not collapse the section")
        d.tree.selectionModel().setCurrentIndex(
            first.siblingAtColumn(COL_ACTION), QItemSelectionModel.SelectionFlag.Current
        )
        _press(d.tree, Qt.Key.Key_Space)
        require(d.tree.isExpanded(first), "Space did not expand a non-zero-column header")
        _press(d.tree, Qt.Key.Key_Return)
        require(not d.tree.isExpanded(first), "Return did not collapse a non-zero-column header")
        binding = d.model.index(0, 0, first).data(ID_ROLE)
        d.jump_to(binding)
        require(
            d.tree.isExpanded(first) and d.tree.currentIndex().data(ID_ROLE) == binding,
            "Jump did not reveal a collapsed section",
        )
        d.expand_groups.trigger()
        require(
            all(d.tree.isExpanded(d.model.index(row, 0)) for row in groups),
            "Expand All left a folded section",
        )
        require(_totals(d) == baseline, "Group interactions changed scan totals")
        report["table_group_folds"] = "pass"
        for mode in ("Mod", "None"):
            d.grouping.setCurrentText(mode)
            require(
                all(not row.modifiers_only for row in d.model.rows.values())
                and d.tree.currentIndex().data(ID_ROLE) == binding,
                "Grouping change lost the full key or selected binding",
            )
        report["key_group_presentation"] = "pass"
    finally:
        d.expand_groups.trigger()
        d.grouping.setCurrentText(grouping)
        d.restoreGeometry(geometry)


def _categories(d, report):
    """Check visible rows against the displayed counts on this profile."""
    from PyQt6.QtCore import Qt

    labels = {k: p.text() for k, p in d.pills.items()}
    names = ("conflicts", "overlaps", "modifier", "unbound", "unpaired")
    for name in names:
        button = d.pills[name]
        button.click()
        active = [k for k in names if d.pills[k].isChecked()]
        require(active == [name], f"{name} selection failed")
        expected = int(re.findall(r"\d+", labels[name])[-1])
        shown = len(d.model.rows)
        require(shown == expected, f"{name} expected {expected}, got {shown}")
        require(
            d.selection_text.text().startswith(f"Showing {shown} of "), f"{name} footer disagrees"
        )
        if not shown:
            require(d.message.isVisible(), f"{name} missing empty state")
        require(
            labels == {k: p.text() for k, p in d.pills.items()}, f"{name} changed summary totals"
        )
        report["categories"][name] = shown
    _press(d.pills["unpaired"], Qt.Key.Key_Space)
    require(
        not d._category and len(d.model.rows) == report["baseline"]["binds"],
        "Space did not restore the baseline",
    )


def _unified_browsing(d, report):
    """Verify the actual picker, separate visibility and flexible table layout."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication, QPushButton, QToolButton

    from keybind_manager import view
    from keybind_manager.ui.bind_model import COL_KEY, ID_ROLE, BindDelegate

    baseline = _totals(d)
    geometry = d.saveGeometry()
    require(d.sidebar_collapsed and not d.sidebar.isVisible(), "Scope starts pinned")
    d.add_filter_button.click()
    QApplication.processEvents()
    require(d.filter_panel.isVisible() and d.sidebar.isVisible(), "Scope picker did not appear")
    binding = next((b for b in d.result.binds if b.context != view.GLOBAL), d.result.binds[0])
    d.sidebar.set_current_key((binding.context, None))
    _press(d.sidebar, Qt.Key.Key_Return)
    expected = {
        b.id for b in d.result.binds if view.in_selection(b, d.sidebar.selection, d._hidden)
    }
    require(set(d.model.rows) == expected and _totals(d) == baseline, "Scope changed analysis")
    require(d.sidebar.selection.wholes == {binding.context}, "Scope selection was not applied")
    d.filter_panel.pin_button.click()
    QApplication.processEvents()
    require(not d.sidebar_collapsed and d.scope_sidebar.isAncestorOf(d.sidebar), "Pin failed")
    d.sidebar_toggle.click()
    require(d.sidebar_collapsed and set(d.model.rows) == expected, "Unpin cleared scope")
    report["scope_rows"] = len(expected)
    report["scope_global_rows"] = sum(
        b.context == view.GLOBAL and b.id in expected for b in d.result.binds
    )

    d.open_filters("Device")
    device = next(b.chord.device for b in d.result.binds if b.chord is not None)
    _check_device(d, device)
    other = next(name for name in view.DEVICES if name != device)
    _check_device(d, other)
    require(d.devices == {device, other}, "Multiple device selection did not persist")
    require(
        set(d.model.rows)
        == {b.id for b in d.result.binds if b.id in expected and view.device(b) in d.devices},
        "Multiple device selections did not combine as alternatives",
    )
    d.filter_panel.done_button.click()
    QApplication.processEvents()
    facet_chips = {b.property("facet") for b in d.chip_row.findChildren(QPushButton, "filterChip")}
    require({"scope", "device"} <= facet_chips, "Active scope/device chips missing")
    remove = next(
        (
            b
            for b in d.chip_row.findChildren(QToolButton, "filterChipRemove")
            if b.property("facet") == "device"
        ),
        None,
    )
    require(remove is not None, "Device removal action missing")
    require(
        remove.isVisible() and not remove.size().isEmpty(), "Device removal control has no size"
    )
    remove.click()
    require(not d.devices and set(d.model.rows) == expected, "Device removal changed scope")

    require(d.save_button.isEnabled(), "Save browser control is not available")
    query = "modifier:none"
    flt = view.Filter(query)
    query_rows = {b.id for b in d.result.binds if b.id in expected and flt.accepts(b, d.result)}
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        d.filter_box.setFocus()
        d.filter_box.setText(query)
        _press(d.filter_box, key)
        QApplication.processEvents()
        require(d._save_browser is None, "Search Enter opened the save browser")
        require(
            any(
                b.property("facet") == "query" and b.toolTip() == query
                for b in d.chip_row.findChildren(QPushButton, "filterChip")
            ),
            "Search Enter did not commit a query chip",
        )
        require(set(d.model.rows) == query_rows, "Committed search did not filter scope")
        d.filter_box.setText(query + " OR")
        _press(d.filter_box, key)
        QApplication.processEvents()
        require(d._save_browser is None, "Invalid search Enter opened the save browser")
        require(d.filter_box.property("queryError"), "Invalid search lost validation feedback")
        require(set(d.model.rows) == query_rows, "Invalid search changed the last valid rows")
        remove = next(
            (
                b
                for b in d.chip_row.findChildren(QToolButton, "filterChipRemove")
                if b.property("facet") == "query"
            ),
            None,
        )
        require(remove is not None and remove.isVisible(), "Query removal action missing")
        remove.click()
        require(
            not d.filter_box.text() and set(d.model.rows) == expected and _totals(d) == baseline,
            "Query removal changed scope or analysis",
        )

    d.open_filters("Findings")
    findings = d.filter_panel.findings
    item = next(
        (
            findings.item(i)
            for i in range(findings.count())
            if findings.item(i).data(Qt.ItemDataRole.UserRole) == "conflicts"
        ),
        None,
    )
    require(item is not None, "Findings chooser missing conflicts")
    findings.setCurrentItem(item)
    require(d.pills["conflicts"].isChecked(), "Findings selection not synchronized")
    d.filter_panel.done_button.click()

    d.visibility_button.click()
    visibility = d.visibility_dialog
    (item,) = visibility.contexts.findItems(binding.context, Qt.MatchFlag.MatchExactly)
    visibility.contexts.setCurrentItem(item)
    _press(visibility.contexts, Qt.Key.Key_Space)
    require(
        binding.context in d._hidden and _totals(d)["binds"] < baseline["binds"],
        "Context hide failed",
    )
    visibility.done_button.click()
    d.assume_defaults.setChecked(True)
    visible = _totals(d)
    d.clear_filters_btn.click()
    require(
        d.assume_defaults.isChecked() and binding.context in d._hidden,
        "Clear changed analysis policy",
    )
    require(
        _totals(d) == visible and len(d.model.rows) == visible["binds"],
        "Clear left browsing filters",
    )
    d.visibility_button.click()
    visibility.restore_button.click()
    if visibility.isVisible():
        visibility.done_button.click()
    d.assume_defaults.setChecked(False)
    require(_totals(d) == baseline, "Visibility restore did not restore baseline")
    report["unified_filters"] = "pass"

    try:
        d.jump_to(binding.id)
        widths = []
        for width in (1280, 1800):
            d.showNormal()
            d.resize(width, 860)
            QApplication.processEvents()
            require(d.width() == width, "Application could not fit requested layout")
            require(
                d.filter_box.isVisible() and d.add_filter_button.isVisible(), "Search not visible"
            )
            require(
                d.tree.columnWidth(COL_KEY)
                >= BindDelegate.key_width(
                    d.result, grouped_by_key=d.grouping.currentText() == "Key"
                ),
                "Key column clips key or modifier information",
            )
            require(
                d.detail.open_btn.isVisible() and d.detail.copy_btn.isVisible(),
                "Source actions not visible",
            )
            d.detail.collapse_button.click()
            QApplication.processEvents()
            require(
                d.inspector_show_button.isVisible() and not d.detail.isVisible(),
                "Inspector collapse failed",
            )
            require(
                d.tree.currentIndex().data(ID_ROLE) == binding.id,
                "Inspector collapse changed selection",
            )
            d.inspector_show_button.click()
            QApplication.processEvents()
            require(
                d.detail.isVisible() and d.detail.open_btn.isVisible(), "Inspector restore failed"
            )
            widths.append(d.width())
        report["unified_layout_widths"] = widths
        report["inspector"] = "pass"
    finally:
        d.restoreGeometry(geometry)


def _owner(d, binding):
    """Toggle a real owner through the visibility editor."""
    from PyQt6.QtCore import Qt

    d.visibility_button.click()
    d.visibility_dialog.tabs.setCurrentIndex(1)
    (item,) = d.mods.findItems(binding.mod, Qt.MatchFlag.MatchExactly)
    d.mods.setCurrentItem(item)
    _press(d.mods, Qt.Key.Key_Space)
    d.visibility_dialog.done_button.click()


def _rescan(d, report, guard):
    """Exercise a real two-owner conflict when present, then rescan."""
    from keybind_manager.model import Severity
    from keybind_manager.view import key_parts

    by_id = {b.id: b for b in d.result.binds}
    report["conflict_owner"] = "skip — no two-owner bare conflict"
    for finding in d.result.findings:
        if finding.severity is not Severity.CONFLICT or len(finding.bind_ids) != 2:
            continue
        first, other = (by_id[i] for i in finding.bind_ids)
        if first.mod == other.mod or first.chord.modifiers:
            continue
        _owner(d, first)
        require(
            first.mod in d.selection_text.toolTip().splitlines()
            and _totals(d)["conflicts"] < report["baseline"]["conflicts"],
            "Owner did not clear conflict",
        )
        retained = any(b.mod == first.mod for b in d.result.binds)
        require(not retained, "Unexpected owner visibility")
        _owner(d, first)
        require(_totals(d) == report["baseline"], "Owner did not restore totals")
        report["conflict_owner"] = "pass"
        break

    guard()
    d.pills["conflicts"].click()
    choice = next((by_id[i] for i in d.model.rows), None)
    if choice:
        d.open_filters("Device")
        _check_device(d, choice.chord.device)
        d.filter_panel.done_button.click()
        d.set_key_filter([key_parts(choice)[1]])
        require(choice.id in d.model.rows, "Combined filter lost conflict")
    before, filters, shown = d.result, _choices(d), len(d.model.rows)
    d.rescan_btn.click()
    _wait(d, before)
    guard()
    require(
        _choices(d) == filters and len(d.model.rows) == shown and _totals(d) == report["baseline"],
        "Filtered rescan changed results",
    )
    d.pills["conflicts"].click()
    require(
        not d._category and _choices(d)[:-1] == filters[:-1],
        "Clearing category changed other filters",
    )
    d.set_key_filter([])
    d.open_filters("Device")
    d.device.clear_button.click()
    d.filter_panel.done_button.click()
    require(len(d.model.rows) == report["baseline"]["binds"], "Could not clear combined filters")
    report["filtered_rescan"] = "pass"


def _assumed(d, report):
    from keybind_manager.model import BindStatus, Severity

    def count():
        return sum(f.severity is Severity.ASSUMED for f in d.result.findings)

    d.assume_defaults.click()
    require(d.assume_defaults.isChecked(), "Assumed checks not enabled")
    require(_totals(d) == report["baseline"], "Assumptions changed totals")
    report["assumed"] = count()
    default = next(
        (
            b
            for b in d.result.binds
            if b.status is BindStatus.PLUGIN_DEFAULT
            and any(f.severity is Severity.ASSUMED for f in d.result.by_bind.get(b.id, []))
        ),
        None,
    )
    if not default:
        report["owner"] = "skip — no assumed default on this profile"
        return
    d.pills["overlaps"].click()
    require(default.id not in d.model.rows, "Default shown as confirmed overlap")
    d.pills["overlaps"].click()
    d.conflicts_only.click()
    require(default.id in d.model.rows, "Assumed finding missing")
    _owner(d, default)
    require(count() < report["assumed"], "Owner did not clear assumption")
    _owner(d, default)
    require(count() == report["assumed"], "Owner did not restore assumption")
    d.conflicts_only.click()
    require(_totals(d) == report["baseline"], "Owner changed baseline")
    report["owner"] = "pass"


def _wait_browser(d, browser, timeout=120):
    """Let the browser populate its bounded header-only catalog."""
    from PyQt6.QtCore import QEventLoop
    from PyQt6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        require(d._save_browser is browser and browser.isVisible(), "Save browser closed")
        if not browser.loading:
            return
        time.sleep(0.01)
    raise CheckFailed("Save browser catalog timed out")


def _open_browser(d):
    require(d.save_button.isEnabled(), "Save browser control disabled")
    d.save_button.click()
    browser = d._save_browser
    require(browser is not None, "Save browser did not open")
    _wait_browser(d, browser)
    return browser


def _browser_paths(browser):
    """Obtain visible row paths for exact selection, never for reporting."""
    from PyQt6.QtCore import Qt

    return [
        browser.save_list.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)
        for i in range(browser.save_list.topLevelItemCount())
    ]


def _preview_save(browser, path):
    """Inspect the actual selected row, metadata and optional rendered image."""
    from PyQt6.QtCore import Qt

    from keybind_manager.save_browser import read_entry, read_thumbnail

    require(browser.select_path(path), "Selected save no longer available")
    item = browser.save_list.currentItem()
    require(
        item is not None
        and item.data(0, Qt.ItemDataRole.UserRole) == path
        and browser.use_button.isEnabled(),
        "Browser did not select the exact save",
    )
    entry = read_entry(path)
    details = browser.details.text()
    for label, value in (
        ("Character", entry.character),
        ("Location", entry.location),
        ("Playtime", entry.playtime),
        ("Type", entry.save_type),
    ):
        if value:
            require(f"{label}: {value}" in details, "Browser metadata differs from the save header")
    if entry.level is not None:
        require(f"Level {entry.level}" in details, "Browser character level differs")
    if entry.saved_at is not None:
        require(
            f"Saved: {entry.saved_at.astimezone():%Y-%m-%d %H:%M}" in details,
            "Browser timestamp differs",
        )
    require(
        ("Co-save present" if entry.has_cosave else "Co-save missing") in details,
        "Browser co-save availability differs",
    )
    pixmap = browser.preview.pixmap()
    thumbnail = pixmap is not None and not pixmap.isNull()
    require(thumbnail == (read_thumbnail(entry) is not None), "Save thumbnail did not match")
    return {
        "metadata": bool(entry.character and entry.location and entry.level is not None),
        "thumbnail": thumbnail,
        "cosave": entry.has_cosave,
    }


def _browse_before_scan(d, path, report, guard):
    """Preview, filter and refresh real saves without committing a scan."""
    before, worker, selection = d.result, d._worker, d.selected_save
    browser = _open_browser(d)
    paths = _browser_paths(browser)
    require(path in paths, "Configured save missing from browser")
    metrics = report["save_browser"] = {"listed": len(paths)}
    other = next((candidate for candidate in paths if candidate != path), None)
    metrics["additional_preview"] = (
        _preview_save(browser, other) if other else "skip — only one save listed"
    )
    browser.search.setText(Path(path).name)
    require(path in _browser_paths(browser), "Browser filename search did not find the save")
    browser.search.setText("<Keybind Manager live no matching save 9d5e>")
    require(not _browser_paths(browser), "Browser search did not hide nonmatching saves")
    metrics["filter"] = "pass"
    browser.search.clear()
    browser.refresh_button.click()
    _wait_browser(d, browser)
    require(path in _browser_paths(browser), "Configured save missing after browser refresh")
    metrics["refresh"] = "pass"
    _preview_save(browser, path)
    require(d.result is before and d._worker is worker, "Browsing started a keybind scan")
    browser.cancel_button.click()
    require(
        d._save_browser is None
        and d.selected_save == selection
        and d.result is before
        and d._worker is worker,
        "Cancel changed the selected save or started a scan",
    )
    metrics["cancel"] = "pass"
    guard()
    return metrics


def _saved(d, path, report, guard):
    from keybind_manager.model import BindStatus, SetIn, Severity

    defaults = {b.stable_key for b in d.result.binds if b.status is BindStatus.PLUGIN_DEFAULT}
    guard()
    browser_metrics = _browse_before_scan(d, path, report, guard)
    browser = _open_browser(d)
    browser_metrics["selected_preview"] = _preview_save(browser, path)
    before = d.result
    browser.use_button.click()
    _wait(d, before)
    guard()
    require(d.selected_save == path, "Save selection changed")
    browser_metrics["select"] = "pass"
    saved = [b for b in d.result.binds if b.source.set_in is SetIn.SAVE]
    require(saved, "No supported saved bindings found")
    replaced = [b for b in saved if b.stable_key in defaults]
    for binding in replaced:
        require(
            any(layer.set_in is SetIn.PLUGIN_DEFAULT for layer in binding.layers)
            and sum(b.stable_key == binding.stable_key for b in d.result.binds) == 1,
            "Missing or duplicate default after loading save",
        )
    report["replaced_defaults"] = len(replaced)
    remaining = {b.id for b in d.result.binds if b.status is BindStatus.PLUGIN_DEFAULT}
    require(
        all(
            remaining.intersection(f.bind_ids)
            for b in saved
            for f in d.result.by_bind.get(b.id, [])
            if f.severity is Severity.ASSUMED
        ),
        "Saved binding still has an assumed finding without a default",
    )
    report["saved_bindings"] = len(saved)
    report["save_warnings"] = len(d.result.warnings)
    report["generic_saved"] = _generic_saved_metrics(d.result)
    report["saved_overlaps"] = sum(
        any(f.severity is Severity.OVERLAP for f in d.result.by_bind.get(b.id, [])) for b in saved
    )
    _source_browsing(d, report, guard, saved=True)
    before = d.result
    browser = _open_browser(d)
    _preview_save(browser, path)
    browser.clear_button.click()
    _wait(d, before)
    guard()
    require(
        not d.selected_save and _totals(d) == report["baseline"],
        "Clearing the save did not restore baseline",
    )
    require(
        not _generic_saved_metrics(d.result)["rows"],
        "Generic saved rows remain after clearing save",
    )
    require(
        _source_metrics(d.result)
        == {
            k: report["source_baseline"][k]
            for k in ("rows", "by_source", "by_set_in", "saved_unbound")
        },
        "Save clear changed source population",
    )
    report["source_saved"]["save_clear"] = "pass"
    report["generic_saved_clear"] = "pass"
    browser_metrics["clear"] = "pass"
    report["save"] = "pass" if replaced else "skip — no matching plugin default"
    report["overlap"] = "pass" if report["saved_overlaps"] else "skip — no saved overlap"


def _reason(error):
    return str(error) if isinstance(error, CheckFailed) else type(error).__name__


def run(target: Target, identify, read, make, save=None) -> dict:
    """Run against the confirmed host and recheck persistence even on failure.

    Args:
        target: Confirmed instance, profile and installed plugin identity.
        identify: Read the current host identity.
        read: Read the plugin's settings from MO2.
        make: Create a KeybindDialog using the supplied private store.
        save: Optional path explicitly selected from this profile's saves.

    Returns:
        Local evidence with counts and blockers, without paths or save names.
    """
    from keybind_manager.build_info import window_title

    report = {
        "profile": target.profile,
        "version": target.version,
        "build": target.build or "unstamped",
        "categories": {},
        "save": "not run" if save else "skip — no save selected",
        "restored": False,
        "blockers": [],
    }
    original = start = None

    def guard():
        require(identify() == target, "Instance, profile or build changed")

    step = "Starting scan"
    try:
        guard()
        original = deepcopy(read())
        with _opened(make, original, guard) as d:
            report["initial_scan"] = "pass"
            require(
                d.windowTitle() == window_title(target.version, target.build),
                "Unexpected dialog build",
            )
            start = _choices(d)
            report["starting"] = _totals(d)
            report["warnings"] = len(d.result.warnings)
        step = "Baseline"
        clean = {
            **original,
            "device": "All",
            "key_filter": [],
            "key_groups": [],
            "modifiers": "",
            "source_filters": [],
            "set_in_filters": [],
            "assume_defaults": "",
            "hidden_contexts": "",
            "excluded_mods": "",
        }
        with _opened(make, clean, guard) as d:
            baseline = report["baseline"] = _totals(d)
            require(
                not d.selected_save
                and baseline["binds"] > 0
                and len(d.model.rows) == baseline["binds"],
                "Expected an unfiltered no-save baseline",
            )
            require(
                not _generic_saved_metrics(d.result)["rows"],
                "Generic saved rows in no-save baseline",
            )
            report["generic_saved_baseline"] = "pass"
            step = "Source and provenance"
            _source_browsing(d, report, guard)
            step = "Table groups"
            _table_groups(d, report)
            step = "Categories"
            _categories(d, report)
            step = "Unified browsing"
            _unified_browsing(d, report)
            step = "Conflict and rescan"
            _rescan(d, report, guard)
            step = "Assumed defaults"
            _assumed(d, report)
            if save:
                step = "Selected save"
                _saved(d, save, report, guard)
    except Exception as exc:
        report["blockers"].append(f"{step} — {_reason(exc)}")
    finally:
        if original is not None:
            try:
                guard()
                fresh = read()
                require(fresh == original, "Persistent choices changed")
                with _opened(make, fresh, guard) as d:
                    require(start is not None, "Reopened choices lack a baseline")
                    changes = _choice_changes(start, _choices(d))
                    require(not changes, "Reopened choices differ: " + changes)
                    require(_totals(d) == report["starting"], "Reopened totals differ")
                guard()
                require(read() == original, "Settings changed after reopen")
                report["restored"] = True
            except Exception as exc:
                report["blockers"].append("Restoration — " + _reason(exc))
    return report


TITLE = "Keybind Manager live checks"
REQUEST_ENV = "KBM_LIVE_REQUEST"
SETTINGS = (
    "geometry",
    "group_by",
    "device",
    "key_filter",
    "key_groups",
    "modifiers",
    "source_filters",
    "set_in_filters",
    "hidden_contexts",
    "excluded_mods",
    "assume_defaults",
    "context_overrides",
    "contexts_group",
    "contexts_overridden_only",
)


def _target(org):
    """Bind the confirmation to the running MO2 and installed plugin."""
    from PyQt6.QtCore import QCoreApplication

    from keybind_manager import plugin_tools
    from keybind_manager.build_info import read_build

    root = Path(QCoreApplication.applicationFilePath()).resolve().parent
    package = root / "plugins" / "keybind_manager"
    require(
        Path(plugin_tools.__file__).resolve().parent == package.resolve(),
        "Keybind Manager is not from this MO2 installation",
    )
    instance = Path(org.basePath())
    require(instance.is_absolute() and instance.is_dir(), "Invalid MO2 instance base directory")
    profile = org.profileName()
    require(profile and profile == org.profile().name(), "No stable profile")
    return Target(
        str(instance.resolve()), profile, plugin_tools.VERSION.canonicalString(), read_build() or ""
    )


def _read_settings(org):
    """Read the persisted dialog choices without writing to MO2."""
    data = {}
    for key in SETTINGS:
        value = org.persistent("Keybind Manager", key, None)
        if value is not None:
            data[key] = value
    return data


def _make_dialog(org, parent, target, store):
    """Create the deployed dialog using an isolated settings store."""
    from keybind_manager.ui.dialog import KeybindDialog
    from keybind_manager.vfs import OrganizerVfs, profile_saves

    return KeybindDialog(
        lambda: OrganizerVfs(org),
        target.profile,
        store,
        parent,
        version=target.version,
        saves=lambda: profile_saves(org, target.profile),
    )


def _run_host(org, parent, target, save):
    """Run the same live scenarios for interactive and unattended requests."""
    return run(
        target,
        lambda: _target(org),
        lambda: _read_settings(org),
        lambda store: _make_dialog(org, parent, target, store),
        save,
    )


def _select_save(paths: list[str], selection: str | None) -> str | None:
    """Resolve an exact filename or absolute path in the active profile.

    Never silently substitute the newest save when a selection is missing.
    """
    if selection is None:
        return None
    requested = Path(selection)
    if requested.is_absolute():
        matches = [p for p in paths if Path(p).resolve() == requested.resolve()]
    else:
        matches = [p for p in paths if Path(p).name.casefold() == selection.casefold()]
    require(len(matches) == 1, "Configured save missing or ambiguous")
    try:
        with Path(matches[0]).open("rb") as source:
            source.read(1)
    except OSError:
        raise CheckFailed("Configured save is inaccessible") from None
    return matches[0]


def _fingerprint(org) -> dict:
    """Hash persisted choices and viewer settings without exposing values."""
    from keybind_manager.plugin_tools import settings_paths

    settings = json.dumps(_read_settings(org), sort_keys=True, ensure_ascii=False).encode("utf-8")
    paths = settings_paths(org)
    viewer = None
    if paths is not None:
        viewer = [
            hashlib.sha256(path.read_bytes()).hexdigest()
            if path is not None and path.exists()
            else None
            for path in paths
        ]
    return {"settings": hashlib.sha256(settings).hexdigest(), "viewer": viewer}


def _automated(org, parent, request: dict) -> dict:
    """Execute a requested phase after validating the actual host identity."""
    from keybind_manager.vfs import profile_saves

    expected = Target(**request["target"])
    target = _target(org)
    require(target == expected, "Unexpected instance, profile or build")
    initial = _fingerprint(org)
    if request["phase"] == "verify":
        require(
            initial == request["initial"],
            "Persistent choices or viewer settings changed after restart",
        )
        return {"restored_after_restart": True, "blockers": []}
    require(request["phase"] == "run", "Unknown live-check phase")
    try:
        save = _select_save(profile_saves(org, target.profile), request["save"])
        report = _run_host(org, parent, target, save)
    except Exception as exc:
        report = {"blockers": [_reason(exc)], "restored": False}
    report["initial"] = initial
    after = _fingerprint(org)
    changes = [name for name in initial if after[name] != initial[name]]
    if changes:
        report["blockers"].append("Fingerprint changed: " + ", ".join(changes))
        report["restored"] = False
    return report


def _startup(org, parent, request_path: str) -> None:
    """Dispatch one explicit startup request, write evidence and close MO2."""
    import logging

    from PyQt6.QtCore import QTimer

    try:
        request = json.loads(Path(request_path).read_text(encoding="utf-8"))
        path = Path(request["report"])
        try:
            report = _automated(org, parent, request)
        except Exception as exc:
            logging.exception("Unattended live checks failed")
            report = {"blockers": [_reason(exc)]}
        report.update(run_id=request["run_id"], phase=request["phase"])
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        QTimer.singleShot(0, parent.close)


def _queue_startup(org, parent, request_path: str) -> None:
    """Wait until MO2 has finished the startup refresh before reading VFS."""
    from PyQt6.QtCore import QTimer

    def refresh_complete():
        QTimer.singleShot(0, lambda: _startup(org, parent, request_path))

    def ui_ready():
        org.onNextRefresh(refresh_complete, True)

    QTimer.singleShot(0, ui_ready)


def display(org, parent) -> None:
    """Confirm the host and optional save, then record local JSON evidence."""
    from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox

    from keybind_manager.ui.dialog import KeybindDialog
    from keybind_manager.vfs import profile_saves
    from keybind_manager.view import save_caption

    require(
        not any(
            isinstance(w, KeybindDialog) and w.isVisible() for w in QApplication.topLevelWidgets()
        ),
        "Close Keybind Manager before running checks",
    )
    target = _target(org)
    question = (
        f"Instance — {target.instance}\nProfile — {target.profile}\n"
        f"Keybind Manager {target.version} · {target.build or 'unstamped'}\n\n"
        "Run live checks using private settings? The tool will reopen "
        "the dialog and write a report in the instance’s logs folder."
    )
    buttons = QMessageBox.StandardButton
    if (
        QMessageBox.question(parent, TITLE, question, buttons.Yes | buttons.No, buttons.No)
        != buttons.Yes
    ):
        return
    paths = profile_saves(org, target.profile)
    save = None
    if paths:
        names = ["Skip saved-key check"] + [
            f"{i} · {save_caption(Path(path).name)}" for i, path in enumerate(paths, 1)
        ]
        choice, ok = QInputDialog.getItem(parent, TITLE, "Optional save to read", names, 0, False)
        if not ok:
            return
        index = names.index(choice)
        if index:
            save = paths[index - 1]

    report = _run_host(org, parent, target, save)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = Path(target.instance, "logs", f"kbm-live-{stamp}.json")
    path.parent.mkdir(exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, ensure_ascii=False)
    if report["blockers"]:
        message = "\n".join(report["blockers"])
        QMessageBox.warning(parent, TITLE, f"{message}\n\n{path}")
    else:
        QMessageBox.information(
            parent,
            TITLE,
            "Settings and counts verified on reopen.\n"
            f"Scan warnings — {report['warnings']}\n"
            f"Conflict owner — {report['conflict_owner']}\n"
            f"Saved bindings — {report['save']}\n"
            f"Saved overlap — {report.get('overlap', 'not run')}\n"
            f"Assumed owner — {report['owner']}\n\n{path}",
        )


def createPlugin():
    """MO2 entry point. Startup checks require a local explicit request."""
    import logging

    import mobase
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QMessageBox

    class LiveChecks(mobase.IPluginTool):
        def init(self, organizer):
            self.org = organizer
            self.parent_widget = None
            request = os.environ.get(REQUEST_ENV)
            if request:

                def ready(parent):
                    _queue_startup(organizer, parent, request)

                return organizer.onUserInterfaceInitialized(ready)
            return True

        def name(self):
            return TITLE

        def displayName(self):
            return TITLE

        def author(self):
            return "Keybind Manager contributors"

        def description(self):
            return "Check the active profile with temporary dialog settings."

        def tooltip(self):
            return self.description()

        def version(self):
            return mobase.VersionInfo(1, 0, 0)

        def icon(self):
            return QIcon()

        def settings(self):
            return []

        def setParentWidget(self, widget):
            self.parent_widget = widget

        def display(self):
            try:
                display(self.org, self.parent_widget)
            except Exception as exc:
                logging.exception("Live checks could not finish")
                QMessageBox.warning(
                    self.parent_widget, TITLE, f"{_reason(exc)}. Check the MO2 log."
                )

    return LiveChecks()
