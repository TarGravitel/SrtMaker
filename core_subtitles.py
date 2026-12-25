# -*- coding: utf-8 -*-
import os, re, html, json, time

SUB_EXTS = (".srt", ".ass", ".ssa", ".vtt", ".sub", ".smi")
TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)
TAG_RE = re.compile(r"^\s*(\[[^\]]+\])\s*(.*)$", re.S)

def split_tag(text):
    m = TAG_RE.match(text.strip())
    if m:
        return m.group(1) + " ", m.group(2).strip()
    return "", text.strip()

def make_bracket_tag(tag):
    tag = tag.strip()
    if not tag or tag.lower().startswith("без"):
        return ""
    if tag.startswith("[") and tag.endswith("]"):
        return tag
    return f"[{tag}]"

def set_tag(text, tag):
    _, body = split_tag(text)
    btag = make_bracket_tag(tag)
    if not btag:
        return body
    return f"{btag} {body}".strip()

def strip_any_tag(text):
    _, body = split_tag(text)
    return body.strip()

def strip_gender_tag(text):
    p, b = split_tag(text)
    if p.strip() in ("[М]", "[Ж]", "[M]", "[F]", "[м]", "[ж]"):
        return b
    return text.strip()

def is_junk(text):
    _, b = split_tag(text)
    t = b.strip()
    if not t:
        return True
    if re.search(r"\bm\s+\d+\s+\d+", t) and re.search(r"\d+\s*\|", t):
        return True
    if re.fullmatch(r"[\d\s\|\(\)\[\]m,\.\-_/\\]+", t):
        return True
    return False

def format_time(sec):
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms >= 1000:
        ms = 999
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def format_time_vtt(sec):
    return format_time(sec).replace(",", ".")

def format_time_ass(sec):
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"

def parse_srt_time(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

def parse_ts_generic(ts):
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(parts[0])
    except Exception:
        return 0.0

def parse_time_str(s):
    if s is None:
        return None
    s = s.strip().replace(".", ",")
    if not s:
        return None
    m = TIME_RE.search(s)
    if m:
        return parse_srt_time(*m.groups()[:4])
    m2 = re.match(r"^(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})$", s)
    if m2:
        ms_val = m2.group(4).ljust(3, "0")[:3]
        return parse_srt_time(m2.group(1), m2.group(2), m2.group(3), ms_val)
    m3 = re.match(r"^(\d{1,2}):(\d{2})[,.](\d{1,3})$", s)
    if m3:
        ms_val = m3.group(3).ljust(3, "0")[:3]
        return int(m3.group(1)) * 60 + int(m3.group(2)) + int(ms_val) / 1000.0
    try:
        return float(s.replace(",", "."))
    except Exception:
        return None

def _parse_srt(txt):
    items = []
    for block in re.split(r"\n\s*\n", txt.replace("\r\n", "\n").replace("\r", "\n").strip()):
        lines = [l.strip() for l in block.split("\n") if l.strip()]
        if len(lines) < 2:
            continue
        idx = 1 if lines[0].isdigit() else 0
        if idx >= len(lines):
            continue
        m = TIME_RE.search(lines[idx])
        if not m:
            continue
        s = parse_srt_time(*m.groups()[:4])
        e = parse_srt_time(*m.groups()[4:])
        c = " ".join(lines[idx + 1:]).strip()
        if c:
            items.append([s, e, c])
    return items

def _parse_vtt(txt):
    lines = txt.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    items = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i].strip()
        if "-->" in line:
            m = re.match(
                r"((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})\s*-->\s*((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{3})",
                line
            )
            if m:
                s = parse_ts_generic(m.group(1))
                e = parse_ts_generic(m.group(2))
                i += 1
                tlines = []
                while i < n and lines[i].strip() != "" and "-->" not in lines[i]:
                    tlines.append(lines[i].strip())
                    i += 1
                content = " ".join(tlines).strip()
                content = re.sub(r"<[^>]+>", "", content).strip()
                if content:
                    items.append([s, e, content])
                continue
        i += 1
    return items

def _parse_ass(txt):
    items = []
    in_events = False
    for line in txt.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        st = line.strip()
        if st.lower().startswith("[events]"):
            in_events = True
            continue
        if st.startswith("[") and st.endswith("]") and not st.lower().startswith("[events]"):
            in_events = False
            continue
        if in_events and st.lower().startswith("dialogue:"):
            rest = line.split(":", 1)[1].strip()
            parts = rest.split(",", 9)
            if len(parts) < 10:
                continue
            s = parse_ts_generic(parts[1].strip())
            e = parse_ts_generic(parts[2].strip())
            speaker = parts[4].strip()
            text = parts[9].strip()
            text = re.sub(r"\{[^}]*\}", "", text)
            text = text.replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
            text = re.sub(r"\s+", " ", text).strip()
            if text:
                if speaker and not TAG_RE.match(text):
                    text = f"[{speaker}] {text}"
                items.append([s, e, text])
    return items

