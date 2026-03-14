"""Export transcripts to DOCX, PDF, TXT."""
import io
from docx import Document
from docx.shared import Pt, RGBColor, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from fpdf import FPDF

SPEAKER_COLORS = [
    (79, 70, 229),   # indigo
    (8, 145, 178),   # cyan
    (5, 150, 105),   # green
    (217, 119, 6),   # amber
    (220, 38, 38),   # red
    (124, 58, 237),  # violet
    (219, 39, 119),  # pink
    (13, 148, 136),  # teal
]


def _fmt_time(sec: float) -> str:
    m = int(sec // 60)
    s = int(sec % 60)
    return f"{m}:{s:02d}"


def _get_label(seg: dict, label_map: dict) -> str:
    return label_map.get(seg["dg_speaker"], f"Спикер {seg['dg_speaker'] + 1}")


def _build_label_map(speaker_mappings: list[dict]) -> dict:
    m = {}
    for sm in speaker_mappings:
        m[sm["dg_speaker"]] = sm.get("speaker_label") or f"Спикер {sm['dg_speaker'] + 1}"
    return m


def export_txt(transcript: dict) -> bytes:
    label_map = _build_label_map(transcript.get("speaker_mappings", []))
    lines = []
    title = transcript.get("title") or transcript.get("original_filename", "Транскрипция")
    lines.append(title)
    lines.append("=" * len(title))
    dur = transcript.get("duration", 0)
    lines.append(f"Длительность: {_fmt_time(dur)}  |  Спикеров: {transcript.get('speakers_count', 0)}")
    lines.append("")

    for seg in transcript.get("segments", []):
        label = _get_label(seg, label_map)
        time = f"[{_fmt_time(seg['start_time'])} — {_fmt_time(seg['end_time'])}]"
        lines.append(f"{time} {label}:")
        lines.append(seg["text"])
        lines.append("")

    return "\n".join(lines).encode("utf-8")


def export_docx(transcript: dict) -> bytes:
    label_map = _build_label_map(transcript.get("speaker_mappings", []))
    doc = Document()

    # Title
    title = transcript.get("title") or transcript.get("original_filename", "Транскрипция")
    p = doc.add_heading(title, level=1)

    # Meta
    dur = transcript.get("duration", 0)
    meta = doc.add_paragraph()
    meta.paragraph_format.space_after = Pt(12)
    run = meta.add_run(
        f"Длительность: {_fmt_time(dur)}  |  Спикеров: {transcript.get('speakers_count', 0)}  |  "
        f"Точность: {round((transcript.get('confidence', 0)) * 100)}%"
    )
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(100, 116, 139)

    # Segments
    for seg in transcript.get("segments", []):
        label = _get_label(seg, label_map)
        color = SPEAKER_COLORS[seg["dg_speaker"] % len(SPEAKER_COLORS)]
        time_str = f"{_fmt_time(seg['start_time'])} — {_fmt_time(seg['end_time'])}"

        p = doc.add_paragraph()
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(2)

        # Speaker name in color
        run_name = p.add_run(f"{label}  ")
        run_name.bold = True
        run_name.font.size = Pt(10)
        run_name.font.color.rgb = RGBColor(*color)

        # Timestamp
        run_time = p.add_run(time_str)
        run_time.font.size = Pt(8)
        run_time.font.color.rgb = RGBColor(148, 163, 184)

        # Text
        p_text = doc.add_paragraph(seg["text"])
        p_text.paragraph_format.space_after = Pt(8)
        for run in p_text.runs:
            run.font.size = Pt(11)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_pdf(transcript: dict) -> bytes:
    label_map = _build_label_map(transcript.get("speaker_mappings", []))

    pdf = FPDF()
    pdf.add_page()

    # Register a Unicode font
    pdf.add_font("DejaVu", "", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    pdf.add_font("DejaVu", "B", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")

    # Title
    title = transcript.get("title") or transcript.get("original_filename", "Транскрипция")
    pdf.set_font("DejaVu", "B", 16)
    pdf.cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")

    # Meta
    dur = transcript.get("duration", 0)
    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(
        0, 6,
        f"Длительность: {_fmt_time(dur)}  |  Спикеров: {transcript.get('speakers_count', 0)}  |  "
        f"Точность: {round((transcript.get('confidence', 0)) * 100)}%",
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(6)

    # Segments
    for seg in transcript.get("segments", []):
        label = _get_label(seg, label_map)
        color = SPEAKER_COLORS[seg["dg_speaker"] % len(SPEAKER_COLORS)]
        time_str = f"{_fmt_time(seg['start_time'])} — {_fmt_time(seg['end_time'])}"

        # Speaker label
        pdf.set_font("DejaVu", "B", 9)
        pdf.set_text_color(*color)
        pdf.cell(0, 5, f"{label}  ({time_str})", new_x="LMARGIN", new_y="NEXT")

        # Text
        pdf.set_font("DejaVu", "", 10)
        pdf.set_text_color(30, 41, 59)
        pdf.multi_cell(0, 5, seg["text"])
        pdf.ln(3)

        # Check if we need a new page
        if pdf.get_y() > 270:
            pdf.add_page()

    return bytes(pdf.output())
