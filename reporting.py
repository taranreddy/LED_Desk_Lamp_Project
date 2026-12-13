"""Dependency-free PDF production report generation."""

from __future__ import annotations

import os
import textwrap
import time
import unicodedata
from typing import Iterable, List, Tuple


def _ascii(text: object) -> str:
    normalized = unicodedata.normalize("NFKD", str(text))
    return normalized.encode("ascii", "replace").decode("ascii")


def _pdf_escape(text: str) -> str:
    return _ascii(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _report_lines(snapshot: dict) -> List[Tuple[str, str]]:
    lines: List[Tuple[str, str]] = [
        ("title", "LED BEDSIDE LAMP - PRODUCTION REPORT"),
        ("normal", f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(snapshot['generated_at']))}"),
        ("normal", "Production history for this application session"),
        ("space", ""),
        ("heading", "Overall production"),
        ("normal", f"Packaged lamps: {snapshot['total_produced']}"),
        ("normal", f"Rejected parts and lamps: {snapshot['total_rejected']}"),
        ("normal", f"Configured production target: {snapshot['total_target']}"),
        ("normal", f"First-pass yield: {snapshot['yield_pct']:.1f}%"),
        ("space", ""),
        ("heading", "Work-order summary"),
        ("normal", "Order | Name | State | Target | Packaged | Rejected | Yield"),
    ]
    if snapshot["orders"]:
        for order in snapshot["orders"]:
            lines.append((
                "normal",
                f"#{order['order_number']} | {order['name']} | {order['status']} | "
                f"{order['target']} | {order['produced']} | {order['rejected']} | "
                f"{order['yield_pct']:.1f}%",
            ))
            for component, variant in order["parts"].items():
                lines.append((
                    "small",
                    f"    {component.replace('_', ' ').title()}: {variant}",
                ))
    else:
        lines.append(("normal", "No work orders have been configured."))

    lines.extend([("space", ""), ("heading", "Quality rejection log")])
    if snapshot["rejections"]:
        for record in snapshot["rejections"]:
            stamp = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(record["timestamp"])
            )
            lines.append((
                "normal",
                f"Order #{record['order_number']} ({record['order_name']}) - "
                f"{record['item']} at {record['station']}: {record['reason']} "
                f"[{stamp}]",
            ))
    else:
        lines.append(("normal", "No quality rejections recorded."))

    lines.extend([("space", ""), ("heading", "Lamp genealogy")])
    if snapshot["genealogy"]:
        for lamp in snapshot["genealogy"]:
            stamp = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(lamp["timestamp"])
            )
            lines.append((
                "normal",
                f"Lamp #{lamp['serial']} - Order #{lamp['order_number']} "
                f"{lamp['order_name']} [{stamp}]",
            ))
            for component in lamp["components"]:
                lines.append((
                    "small",
                    f"    {component['name'].replace('_', ' ').title()}: "
                    f"#{component['serial']} | {component['variant']} | "
                    f"{component['machine']}",
                ))
    else:
        lines.append(("normal", "No packaged lamps have been traced yet."))
    return lines


def _paginate(lines: Iterable[Tuple[str, str]]) -> List[List[Tuple[str, str]]]:
    pages: List[List[Tuple[str, str]]] = []
    current: List[Tuple[str, str]] = []
    for style, text in lines:
        if style == "space":
            current.append((style, text))
            continue
        wrapped = textwrap.wrap(_ascii(text), width=94) or [""]
        for line in wrapped:
            if len(current) >= 48:
                pages.append(current)
                current = []
            current.append((style, line))
    if current or not pages:
        pages.append(current)
    return pages


def create_production_report(snapshot: dict, output_path: str) -> str:
    """Write all session production, rejection, and genealogy data to a PDF."""
    pages = _paginate(_report_lines(snapshot))
    objects: List[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids ["
        + b" ".join(f"{5 + index * 2} 0 R".encode("ascii")
                    for index in range(len(pages)))
        + b"] /Count "
        + str(len(pages)).encode("ascii")
        + b" >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]

    for page_number, lines in enumerate(pages, start=1):
        commands = []
        y = 790
        for style, text in lines:
            if style == "space":
                y -= 8
                continue
            font, size, leading = {
                "title": ("F2", 16, 25),
                "heading": ("F2", 11, 18),
                "small": ("F1", 8, 12),
                "normal": ("F1", 9, 14),
            }[style]
            commands.append(
                f"BT /{font} {size} Tf 48 {y} Td ({_pdf_escape(text)}) Tj ET"
            )
            y -= leading
        commands.append(
            f"BT /F1 8 Tf 48 28 Td (Page {page_number} of {len(pages)}) Tj ET"
        )
        content = ("\n".join(commands) + "\n").encode("ascii")
        page_object_id = 5 + page_number * 2 - 2
        content_object_id = page_object_id + 1
        objects.extend([
            (
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
                f"/Contents {content_object_id} 0 R >>"
            ).encode("ascii"),
            b"<< /Length " + str(len(content)).encode("ascii")
            + b" >>\nstream\n" + content + b"endstream",
        ])

    pdf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{object_id} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )

    directory = os.path.dirname(os.path.abspath(output_path))
    if not os.path.isdir(directory):
        raise FileNotFoundError(f"Report destination does not exist: {directory}")
    with open(output_path, "wb") as handle:
        handle.write(pdf)
    return output_path
