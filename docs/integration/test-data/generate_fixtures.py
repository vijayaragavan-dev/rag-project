"""Generate small, fully synthetic integration fixtures. No confidential data.

Run with the backend virtualenv so PyMuPDF/python-docx are available:
  cd backend
  uv run python ../docs/integration/test-data/generate_fixtures.py
"""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
from docx import Document

OUT = Path(__file__).resolve().parent

RETAIN = "Customer records are retained for seven years after account closure."
ACCESS = "Access to customer records is limited to authorised staff and reviewed quarterly."
INCIDENT = "Security incidents must be reported to the response team within 24 hours."

DOCX_TABLE = [
    ("Control", "Requirement"),
    ("Retention", "Seven years after account closure"),
    ("Access review", "Quarterly"),
]


def build_pdf() -> None:
    document = pymupdf.open()
    first = document.new_page()
    first.insert_text((48, 60), "Northwind Records Policy", fontsize=16)
    first.insert_textbox(pymupdf.Rect(48, 90, 547, 700), RETAIN + "\n\n" + ACCESS, fontsize=11)
    second = document.new_page()
    second.insert_text((48, 60), "Incident Response", fontsize=16)
    second.insert_textbox(pymupdf.Rect(48, 90, 547, 700), INCIDENT, fontsize=11)
    document.save(OUT / "short-policy.pdf")
    document.close()


def build_docx() -> None:
    document = Document()
    document.add_heading("Northwind Access Policy", level=1)
    document.add_paragraph(ACCESS)
    document.add_paragraph(INCIDENT)
    table = document.add_table(rows=len(DOCX_TABLE), cols=2)
    for row_index, values in enumerate(DOCX_TABLE):
        for column_index, value in enumerate(values):
            table.cell(row_index, column_index).text = value
    document.save(OUT / "short-policy.docx")


def build_txt() -> None:
    (OUT / "short-policy.txt").write_text(
        "Northwind Retention Note\n\n" + RETAIN + "\n\n" + ACCESS + "\n",
        encoding="utf-8",
    )


def build_invalid() -> None:
    (OUT / "invalid.exe").write_bytes(b"MZ\x90\x00synthetic-invalid-fixture")


def build_questions() -> None:
    questions = [
        {
            "id": "Q1",
            "question": "How long are customer records retained?",
            "expected_passage": RETAIN,
            "source": "short-policy.pdf",
        },
        {
            "id": "Q2",
            "question": "Who can access customer records and how often is access reviewed?",
            "expected_passage": ACCESS,
            "source": "short-policy.docx",
        },
        {
            "id": "Q3",
            "question": "Within what timeframe must a security incident be reported?",
            "expected_passage": INCIDENT,
            "source": "short-policy.docx",
        },
        {
            "id": "Q4",
            "question": "What is the company holiday policy?",
            "expected_passage": None,
            "source": None,
            "expect_insufficient_evidence": True,
        },
    ]
    (OUT / "questions.json").write_text(
        json.dumps({"dataset": "synthetic-task12a", "not_real_world": True, "questions": questions}, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    build_pdf()
    build_docx()
    build_txt()
    build_invalid()
    build_questions()
    print("Generated synthetic fixtures in", OUT)
