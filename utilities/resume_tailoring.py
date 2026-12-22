"""Expose editable resume text while keeping its LaTeX layout local."""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict

from utilities.latex import ResumePageCountError, compile_resume_pdf


class ResumeEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot: int
    text: str


class ResumeEdits(BaseModel):
    """Replacement text for the resume slots that benefit from tailoring."""

    model_config = ConfigDict(extra="forbid")

    edits: list[ResumeEdit]


@dataclass(frozen=True)
class ResumeSlot:
    label: str
    text: str
    start: int
    end: int


_SECTION = re.compile(r"^\\section\{([^{}]+)\}[^\S\n]*\n", re.MULTILINE)
_ITEM = re.compile(r"^[ \t]*\\item[ \t]+([^\n]+)(?=\n[ \t]*\\(?:item\b|end\{itemize\}))", re.MULTILINE)
_ENTRY = re.compile(r"^\\textbf\{([^{}]+)\}[^\n]*\n(?:\\textit\{([^{}]+)\})?", re.MULTILINE)
_EDITABLE_LISTS = {"experience", "skills", "projects"}
_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "#": r"\#",
    "%": r"\%",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "<": r"\textless{}",
    ">": r"\textgreater{}",
    "×": r"\ensuremath{\times}",
}
_LATEX_LITERALS = {encoded: plain for plain, encoded in _LATEX_ESCAPES.items()}
_LATEX_LITERALS[r"$\times$"] = "×"
_LATEX_TOKEN = re.compile("|".join(re.escape(token) for token in _LATEX_LITERALS))


def resume_slots(template: str) -> list[ResumeSlot]:
    """Find plain-text slots in the existing summary, role, skills, and project sections."""
    slots = []
    start_of_body = template.index(r"\begin{document}")
    end_of_body = template.rindex(r"\end{document}")
    sections = list(_SECTION.finditer(template, start_of_body, end_of_body))
    for index, section in enumerate(sections):
        start = section.end()
        end = sections[index + 1].start() if index + 1 < len(sections) else end_of_body
        body = template[start:end]
        name = section[1]
        if name.casefold() == "summary" and body.strip():
            text = body.strip()
            offset = start + len(body) - len(body.lstrip())
            _append_slot(slots, name, text, offset)
        elif name.casefold() in _EDITABLE_LISTS:
            for item in _ITEM.finditer(body):
                entries = list(_ENTRY.finditer(body, 0, item.start()))
                label = name
                if entries:
                    label = " / ".join((name, *filter(None, entries[-1].groups())))
                _append_slot(slots, label, item[1], start + item.start(1))
    if not slots:
        raise ValueError("Resume template has no supported text slots for tailoring.")
    return slots


def _append_slot(slots: list[ResumeSlot], label: str, text: str, start: int) -> None:
    # Leave custom commands and formatting in place. Decode only plain LaTeX literals.
    if re.search(r"[\\{}$%]", _LATEX_TOKEN.sub("", text)):
        return
    plain = " ".join(_LATEX_TOKEN.sub(lambda match: _LATEX_LITERALS[match[0]], text).split())
    if plain:
        slots.append(ResumeSlot(label, plain, start, start + len(text)))


def render_resume(template: str, slots: list[ResumeSlot], edits: list[ResumeEdit]) -> str:
    """Apply unique replacements to known slots and escape their plain text for LaTeX."""
    replacements = {}
    for edit in edits:
        if not 1 <= edit.slot <= len(slots) or edit.slot in replacements:
            raise ValueError(f"Resume edits contain an invalid or duplicate slot: {edit.slot}.")
        text = " ".join(edit.text.split())
        if not text:
            raise ValueError(f"Resume edit for slot {edit.slot} is empty.")
        replacements[edit.slot] = text

    for number in sorted(replacements, reverse=True):
        slot = slots[number - 1]
        text = replacements[number]
        if text != slot.text:
            escaped = "".join(_LATEX_ESCAPES.get(char, char) for char in text)
            template = template[:slot.start] + escaped + template[slot.end:]
    return template


async def compile_tailored_resume(
    template: str,
    slots: list[ResumeSlot],
    edits: list[ResumeEdit],
    tex_path: Path,
    latex_engine: str,
) -> tuple[str, Path]:
    """Publish a one-page resume, retrying locally with shorter edits if needed."""
    source = render_resume(template, slots, edits)
    tex_path = tex_path.resolve()
    tex_path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".resume-", dir=tex_path.parent) as workdir:
        staged_tex = Path(workdir) / tex_path.name
        staged_tex.write_text(source, encoding="utf-8")
        try:
            staged_pdf = await compile_resume_pdf(staged_tex, latex_engine, expected_pages=1)
        except ResumePageCountError:
            shorter_edits = [
                edit for edit in edits
                if len(" ".join(edit.text.split())) <= len(slots[edit.slot - 1].text)
            ]
            if not shorter_edits or len(shorter_edits) == len(edits):
                raise
            source = render_resume(template, slots, shorter_edits)
            staged_tex.write_text(source, encoding="utf-8")
            staged_pdf = await compile_resume_pdf(staged_tex, latex_engine, expected_pages=1)

        pdf_path = tex_path.parent / "build" / staged_pdf.name
        pdf_path.parent.mkdir(exist_ok=True)
        staged_tex.replace(tex_path)
        staged_pdf.replace(pdf_path)
    return source, pdf_path


_BRIEF = re.compile(r"^# ([^\n]+\.[\w-]+)\n", re.MULTILINE)
_TERM = re.compile(r"[a-z][a-z0-9+#.-]{2,}\b")


def relevant_resume_evidence(briefs: str | None, job: str, *, budget: int = 6_000) -> str:
    """Select complete, job-relevant excerpts within a per-source character budget."""
    if not briefs or len(briefs) <= budget:
        return briefs or ""

    job_terms = set(_TERM.findall(job.casefold()))
    sources = _BRIEF.split(briefs)
    documents = list(zip(sources[1::2], sources[2::2])) or [("Briefs", briefs)]
    excerpts = []
    for filename, content in documents:
        heading = filename
        for paragraph in re.split(r"\n\s*\n", content.strip()):
            lines = paragraph.splitlines()
            while lines and lines[0].startswith("#"):
                heading = f"{filename} / {lines.pop(0).lstrip('# ').strip()}"
            if lines:
                excerpt = f"[{heading}]\n" + "\n".join(lines)
                overlap = job_terms.intersection(_TERM.findall(excerpt.casefold()))
                excerpts.append((overlap, excerpt))

    frequencies = Counter(term for terms, _ in excerpts for term in terms)
    ranked = sorted(
        enumerate(excerpts),
        key=lambda entry: sum(1 / frequencies[term] for term in entry[1][0]),
        reverse=True,
    )
    selected = []
    for index, (_, excerpt) in ranked:
        if len(excerpt) + 2 <= budget:
            selected.append((index, excerpt))
            budget -= len(excerpt) + 2
    return "\n\n".join(excerpt for _, excerpt in sorted(selected))
