import json
import re

import pytest

from contract_dates import Settings, extract_file, extract_text
from contract_dates.classify import NaiveBayes, classify, default_model
from contract_dates.clauses import segment, sentence_spans
from contract_dates.cli import main
from contract_dates.evaluate import run
from contract_dates.readers import read_blocks, text_blocks
from contract_dates.synth import KINDS, classifier_dataset, generate, write_contract


def test_docx_with_numbering_matches_text(tmp_path):
    c = generate("lease", 3)
    docx = write_contract(c, tmp_path, "docx")
    blocks = read_blocks(docx)
    assert [b.label for b in blocks if b.label][:3] == ["1.", "2.", "3."]
    a = extract_file(docx, Settings(date_order=c.date_order))
    b = extract_text(c.text(), "x", Settings(date_order=c.date_order))
    assert [(d.text, d.dates) for d in a.deadlines] == [(d.text, d.dates) for d in b.deadlines]
    assert a.clauses[1].label == "1" and a.clauses[1].heading == "Commencement"


def test_markdown_reader(tmp_path):
    c = generate("nda", 2)
    md = write_contract(c, tmp_path, "md")
    r = extract_file(md, Settings(date_order=c.date_order))
    assert len(r.deadlines) == len(c.gold)


def _minimal_pdf(lines: list[str]) -> bytes:
    body = "BT /F1 10 Tf 40 780 Td 14 TL " + " ".join(f"({x}) Tj T*" for x in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(body)} >>\nstream\n{body}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def test_pdf_text_layer(tmp_path):
    pytest.importorskip("pypdf")
    p = tmp_path / "c.pdf"
    p.write_bytes(_minimal_pdf(["This Agreement is dated as of May 1, 2027 \\(the \"Effective Date\"\\).",
                                "1. Payment. Customer shall pay the deposit within 10 days after the Effective Date."]))
    r = extract_file(p)
    assert r.deadlines[0].dates == ["2027-05-11"]


def test_unsupported_extension(tmp_path):
    p = tmp_path / "x.rtf"
    p.write_text("x")
    with pytest.raises(ValueError):
        read_blocks(p)


def test_clause_splitting_and_sentences():
    blocks = text_blocks("TITLE\n\n1. Rent. Tenant shall pay rent.\nIt is due monthly.\n2.1 Fees. Pay fees.\n\n(a) Sub item.")
    cl = segment(blocks)
    assert [(c.label, c.heading) for c in cl] == [("1", "Rent"), ("2.1", "Fees"), ("(a)", "")]
    assert cl[0].text == "Tenant shall pay rent. It is due monthly."
    text = "Example Holdings Inc. shall pay. Sample Co. will deliver by Jan. 5. Then stop."
    assert len(sentence_spans(text)) == 3


def test_classifier_heldout_and_rules():
    texts, labels = classifier_dataset("test", per_kind=12, seed=7000)
    model = default_model()
    acc = sum(model.predict(t)[0] == y for t, y in zip(texts, labels, strict=True)) / len(texts)
    assert acc >= 0.85
    assert classify("This Agreement shall automatically renew for one year.")[:2] == ("renewal", 0.95)
    assert classify("Tenant shall maintain insurance.")[0] == "insurance"
    assert classify("Customer pays net 30.")[0] == "payment"
    assert classify("Gibberish", use_classifier=False) == ("other", 0.3, "default")


def test_classifier_is_deterministic_and_probabilities_sum_to_one():
    texts, labels = classifier_dataset("train", per_kind=5, seed=1)
    a = NaiveBayes().fit(texts, labels)
    b = NaiveBayes().fit(texts, labels)
    p = a.proba("Tenant shall pay rent monthly")
    assert p == b.proba("Tenant shall pay rent monthly")
    assert abs(sum(p.values()) - 1) < 1e-9


def test_generator_is_deterministic_and_fictional():
    for k in KINDS:
        assert generate(k, 5).text() == generate(k, 5).text()
        text = generate(k, 5).text()
        assert "\u2014" not in text
        for email in re.findall(r"[\w.]+@[\w-]+(?:\.[\w-]+)+", text):
            assert email.endswith("@example.com")


def test_cli_end_to_end(tmp_path, capsys):
    assert main(["generate", "--kind", "vendor", "--seed", "68", "-o", str(tmp_path)]) == 0
    src = tmp_path / "vendor-068.txt"
    out_json = tmp_path / "d.json"
    assert main(["extract", str(src), "-o", str(out_json), "--html", str(tmp_path / "r.html")]) == 0
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["deadlines"] and (tmp_path / "r.html").exists()
    assert main(["extract", str(src), "--fail-on-review"]) == 2
    assert main(["calendar", str(src), "-o", str(tmp_path / "c.ics"), "--remind", "7"]) == 0
    assert "TRIGGER:-P7D" in (tmp_path / "c.ics").read_text(encoding="utf-8")
    capsys.readouterr()
    assert main(["explain", str(src), "d01"]) == 0
    assert "1. Found in" in capsys.readouterr().out
    assert main(["explain", str(src), "no such thing"]) == 1
    assert main(["extract", str(tmp_path / "missing.txt")]) == 1


def test_eval_small_corpus():
    r = run(per_kind=2, seed=0)
    assert r["contracts"] == 10
    assert r["recall"] > 0.9 and r["precision"] > 0.9
    assert r["exact_date_accuracy"] > 0.9
    assert set(r["type_accuracy"]) == {"rules", "rules+classifier"}
