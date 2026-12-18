"""Presentation-only cleanup; source records and tool traces remain intact."""
import re


def direct_answer(text: str) -> str:
    lines = []; references = False
    for line in text.replace('*', '').splitlines():
        if re.match(r'^\s*#{0,6}\s*(?:參考資料|參考來源|資料來源|資料出處|References)\s*[:：]?\s*$', line, re.I):
            references = True
            continue
        if references:
            continue
        if re.match(r'^\s*(?:來源|出處|資料來源|參考來源|參考資料|Source)\s*[:：]', line, re.I):
            continue
        if re.match(r'^\s*(?:[-\d.]+\s*)?https?://\S+\s*$', line):
            continue
        line = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', line)
        line = re.sub(r'(?:\s+|(?<=[。；])|[（(])(?:來源|出處|參考資料|參考來源)\s*[:：].*$', '', line)
        line = re.sub(r'\[\d+\]|【(?:來源|出處|\d+)[^】]*】', '', line)
        lines.append(line)
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()
