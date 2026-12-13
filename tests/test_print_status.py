"""Unit tests for the print-status normalisation (HTTP text → stable enum)."""

from __future__ import annotations

import pytest

from custom_components.epson_printer.sensor import _print_status


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Available.", "idle"),
        ("Ready", "idle"),
        ("Printing.", "printing"),
        ("Printing (Copy)", "printing"),
        ("Paper jam", "error"),
        ("No paper", "error"),
        ("Not available", "error"),
        ("Unavailable", "error"),
        ("Something odd", None),
    ],
)
def test_print_status_maps_http_text(raw, expected):
    """The raw status string is normalised into a stable enum."""
    data = {"online": True, "product": {"printer_status": raw}}
    assert _print_status(data) == expected


def test_print_status_is_offline_when_unreachable():
    """An unreachable printer reports offline regardless of the cached text."""
    data = {"online": False, "product": {"printer_status": "Available."}}
    assert _print_status(data) == "offline"


def test_print_status_is_unknown_without_a_value():
    """No status text at all → unknown, not a made-up state."""
    assert _print_status({"online": True, "product": {}}) is None
    assert _print_status({"online": True, "product": {"printer_status": "  "}}) is None