def _parse_sub(txt):
    clean = txt.replace("\r\n", "\n").replace("\r", "\n")
    micro = []
    fps = 25.0
    for line in clean.split("\n"):
        st = line.strip()
        if not st:
            continue
        mf = re.match(r"\{1\}\{1\}(\d+(?:\.\d+)?)", st)
        if mf:
            try:
                fps = float(mf.group(1)) or 25.0
            except Exception:
                fps = 25.0
            continue
        m = re.match(r"\{(\d+)\}\{(\d+)\}(.*)", st)
        if m:
            s = int(m.group(1)) / fps
            e = int(m.group(2)) / fps
            text = m.group(3).replace("|", " ").strip()
            if text:
                micro.append([s, e, text])
    if micro:
        return micro

    items = []
    lines = [l.strip() for l in clean.split("\n")]
    i = 0
    while i < len(lines):
        m = re.match(r"(\d{1,2}:\d{2}:\d{2}[.,]\d{2,3}),(\d{1,2}:\d{2}:\d{2}[.,]\d{2,3})", lines[i])
        if m:
            s = parse_ts_generic(m.group(1))
            e = parse_ts_generic(m.group(2))
            i += 1
            tlines = []
            while i < len(lines) and lines[i] != "" and not re.match(r"\d{1,2}:\d{2}:\d{2}", lines[i]):
                tlines.append(lines[i].replace("[br]", " "))
                i += 1
            content = " ".join(tlines).strip()
            if content:
                items.append([s, e, content])
            continue
        i += 1
    return items

def _parse_smi(txt):
    items = []
    parts = re.split(r"<SYNC\s+Start\s*=\s*(\d+)", txt, flags=re.I)
    entries = []
    for k in range(1, len(parts), 2):
        start_ms = int(parts[k])
        block = parts[k + 1] if k + 1 < len(parts) else ""
        p_match = re.search(r"<P[^>]*>(.*?)(?:</P>|</BODY>|<SYNC|$)", block, flags=re.I | re.S)
        raw = p_match.group(1) if p_match else block
        raw = re.sub(r"<[^>]+>", " ", raw)
        raw = html.unescape(raw)
        raw = re.sub(r"\s+", " ", raw).strip()
        entries.append((start_ms, raw))
    for idx, (s_ms, text) in enumerate(entries):
        if not text:
            continue
        next_ms = entries[idx + 1][0] if idx + 1 < len(entries) else s_ms + 3000
        if next_ms <= s_ms:
            next_ms = s_ms + 1000
        items.append([s_ms / 1000.0, next_ms / 1000.0, text])
    return items

def read_subtitles(path):
    txt = None
    for enc in ("utf-8-sig", "utf-8", "cp1251", "utf-16", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                txt = f.read()
            break
        except Exception:
            pass
    if txt is None:
        raise RuntimeError("Не удалось прочитать файл субтитров")

    ext = os.path.splitext(path)[1].lower()
    head = txt[:2000].lower()

    if ext == ".vtt" or "webvtt" in head:
        items = _parse_vtt(txt)
    elif ext in (".ass", ".ssa") or "[events]" in head:
        items = _parse_ass(txt)
    elif ext == ".smi" or "<sync" in head:
        items = _parse_smi(txt)
    elif ext == ".sub" or re.search(r"\{\d+\}\{\d+\}", txt):
        items = _parse_sub(txt)
    else:
        items = _parse_srt(txt)

    if not items:
        for parser in (_parse_srt, _parse_vtt, _parse_ass, _parse_sub, _parse_smi):
            items = parser(txt)
            if items:
                break

    items.sort(key=lambda x: (x[0], x[1]))
    return items

def write_subtitles(path, items):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".vtt":
        out = ["WEBVTT", ""]
        for s, e, t in items:
            out += [f"{format_time_vtt(s)} --> {format_time_vtt(e)}", t.strip().replace("\n", " "), ""]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(out))
    elif ext in (".ass", ".ssa"):
        header = [
            "[Script Info]",
            "ScriptType: v4.00+",
            "PlayResX: 1280",
            "PlayResY: 720",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            "Style: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,2,20,20,30,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
        body = []
        for s, e, t in items:
            txt = t.strip().replace("\n", "\\N")
            body.append(f"Dialogue: 0,{format_time_ass(s)},{format_time_ass(e)},Default,,0,0,0,,{txt}")
        with open(path, "w", encoding="utf-8-sig") as f:
            f.write("\n".join(header + body))
    else:
        out = []
        for i, (s, e, t) in enumerate(items, 1):
            out += [str(i), f"{format_time(s)} --> {format_time(e)}", t.strip(), ""]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(out))

def cleanup_items(items):
    cleaned, seen = [], {}
    for s, e, t in items:
        if is_junk(t):
            continue
        key = (round(s, 3), round(e, 3))
        if key in seen:
            pi = seen[key]
            if len(split_tag(t)[1]) > len(split_tag(cleaned[pi][2])[1]) * 1.2:
                cleaned[pi][2] = t
            continue
        seen[key] = len(cleaned)
        cleaned.append([s, e, t])
    return cleaned