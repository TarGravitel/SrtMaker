# -*- coding: utf-8 -*-
import os, sys, re, time, html, json, queue, threading, subprocess, traceback

TAG_HISTORY_FILE = "srtmaker_tags.json"
MAX_TAG_HISTORY = 50

def load_tag_history():
    try:
        if os.path.exists(TAG_HISTORY_FILE):
            with open(TAG_HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                cleaned = []
                for x in data:
                    s = str(x).strip()
                    if s:
                        cleaned.append(s)
                return cleaned[:MAX_TAG_HISTORY]
    except Exception:
        pass
    return []

def save_tag_history(history):
    try:
        with open(TAG_HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history[:MAX_TAG_HISTORY], f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def log_fatal(msg):
    try:
        with open("srtmaker_error.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass
    print("ОШИБКА:", msg, file=sys.stderr)
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk(); r.withdraw()
        messagebox.showerror("Ошибка SrtMaker", msg + "\n\nПодробности в srtmaker_error.log")
        r.destroy()
    except Exception:
        pass

def ensure_deps():
    if getattr(sys, "frozen", False):
        return
    req = [
        ("faster_whisper", "faster-whisper"),
        ("deep_translator", "deep-translator"),
        ("numpy", "numpy"),
        ("cv2", "opencv-python"),
        ("PIL", "Pillow"),
        ("sounddevice", "sounddevice"),
        ("requests", "requests"),
    ]
    missing = []
    for mod, pkg in req:
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)

    av_need = False
    try:
        import importlib.metadata
        if int(importlib.metadata.version("av").split(".")[0]) >= 19:
            av_need = True
    except Exception:
        av_need = True

    if (missing or av_need) and os.environ.get("SRTMAKER_DEPS_OK") != "1":
        for pkg in missing:
            subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
        if av_need:
            subprocess.call([sys.executable, "-m", "pip", "install", "-q", "av<19"])
        try:
            __import__("zh2ru_idterms")
        except ImportError:
            subprocess.call(
                [sys.executable, "-m", "pip", "install", "-q", "zh2ru-idterms"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        os.environ["SRTMAKER_DEPS_OK"] = "1"
        os.execv(sys.executable, [sys.executable] + sys.argv)

try:
    ensure_deps()
except Exception:
    log_fatal("Не удалось установить зависимости:\n" + traceback.format_exc())
    sys.exit(1)

try:
    import numpy as np, cv2, requests
    from PIL import Image, ImageTk, ImageDraw
    from faster_whisper.audio import decode_audio
    from deep_translator import GoogleTranslator, MyMemoryTranslator
    import sounddevice as sd
except Exception:
    log_fatal("Ошибка импорта:\n" + traceback.format_exc())
    sys.exit(1)

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

# ================= SUBTITLES & TAGS =================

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

def cleanup_items(items, log_cb=None):
    cleaned, seen = [], {}
    rj = rd = 0
    for s, e, t in items:
        if is_junk(t):
            rj += 1
            continue
        key = (round(s, 3), round(e, 3))
        if key in seen:
            pi = seen[key]
            if len(split_tag(t)[1]) > len(split_tag(cleaned[pi][2])[1]) * 1.2:
                cleaned[pi][2] = t
            rd += 1
            continue
        seen[key] = len(cleaned)
        cleaned.append([s, e, t])
    if log_cb and (rj or rd):
        log_cb(f"Очистка субтитров: мусор {rj}, дубли {rd}.")
    return cleaned

# ================= PALLADIUS =================

PINYIN_FB = {
    "zhang": "чжан", "wang": "ван", "li": "ли", "zhao": "чжао", "liu": "лю",
    "chen": "чэнь", "yang": "ян", "huang": "хуан", "zhou": "чжоу", "wu": "у",
    "xu": "сюй", "sun": "сунь", "hu": "ху", "zhu": "чжу", "gao": "гао",
    "lin": "линь", "he": "хэ", "guo": "го", "ma": "ма", "luo": "ло",
    "liang": "лян", "song": "сун", "zheng": "чжэн", "xie": "се", "han": "хань",
    "tang": "тан", "feng": "фэн", "yu": "юй", "dong": "дун", "xiao": "сяо",
    "cheng": "чэн", "cao": "цао", "yuan": "юань", "deng": "дэн", "fu": "фу",
    "shen": "шэнь", "zeng": "цзэн", "peng": "пэн", "lv": "люй", "lu": "лу",
    "jiang": "цзян", "cai": "цай", "jia": "цзя", "ding": "дин", "wei": "вэй",
    "xue": "сюэ", "ye": "е", "yan": "янь", "pan": "пань", "du": "ду",
    "dai": "дай", "xia": "ся", "zhong": "чжун", "tian": "тянь", "ren": "жэнь",
    "fan": "фань", "fang": "фан", "shi": "ши", "yao": "яо", "tan": "тань",
    "liao": "ляо", "zou": "цзоу", "xiong": "сюн", "jin": "цзинь", "hao": "хао",
    "kong": "кун", "bai": "бай", "cui": "цуй", "kang": "кан", "mao": "мао",
    "qiu": "цю", "qin": "цинь", "gu": "гу", "hou": "хоу", "shao": "шао",
    "meng": "мэн", "long": "лун", "wan": "вань", "duan": "дуань", "lei": "лэй",
    "qian": "цянь", "yin": "инь", "yi": "и", "chang": "чан", "qiao": "цяо",
    "lai": "лай", "gong": "гун", "wen": "вэнь", "ming": "мин", "hua": "хуа",
    "jun": "цзюнь", "jie": "цзе", "qing": "цин", "yun": "юнь", "ping": "пин",
    "xin": "синь", "ran": "жань", "ning": "нин", "tao": "тао",
    "rong": "жун", "ron": "жун", "zhun": "чжунь", "zhon": "чжун",
}

CUSTOM_FIXES = {
    "Сунь Рон": "Сунь Жун",
    "Сунь Ронг": "Сунь Жун",
    "Сун Рон": "Сунь Жун",
    "Sun Ron": "Сунь Жун",
    "Sun Rong": "Сунь Жун",
    "Суня Рона": "Сунь Жуна",
    "Рон": "Жун",
    "Ронг": "Жун",
}

def apply_fixes(text):
    for src, dst in sorted(CUSTOM_FIXES.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(src, dst)
    return text

def apply_palladius(text):
    text = apply_fixes(text)
    try:
        import zh2ru_idterms
        tp = getattr(zh2ru_idterms, "translate_person_name", None)
        fs = getattr(zh2ru_idterms, "find_surname_pinyin", None)
        if tp and fs:
            def rep(m):
                sur, giv = m.group(1), m.group(2)
                try:
                    if fs(sur.lower()):
                        res = tp(sur.lower(), giv.lower())
                        if res and res != m.group(0):
                            return res
                except Exception:
                    pass
                return m.group(0)
            text = re.sub(r"\b([A-Z][a-z]+)\s+([A-Z][a-z]+)\b", rep, text)
    except Exception:
        pass

    def fb(m):
        w = m.group(0)
        low = w.lower()
        if low in PINYIN_FB:
            ru = PINYIN_FB[low]
            return ru.capitalize() if w[0].isupper() else ru
        return w

    text = re.sub(r"\b[A-Za-z]{2,}\b", fb, text)
    return apply_fixes(text)

# ================= TRANSLATE =================

LANG_MAP = {"zh": "zh-CN", "en": "en", "ja": "ja", "ru": "ru", "auto": "auto"}

def _yandex_translate(text, src="zh", dst="ru"):
    url = f"https://translate.yandex.net/api/v1/tr.json/translate?srv=android&lang={src}-{dst}"
    r = requests.post(url, data={"text": text}, timeout=15)
    r.raise_for_status()
    data = r.json()
    if data.get("code") == 200 and data.get("text"):
        return "".join(data["text"])
    raise RuntimeError(f"Yandex response error: {data}")

def translate_items(items, src_lang, log_cb, prog_cb):
    if src_lang == "ru":
        return items

    if src_lang in ("zh", "zh-CN", "zh-cn", "zh-Hans"):
        src_short = "zh"
        src_google = "zh-CN"
    elif src_lang in ("en", "en-US", "en-GB"):
        src_short = "en"
        src_google = "en"
    else:
        src_short = src_lang
        src_google = LANG_MAP.get(src_lang, src_lang)

    prefixes, texts = [], []
    for _, _, t in items:
        p, b = split_tag(t)
        prefixes.append(p)
        texts.append(b)

    def yandex_tr_line(txt):
        try:
            return _yandex_translate(txt, src_short, "ru")
        except Exception as e:
            raise RuntimeError(f"Yandex: {e}")

    def mymemory_tr_line(txt):
        try:
            mm_src = "zh-CN" if src_short == "zh" else src_short
            tr = MyMemoryTranslator(source=mm_src, target="ru-RU")
            return tr.translate(txt) or txt
        except Exception as e:
            raise RuntimeError(f"MyMemory: {e}")

    trans = [""] * len(texts)
    google_ok = False
    try:
        log_cb(f"Перевожу через Google ({src_short} → ru)...")
        tr = GoogleTranslator(source=src_google, target="ru")

        def safe_tr(txt, retries=2):
            for att in range(retries):
                try:
                    r = tr.translate(txt)
                    if r:
                        return r
                except Exception:
                    if att < retries - 1:
                        time.sleep(1.0)
            raise RuntimeError("Google не ответил")

        chunks, ci, cl, clen = [], [], [], 0
        for i, t in enumerate(texts):
            if not t.strip():
                trans[i] = t
                continue
            al = len(t) + 1
            if ci and clen + al > 3500:
                chunks.append((ci, cl))
                ci, cl, clen = [], [], 0
            ci.append(i)
            cl.append(t.strip())
            clen += al
        if ci:
            chunks.append((ci, cl))

        if not chunks:
            google_ok = True
        else:
            for k, (idxs, lines) in enumerate(chunks):
                res = safe_tr("\n".join(lines))
                parts = res.split("\n")
                if len(parts) == len(lines):
                    for ix, pt in zip(idxs, parts):
                        trans[ix] = pt.strip()
                else:
                    for ix, ln in zip(idxs, lines):
                        trans[ix] = safe_tr(ln)
                        time.sleep(0.25)
                prog_cb(65 + int(10 * (k + 1) / max(1, len(chunks))))
                time.sleep(0.6)
            google_ok = True

    except Exception as e:
        log_cb(f"Google недоступен ({e}). Переключаюсь на Яндекс...")

    if not google_ok:
        yandex_ok = False
        try:
            log_cb("Перевожу через Яндекс...")
            for i, t in enumerate(texts):
                if not t.strip():
                    trans[i] = t
                    continue
                trans[i] = yandex_tr_line(t)
                if i % 3 == 0:
                    prog_cb(65 + int(15 * (i + 1) / max(1, len(texts))))
                time.sleep(0.25)
            yandex_ok = True
        except Exception as e:
            log_cb(f"Яндекс недоступен ({e}). Переключаюсь на MyMemory...")

        if not yandex_ok:
            for i, t in enumerate(texts):
                if not t.strip():
                    trans[i] = t
                    continue
                try:
                    trans[i] = mymemory_tr_line(t)
                except Exception as e:
                    log_cb(f"MyMemory ошибка на строке {i+1}: {e}")
                    trans[i] = t
                if i % 3 == 0:
                    prog_cb(65 + int(15 * (i + 1) / max(1, len(texts))))
                time.sleep(0.25)

    for i in range(len(items)):
        result_text = (trans[i] or texts[i]).strip()
        items[i][2] = (prefixes[i] + result_text).strip()

    return items

# ================= PIPELINE =================

AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".mp4", ".mov", ".mkv", ".avi", ".webm")

def find_audio(base):
    b = os.path.splitext(base)[0]
    for ext in AUDIO_EXTS:
        if os.path.exists(b + ext):
            return b + ext
    return None

def find_subtitle(base):
    b = os.path.splitext(base)[0]
    for ext in SUB_EXTS:
        if os.path.exists(b + ext):
            return b + ext
    return None

def process_task(input_path, options, log_cb, prog_cb):
    explicit_srt = options.get("explicit_srt_path")
    media_path = options.get("explicit_media_path")

    srt_path = None
    if explicit_srt and os.path.exists(explicit_srt):
        srt_path = explicit_srt
    elif input_path.lower().endswith(SUB_EXTS) and os.path.exists(input_path):
        srt_path = input_path
    elif options.get("use_existing_srt") and media_path:
        cand = find_subtitle(media_path)
        if cand:
            srt_path = cand

    if srt_path and not media_path:
        media_path = find_audio(srt_path)

    if not srt_path:
        raise RuntimeError("Не найден файл субтитров. Выбери .srt/.ass/.vtt/.sub/.smi.")

    log_cb(f"Читаю субтитры: {os.path.basename(srt_path)}")
    items = read_subtitles(srt_path)
    prog_cb(40)

    if not items:
        raise RuntimeError("Файл субтитров пуст или не распознан.")

    items = cleanup_items(items, log_cb)
    prog_cb(60)

    if options["palladius"]:
        for i in range(len(items)):
            items[i][2] = apply_palladius(items[i][2])

    if options["translate"]:
        sample = " ".join(split_tag(t)[1] for _, _, t in items)[:500]
        if re.search(r"[\u4e00-\u9fff]", sample):
            src = "zh"
        elif re.search(r"[А-Яа-яЁё]", sample):
            src = "ru"
        elif re.search(r"[\u3040-\u30ff]", sample):
            src = "ja"
        else:
            src = "en"
        if src != "ru":
            items = translate_items(items, src, log_cb, prog_cb)
        else:
            log_cb("Текст уже на русском — перевод не нужен.")
    prog_cb(88)

    if options["palladius"]:
        for i in range(len(items)):
            items[i][2] = apply_palladius(items[i][2])
    prog_cb(95)

    base, _ = os.path.splitext(srt_path)
    suggested_out = base + "_ru.srt"

    prog_cb(100)
    log_cb("Готово (в памяти). Проверь и сохрани кнопкой «Сохранить...».")
    return suggested_out, items

# ================= GUI =================

BG = "#181825"; CARD = "#1e1e2e"; CARD2 = "#282a3a"
ACCENT = "#89b4fa"; GREEN = "#a6e3a1"; RED = "#f38ba8"
TEXT = "#cdd6f4"; MUTED = "#a6adc8"

class SrtApp:
    def __init__(self, root):
        self.root = root
        root.title("SrtMaker — субтитры, роли, осциллограф")
        root.geometry("1280x1020")
        root.configure(bg=BG)
        root.minsize(1100, 860)

        self.status_var = tk.StringVar(value="Выбери файл субтитров и видео/аудио для предпросмотра")
        self.time_var = tk.StringVar(value="00:00:00,000 / 00:00:00,000")
        self.thresh_label = tk.StringVar(value="Порог: 185 Гц")
        self.log_q = queue.Queue()
        self.busy = False

        self.duration = 0.0
        self.current_time = 0.0
        self.audio_data = None
        self.sr = 16000
        self.video_cap = None
        self.is_video = False
        self.is_playing = False
        self.play_start_wall = 0.0
        self.play_start_pos = 0.0
        self.play_job = None
        self.current_photo = None
        self.preview_size = (480, 270)
        self.oscope_size = (480, 150)
        self.oscope_window = 1.0
        self.oscope_photo = None

        self.items = []
        self.checked = set()
        self.selected_index = None
        self.out_path = None

        self.undo_stack = []
        self.undo_max = 50

        self._no_seek_idx = None
        self._auto_row = None

        self.tag_history = load_tag_history()

        self._build_ui()
        self._poll_log()

        try:
            root.bind_all("<Control-z>", lambda e: self.undo())
            root.bind_all("<Control-Z>", lambda e: self.undo())
            root.bind_all("<Control-s>", lambda e: self.save_srt_dialog(False))
        except Exception:
            pass

    def _card(self, parent, **kw):
        f = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground="#313244")
        f.pack(**kw)
        return f

    def _on_thresh(self, v):
        try:
            self.thresh_label.set(f"Порог: {int(round(float(v)))} Гц")
        except Exception:
            pass

    def _build_ui(self):
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=14, pady=(10, 6))
        tk.Label(top, text="SrtMaker", font=("Segoe UI", 18, "bold"),
                 bg=BG, fg=TEXT).grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 12))

        tk.Label(top, text="Видео/аудио:", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).grid(row=0, column=1, sticky="e", padx=(0, 6))
        self.media_path = tk.StringVar()
        tk.Entry(top, textvariable=self.media_path, state="readonly",
                 bg=CARD2, fg=TEXT, relief="flat", font=("Segoe UI", 10)).grid(
            row=0, column=2, sticky="ew", ipady=5)
        tk.Button(top, text="Выбрать видео/аудио...", command=self.choose_media,
                  bg=ACCENT, fg="#11111b", relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=10, pady=4).grid(row=0, column=3, padx=(8, 0))

        tk.Label(top, text="Субтитры (.srt/.ass/.vtt/.sub/.smi):", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).grid(row=1, column=1, sticky="e", padx=(0, 6), pady=(4, 0))
        self.srt_path_var = tk.StringVar()
        tk.Entry(top, textvariable=self.srt_path_var, state="readonly",
                 bg=CARD2, fg=TEXT, relief="flat", font=("Segoe UI", 10)).grid(
            row=1, column=2, sticky="ew", ipady=5, pady=(4, 0))
        tk.Button(top, text="Выбрать субтитры...", command=self.choose_srt,
                  bg=ACCENT, fg="#11111b", relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=10, pady=4).grid(
            row=1, column=3, padx=(8, 0), pady=(4, 0))
        top.columnconfigure(2, weight=1)

        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=14, pady=6)

        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="y", padx=(0, 10))

        prev_card = self._card(left, fill="x", pady=(0, 8))
        self.preview_label = tk.Label(prev_card, bg="#11111b", width=480, height=270)
        self.preview_label.pack(padx=10, pady=10)
        self.preview_label.bind("<Button-1>", lambda e: self.toggle_play())

        ctrl = tk.Frame(prev_card, bg=CARD)
        ctrl.pack(fill="x", padx=10, pady=(0, 10))
        self.btn_play = tk.Button(ctrl, text="▶ Играть", command=self.toggle_play,
                                  bg=GREEN, fg="#11111b", relief="flat",
                                  font=("Segoe UI", 10, "bold"), padx=10, pady=4)
        self.btn_play.pack(side="left")
        tk.Button(ctrl, text="⏮ В начало",
                  command=lambda: self.seek(0.0, reset_selection=True),
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 10), padx=10, pady=4).pack(side="left", padx=(8, 0))
        tk.Label(ctrl, textvariable=self.time_var, bg=CARD, fg=MUTED,
                 font=("Consolas", 9)).pack(side="right")

        self.scale = ttk.Scale(left, from_=0.0, to=1.0, orient="horizontal",
                               command=self._on_scale)
        self.scale.pack(fill="x", pady=(0, 8))

        osc_card = self._card(left, fill="x", pady=(0, 8))
        self.osc_title_var = tk.StringVar(
            value="Осциллограф (окно 1.00 с) — клик/перетаскивание для перемотки, колесо — масштаб")
        tk.Label(osc_card, textvariable=self.osc_title_var,
                 font=("Segoe UI", 8, "bold"), bg=CARD, fg=TEXT).pack(anchor="w", padx=10, pady=(6, 2))
        self.oscope_label = tk.Label(osc_card, bg="#0c0c14", width=480, height=150, cursor="hand2")
        self.oscope_label.pack(padx=10, pady=(0, 8))
        self.oscope_label.bind("<Button-1>", self._on_oscope_click)
        self.oscope_label.bind("<B1-Motion>", self._on_oscope_click)
        self.oscope_label.bind("<MouseWheel>", self._on_oscope_wheel)

        tag_card = self._card(left, fill="x")
        tk.Label(tag_card, text="Метки (работа на слух, Ctrl/Shift — несколько строк)",
                 font=("Segoe UI", 10, "bold"), bg=CARD, fg=TEXT).pack(anchor="w", padx=10, pady=(8, 4))

        r1 = tk.Frame(tag_card, bg=CARD)
        r1.pack(fill="x", padx=10, pady=(0, 6))
        for label, tag in (("+ [М]", "[М]"), ("+ [Ж]", "[Ж]"),
                           ("[Рассказчик]", "[Рассказчик]"), ("[Фон]", "[Фон]")):
            tk.Button(r1, text=label, command=lambda t=tag: self.tag_selected(t),
                      bg=ACCENT, fg="#11111b", relief="flat",
                      font=("Segoe UI", 9, "bold"), padx=8, pady=4).pack(side="left", padx=(0, 5))

        r2 = tk.Frame(tag_card, bg=CARD)
        r2.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(r2, text="Имя/роль:", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        self.custom_tag_var = tk.StringVar(value="")
        self.tag_combo = ttk.Combobox(r2, textvariable=self.custom_tag_var, width=18,
                                      values=self.tag_history, state="normal")
        self.tag_combo.pack(side="left", ipady=4, padx=(0, 6))
        self.tag_combo.bind("<Return>", lambda e: self.assign_custom_selected())
        self.tag_combo.bind("<Button-3>", lambda e: self._show_entry_menu(e, self.tag_combo))
        self.tag_combo.bind("<Control-v>", lambda e: self._paste_into_tag() or "break")
        self.tag_combo.bind("<Control-V>", lambda e: self._paste_into_tag() or "break")
        self.tag_combo.bind("<Control-Shift-v>", lambda e: self._paste_into_tag(clean=True) or "break")
        self.tag_combo.bind("<Control-Shift-V>", lambda e: self._paste_into_tag(clean=True) or "break")

        tk.Button(r2, text="Назначить", command=self.assign_custom_selected,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8, pady=4).pack(side="left", padx=(0, 5))
        tk.Button(r2, text="На весь файл", command=self.assign_custom_all,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8, pady=4).pack(side="left")

        r3 = tk.Frame(tag_card, bg=CARD)
        r3.pack(fill="x", padx=10, pady=(0, 10))
        tk.Button(r3, text="Убрать метку (выбранные)", command=self.untag_selected,
                  bg=RED, fg="#11111b", relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8, pady=4).pack(side="left", padx=(0, 5))
        tk.Button(r3, text="Снять только [М]/[Ж]", command=self.untag_gender_selected,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8, pady=4).pack(side="left", padx=(0, 5))
        tk.Button(r3, text="Снять все метки", command=self.untag_all,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8, pady=4).pack(side="left")

        right = tk.Frame(main, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        list_card = self._card(right, fill="both", expand=True, pady=(0, 8))
        tk.Label(list_card, text="Субтитры (клик по строке — перемотка; клик по ✓ — отметить; при воспроизведении строка переключается сама)",
                 font=("Segoe UI", 10, "bold"), bg=CARD, fg=TEXT).pack(anchor="w", padx=10, pady=(8, 4))

        tf = tk.Frame(list_card, bg=CARD)
        tf.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        self.tree = ttk.Treeview(tf, columns=("chk", "num", "time", "text"),
                                 show="headings", height=12, selectmode="extended")
        self.tree.heading("chk", text="✓")
        self.tree.heading("num", text="#")
        self.tree.heading("time", text="Время")
        self.tree.heading("text", text="Текст")
        self.tree.column("chk", width=30, anchor="center")
        self.tree.column("num", width=40, anchor="center")
        self.tree.column("time", width=170, anchor="center")
        self.tree.column("text", width=340, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        sc = tk.Scrollbar(tf, command=self.tree.yview)
        sc.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=sc.set)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Button-1>", self._on_tree_click)

        chk_row = tk.Frame(list_card, bg=CARD)
        chk_row.pack(fill="x", padx=10, pady=(0, 8))
        tk.Button(chk_row, text="Отметить выделенные", command=self.check_selected,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 8, "bold"), padx=8, pady=4).pack(side="left", padx=(0, 5))
        tk.Button(chk_row, text="Снять с выделенных", command=self.uncheck_selected,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 8, "bold"), padx=8, pady=4).pack(side="left", padx=(0, 5))
        tk.Button(chk_row, text="Отметить все", command=self.check_all,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 8, "bold"), padx=8, pady=4).pack(side="left", padx=(0, 5))
        tk.Button(chk_row, text="Снять все отметки", command=self.uncheck_all,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 8, "bold"), padx=8, pady=4).pack(side="left")

        edit_card = self._card(right, fill="x")
        tk.Label(edit_card, text="Правка выбранной строки (Ctrl+V — вставить; правый клик — меню)",
                 font=("Segoe UI", 10, "bold"), bg=CARD, fg=TEXT).pack(anchor="w", padx=10, pady=(8, 4))
        ef = tk.Frame(edit_card, bg=CARD)
        ef.pack(fill="x", padx=10, pady=(0, 8))

        tk.Label(ef, text="Начало:", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9)).grid(row=0, column=0, sticky="w")
        self.ent_start = tk.Entry(ef, bg=CARD2, fg=TEXT, relief="flat",
                                  width=15, font=("Consolas", 9))
        self.ent_start.grid(row=0, column=1, padx=(4, 10))
        tk.Label(ef, text="Конец:", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9)).grid(row=0, column=2, sticky="w")
        self.ent_end = tk.Entry(ef, bg=CARD2, fg=TEXT, relief="flat",
                                width=15, font=("Consolas", 9))
        self.ent_end.grid(row=0, column=3, padx=(4, 10))

        tk.Button(ef, text="Применить", command=self.apply_edit,
                  bg=ACCENT, fg="#11111b", relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8).grid(row=0, column=4)
        tk.Button(ef, text="↶ Отменить (Ctrl+Z)", command=self.undo,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8).grid(row=0, column=5, padx=(8, 0))
        tk.Button(ef, text="Исправить имена", command=self.fix_names_now,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8).grid(row=0, column=6, padx=(8, 0))
        tk.Button(ef, text="Удалить мусор", command=self.cleanup_now,
                  bg=CARD2, fg=TEXT, relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8).grid(row=0, column=7, padx=(8, 0))
        tk.Button(ef, text="📋 Вставить в текст", command=self._paste_into_text,
                  bg=ACCENT, fg="#11111b", relief="flat",
                  font=("Segoe UI", 9, "bold"), padx=8).grid(row=0, column=8, padx=(8, 0))

        self.ent_text = tk.Text(ef, bg=CARD2, fg=TEXT, relief="flat",
                                height=3, font=("Segoe UI", 10), wrap="word")
        self.ent_text.grid(row=1, column=0, columnspan=9, sticky="ew", pady=(6, 0))
        ef.columnconfigure(4, weight=1)

        self.ent_text.bind("<Button-3>", lambda e: self._show_entry_menu(e, self.ent_text))
        self.ent_text.bind("<Control-v>", lambda e: self._paste_into_text() or "break")
        self.ent_text.bind("<Control-V>", lambda e: self._paste_into_text() or "break")
        self.ent_text.bind("<Control-Shift-v>", lambda e: self._paste_clean() or "break")
        self.ent_text.bind("<Control-Shift-V>", lambda e: self._paste_clean() or "break")

        bottom = self._card(self.root, fill="x", padx=14, pady=(0, 10))
        opts = tk.Frame(bottom, bg=CARD)
        opts.pack(fill="x", padx=10, pady=(8, 4))

        self.v_trans = tk.BooleanVar(value=True)
        self.v_pall = tk.BooleanVar(value=True)
        self.v_exist = tk.BooleanVar(value=True)

        for txt, var in (("Перевод", self.v_trans),
                         ("Палладий", self.v_pall),
                         ("Брать готовые субтитры рядом", self.v_exist)):
            tk.Checkbutton(opts, text=txt, variable=var, bg=CARD, fg=TEXT,
                           selectcolor=CARD2, activebackground=CARD,
                           activeforeground=CARD2, font=("Segoe UI", 9)).pack(
                side="left", padx=(0, 10))

        self.lang_var = tk.StringVar(value="Авто")
        ttk.Combobox(opts, textvariable=self.lang_var, state="readonly", width=12,
                     values=["Авто", "Китайский (zh)", "Английский (en)",
                             "Японский (ja)", "Русский (ru)"]).pack(side="left", padx=(0, 8))

        row2 = tk.Frame(bottom, bg=CARD)
        row2.pack(fill="x", padx=10, pady=(0, 8))
        self.btn_run = tk.Button(row2, text="Обработать субтитры",
                                 command=self.start_generate, bg=GREEN, fg="#11111b",
                                 relief="flat", font=("Segoe UI", 11, "bold"),
                                 padx=12, pady=6)
        self.btn_run.pack(side="left", padx=(0, 8))
        tk.Button(row2, text="Сохранить всё...", command=lambda: self.save_srt_dialog(False),
                  bg=ACCENT, fg="#11111b", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=10, pady=6).pack(side="left", padx=(0, 8))
        tk.Button(row2, text="Сохранить отмеченные...", command=lambda: self.save_srt_dialog(True),
                  bg=ACCENT, fg="#11111b", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=10, pady=6).pack(side="left", padx=(0, 8))
        self.progress = ttk.Progressbar(row2, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True)

        tk.Label(bottom, textvariable=self.status_var, bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", padx=10, pady=(0, 6))

    # ---------- ПАМЯТЬ МЕТОК ----------
    def _remember_tag(self, tag):
        tag = tag.strip()
        if not tag:
            return
        if tag in self.tag_history:
            self.tag_history.remove(tag)
        self.tag_history.insert(0, tag)
        self.tag_history = self.tag_history[:MAX_TAG_HISTORY]
        save_tag_history(self.tag_history)
        try:
            self.tag_combo.configure(values=self.tag_history)
        except Exception:
            pass

    # ---------- ВСТАВКА ИЗ БУФЕРА ----------
    def _show_entry_menu(self, event, widget):
        menu = tk.Menu(self.root, tearoff=0, bg=CARD, fg=TEXT,
                       activebackground=ACCENT, activeforeground="#11111b")
        if widget is self.ent_text:
            menu.add_command(label="Вставить (Ctrl+V)", command=self._paste_into_text)
            menu.add_command(label="Вставить как чистый текст (Ctrl+Shift+V)", command=self._paste_clean)
        else:
            menu.add_command(label="Вставить (Ctrl+V)", command=self._paste_into_tag)
            menu.add_command(label="Вставить как чистый текст", command=lambda: self._paste_into_tag(clean=True))
        menu.add_separator()
        menu.add_command(label="Копировать", command=lambda: widget.event_generate("<<Copy>>"))
        menu.add_command(label="Вырезать", command=lambda: widget.event_generate("<<Cut>>"))
        menu.add_separator()
        menu.add_command(label="Выделить всё", command=lambda: widget.event_generate("<<SelectAll>>"))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _paste_into_text(self):
        try:
            clip = self.root.clipboard_get()
        except Exception:
            self.log("Буфер обмена пуст или недоступен.")
            return "break"
        if not clip:
            return "break"
        try:
            self.ent_text.delete("sel.first", "sel.last")
        except Exception:
            pass
        self.ent_text.insert("insert", clip)
        self.log("Текст вставлен из буфера.")
        return "break"

    def _paste_clean(self):
        try:
            clip = self.root.clipboard_get()
        except Exception:
            self.log("Буфер обмена пуст.")
            return "break"
        if not clip:
            return "break"
        clip = re.sub(r"\s+", " ", clip.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")).strip()
        try:
            self.ent_text.delete("sel.first", "sel.last")
        except Exception:
            pass
        self.ent_text.insert("insert", clip)
        self.log("Вставлен чистый текст (пробелы нормализованы).")
        return "break"

    def _paste_into_tag(self, clean=False):
        try:
            clip = self.root.clipboard_get()
        except Exception:
            self.log("Буфер обмена пуст.")
            return "break"
        if not clip:
            return "break"
        if clean:
            clip = re.sub(r"\s+", " ", clip.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")).strip()
        try:
            self.tag_combo.delete("sel.first", "sel.last")
        except Exception:
            pass
        try:
            self.tag_combo.insert("insert", clip)
        except Exception:
            try:
                self.tag_combo.set(clip)
            except Exception:
                pass
        self.log("Текст вставлен в поле метки.")
        return "break"

    # ---------- UNDO ----------
    def _push_undo(self):
        try:
            snapshot = {
                "items": [list(it) for it in self.items],
                "checked": set(self.checked),
            }
            self.undo_stack.append(snapshot)
            if len(self.undo_stack) > self.undo_max:
                self.undo_stack.pop(0)
        except Exception:
            pass

    def undo(self):
        if self.busy:
            self.log("Отмена недоступна во время обработки.")
            return
        if not self.undo_stack:
            self.log("Нечего отменять.")
            return
        snap = self.undo_stack.pop()
        self.items = snap["items"]
        self.checked = snap["checked"]
        self.refresh_tree()
        if self.selected_index is not None and self.selected_index < len(self.items):
            self.tree.selection_set(str(self.selected_index))
        self.log("↶ Отменено (последнее действие).")

    # ---------- ОСЦИЛЛОГРАФ ----------
    def _on_oscope_click(self, event):
        if self.duration <= 0:
            return
        w = self.oscope_size[0]
        frac = max(0.0, min(1.0, event.x / max(1, w)))
        half = self.oscope_window / 2.0
        t = self.current_time - half + frac * self.oscope_window
        t = max(0.0, min(self.duration, t))
        self.seek(t)

    def _on_oscope_wheel(self, event):
        if self.duration <= 0:
            return
        delta = getattr(event, "delta", 0)
        if delta > 0:
            self.oscope_window = max(0.1, self.oscope_window / 1.25)
        elif delta < 0:
            self.oscope_window = min(4.0, self.oscope_window * 1.25)
        self.osc_title_var.set(
            f"Осциллограф (окно {self.oscope_window:.2f} с) — клик/перетаскивание для перемотки, колесо — масштаб"
        )
        self._draw_oscilloscope(self.current_time)

    def _draw_oscilloscope(self, t_sec):
        w, h = self.oscope_size
        canvas = Image.new("RGB", (w, h), (12, 12, 20))
        draw = ImageDraw.Draw(canvas)

        for i in range(1, 8):
            x = int(w * i / 8)
            draw.line([(x, 0), (x, h)], fill=(28, 30, 44), width=1)
        mid = h // 2
        half_h = h // 2 - 8
        for frac, col in ((1.0, (40, 42, 60)), (0.5, (32, 34, 50)), (0.0, (70, 75, 100))):
            off = int(frac * half_h)
            draw.line([(0, mid - off), (w, mid - off)], fill=col, width=1)
            if off > 0:
                draw.line([(0, mid + off), (w, mid + off)], fill=col, width=1)

        if self.audio_data is not None and len(self.audio_data) > 0:
            sr = self.sr
            audio = self.audio_data
            half = self.oscope_window / 2.0
            t0 = t_sec - half
            t1 = t_sec + half
            total_dur = max(1e-6, t1 - t0)
            n_samples = len(audio)

            for x in range(w):
                tx0 = t0 + (x / w) * total_dur
                tx1 = t0 + ((x + 1) / w) * total_dur
                s0 = int(tx0 * sr)
                s1 = int(tx1 * sr)
                if s1 <= 0 or s0 >= n_samples:
                    continue
                s0 = max(0, s0)
                s1 = min(n_samples, max(s0 + 1, s1))
                chunk = audio[s0:s1]
                if chunk.size == 0:
                    continue
                mn = float(np.min(chunk))
                mx = float(np.max(chunk))
                mn = max(-1.0, min(1.0, mn))
                mx = max(-1.0, min(1.0, mx))
                y1 = mid - int(mx * half_h)
                y2 = mid - int(mn * half_h)
                if y1 == y2:
                    draw.point((x, y1), fill=(137, 220, 235))
                else:
                    draw.line([(x, y1), (x, y2)], fill=(137, 220, 235), width=1)

        cx = w // 2
        draw.line([(cx, 0), (cx, h)], fill=(243, 139, 168), width=2)
        draw.text((6, 4), f"t = {format_time(t_sec)}  окно {self.oscope_window:.2f}s",
                  fill=(166, 173, 200))

        self.oscope_photo = ImageTk.PhotoImage(canvas)
        self.oscope_label.configure(image=self.oscope_photo)

    # ---------- ГАЛОЧКИ ----------
    def _on_tree_click(self, event):
        region = self.tree.identify("region", event.x, event.y)
        if region != "cell":
            return
        col = self.tree.identify_column(event.x)
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            return
        if col == "#1":
            idx = int(row_id)
            if idx in self.checked:
                self.checked.discard(idx)
            else:
                self.checked.add(idx)
            self.tree.set(row_id, "chk", "☑" if idx in self.checked else "☐")
            return "break"

    def _selected_indices(self):
        return [int(x) for x in self.tree.selection() if int(x) < len(self.items)]

    def check_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            messagebox.showinfo("Отметки", "Выдели строки (Ctrl/Shift).")
            return
        self._push_undo()
        for i in idxs:
            self.checked.add(i)
            self.tree.set(str(i), "chk", "☑")
        self.log(f"Отмечено {len(idxs)} строк(и).")

    def uncheck_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            messagebox.showinfo("Отметки", "Выдели строки (Ctrl/Shift).")
            return
        self._push_undo()
        for i in idxs:
            self.checked.discard(i)
            self.tree.set(str(i), "chk", "☐")
        self.log(f"Сняты отметки с {len(idxs)} строк(и).")

    def check_all(self):
        if not self.items:
            return
        self._push_undo()
        for i in range(len(self.items)):
            self.checked.add(i)
            self.tree.set(str(i), "chk", "☑")
        self.log("Отмечены все строки.")

    def uncheck_all(self):
        self._push_undo()
        self.checked.clear()
        for i in range(len(self.items)):
            self.tree.set(str(i), "chk", "☐")
        self.log("Все отметки сняты.")

    # ---------- МЕТКИ ----------
    def tag_selected(self, tag):
        idxs = self._selected_indices()
        if not idxs:
            messagebox.showinfo("Метки", "Выдели строки в списке (Ctrl/Shift).")
            return
        btag = make_bracket_tag(tag)
        if not btag:
            self.untag_selected()
            return
        self._push_undo()
        all_same = all(split_tag(self.items[i][2])[0].strip() == btag for i in idxs)
        for i in idxs:
            if all_same:
                self.items[i][2] = strip_any_tag(self.items[i][2])
            else:
                self.items[i][2] = set_tag(self.items[i][2], btag)
        self.refresh_tree()
        self.tree.selection_set([str(i) for i in idxs])
        self.log(f"Метка {btag if not all_same else 'снята'} для {len(idxs)} строк.")

    def assign_custom_selected(self):
        tag = self.custom_tag_var.get().strip()
        if not tag:
            messagebox.showinfo("Имя/роль", "Впиши имя или роль в строку ввода.")
            return
        self._remember_tag(tag)
        self.tag_selected(tag)

    def assign_custom_all(self):
        tag = self.custom_tag_var.get().strip()
        if not tag:
            messagebox.showinfo("Имя/роль", "Впиши имя или роль в строку ввода.")
            return
        if not self.items:
            return
        self._remember_tag(tag)
        self._push_undo()
        btag = make_bracket_tag(tag)
        for i in range(len(self.items)):
            self.items[i][2] = set_tag(self.items[i][2], btag)
        self.refresh_tree()
        self.log(f"Метка {btag} назначена на весь файл.")

    def untag_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            messagebox.showinfo("Метки", "Выдели строки, у которых нужно убрать метку.")
            return
        self._push_undo()
        for i in idxs:
            self.items[i][2] = strip_any_tag(self.items[i][2])
        self.refresh_tree()
        self.tree.selection_set([str(i) for i in idxs])
        self.log(f"Убрана метка (любая) с {len(idxs)} строк.")

    def untag_gender_selected(self):
        idxs = self._selected_indices()
        if not idxs:
            return
        self._push_undo()
        for i in idxs:
            self.items[i][2] = strip_gender_tag(self.items[i][2])
        self.refresh_tree()
        self.tree.selection_set([str(i) for i in idxs])
        self.log(f"Сняты [М]/[Ж] с {len(idxs)} строк.")

    def untag_all(self):
        if not self.items:
            return
        self._push_undo()
        for i in range(len(self.items)):
            self.items[i][2] = strip_any_tag(self.items[i][2])
        self.refresh_tree()
        self.log("Все метки сняты у всего файла.")

    # ---------- ФАЙЛЫ ----------
    def choose_media(self):
        p = filedialog.askopenfilename(
            title="Видео или аудио",
            filetypes=[("Медиа", "*.mp4 *.mov *.mkv *.avi *.webm *.mp3 *.wav *.m4a *.aac *.ogg *.flac"),
                       ("Все", "*.*")]
        )
        if not p:
            return
        self.stop_playback()
        self.media_path.set(p)
        self.load_media(p)
        if not self.srt_path_var.get():
            cand = find_subtitle(p)
            if cand:
                self._load_srt(cand)

    def choose_srt(self):
        p = filedialog.askopenfilename(
            title="Файл субтитров",
            filetypes=[
                ("Субтитры", "*.srt *.ass *.ssa *.vtt *.sub *.smi"),
                ("Все", "*.*")
            ]
        )
        if not p:
            return
        self._load_srt(p)
        if not self.media_path.get():
            cand = find_audio(p)
            if cand:
                self.media_path.set(cand)
                self.load_media(cand)

    def _load_srt(self, path):
        self.srt_path_var.set(path)
        try:
            self._push_undo()
            self.items = cleanup_items(read_subtitles(path), self.log)
            self.checked.clear()
            self.selected_index = None
            self.refresh_tree()
            self.log(f"Загружено строк: {len(self.items)} ({os.path.basename(path)})")
        except Exception as ex:
            self.log(f"Ошибка чтения субтитров: {ex}")

    # ---------- МЕДИА / ПЛЕЕР ----------
    def load_media(self, path):
        self.preview_label.configure(image="")
        self.current_photo = None
        if self.video_cap:
            self.video_cap.release()
        self.video_cap = None
        self.is_video = False
        self.audio_data = None
        self.duration = 0.0
        self.current_time = 0.0

        try:
            self.audio_data = decode_audio(path, sampling_rate=16000)
            self.sr = 16000
            self.duration = len(self.audio_data) / self.sr
        except Exception as ex:
            self.log(f"Звук не декодирован: {ex}")

        try:
            cap = cv2.VideoCapture(path)
            if cap.isOpened():
                fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
                frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
                vd = frames / fps if fps else 0
                if vd > 0.1:
                    self.video_cap = cap
                    self.is_video = True
                    if self.duration <= 0:
                        self.duration = vd
                else:
                    cap.release()
            else:
                cap.release()
        except Exception as ex:
            self.log(f"Видео не открыто: {ex}")

        if self.duration > 0:
            self.scale.configure(to=self.duration)
            self.seek(0.0)
            self.update_time(0.0)

    def render_at(self, t):
        t = max(0.0, min(t, self.duration)) if self.duration > 0 else 0.0
        self.current_time = t
        w, h = self.preview_size
        if self.is_video and self.video_cap:
            self.video_cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, fr = self.video_cap.read()
            if ok and fr is not None:
                img = Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB))
                img.thumbnail((w, h), Image.Resampling.LANCZOS)
                cv = Image.new("RGB", (w, h), (17, 17, 27))
                cv.paste(img, ((w - img.width) // 2, (h - img.height) // 2))
                self.current_photo = ImageTk.PhotoImage(cv)
                self.preview_label.configure(image=self.current_photo)
                self._draw_oscilloscope(t)
                return

        cv = Image.new("RGB", (w, h), (17, 17, 27))
        if self.audio_data is not None and len(self.audio_data):
            step = max(1, len(self.audio_data) // w)
            peaks = []
            for i in range(0, len(self.audio_data) - step, step):
                c = self.audio_data[i:i + step]
                peaks.append(float(np.max(np.abs(c))) if c.size else 0.0)
            mp = max(peaks) if peaks else 1.0
            dr = ImageDraw.Draw(cv)
            mid = h // 2
            for x, p in enumerate(peaks[:w]):
                amp = int((p / (mp or 1.0)) * (h * 0.42))
                dr.line([(x, mid - amp), (x, mid + amp)], fill=(137, 180, 250))
            if self.duration > 0:
                cx = int((t / self.duration) * w)
                dr.line([(cx, 0), (cx, h)], fill=(166, 227, 161), width=2)
        self.current_photo = ImageTk.PhotoImage(cv)
        self.preview_label.configure(image=self.current_photo)
        self._draw_oscilloscope(t)

    def toggle_play(self):
        if self.is_playing:
            self.pause_playback()
        else:
            self.start_playback()

    def start_playback(self):
        if self.duration <= 0:
            return
        self.is_playing = True
        self.btn_play.config(text="⏸ Пауза")
        pos = float(self.scale.get())
        self.play_start_wall = time.time()
        self.play_start_pos = pos
        self._auto_row = None
        if self.audio_data is not None:
            try:
                idx = int(pos * self.sr)
                if idx < len(self.audio_data):
                    sd.stop()
                    sd.play(self.audio_data[idx:], self.sr, blocking=False)
            except Exception as ex:
                self.log(f"Звук: {ex}")
        self._tick_play()

    def _tick_play(self):
        if not self.is_playing:
            return
        pos = self.play_start_pos + (time.time() - self.play_start_wall)
        if pos >= self.duration:
            self.stop_playback()
            return
        self.scale.set(pos)
        self.update_time(pos)
        self.render_at(pos)
        self._check_auto_advance(pos)
        self.play_job = self.root.after(40, self._tick_play)

    def _check_auto_advance(self, pos):
        if not self.items:
            return
        cur = None
        for i, (s, e, _) in enumerate(self.items):
            if s <= pos <= e:
                cur = i
                break
        if cur is None:
            return
        if cur != self._auto_row:
            self._auto_row = cur
            if cur != self.selected_index:
                self._select_row_no_seek(cur)

    def _select_row_no_seek(self, idx):
        if idx < 0 or idx >= len(self.items):
            return
        self._no_seek_idx = idx
        try:
            self.tree.selection_set(str(idx))
            self.tree.see(str(idx))
        except Exception:
            pass

    def pause_playback(self):
        if not self.is_playing:
            return
        self.is_playing = False
        if self.play_job:
            self.root.after_cancel(self.play_job)
            self.play_job = None
        try:
            sd.stop()
        except Exception:
            pass
        self.btn_play.config(text="▶ Играть")

    def stop_playback(self):
        self.is_playing = False
        self._auto_row = None
        if self.play_job:
            self.root.after_cancel(self.play_job)
            self.play_job = None
        try:
            sd.stop()
        except Exception:
            pass
        self.btn_play.config(text="▶ Играть")

    def _on_scale(self, v):
        if not self.is_playing:
            try:
                t = float(v)
                self.update_time(t)
                self.render_at(t)
            except Exception:
                pass

    def seek(self, t, reset_selection=False):
        if self.duration <= 0:
            return
        t = max(0.0, min(t, self.duration))
        was = self.is_playing
        self.pause_playback()
        self.scale.set(t)
        self.update_time(t)
        self.render_at(t)
        if reset_selection:
            self.selected_index = None
            self._auto_row = None
            try:
                self.tree.selection_remove(self.tree.selection())
            except Exception:
                pass
        if was:
            self.start_playback()

    def update_time(self, t):
        self.current_time = t
        self.time_var.set(f"{format_time(t)} / {format_time(self.duration)}")

    # ---------- СПИСОК / ПРАВКА ----------
    def refresh_tree(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        self.checked = {i for i in self.checked if 0 <= i < len(self.items)}
        for idx, (s, e, t) in enumerate(self.items):
            mark = "☑" if idx in self.checked else "☐"
            self.tree.insert("", "end", iid=str(idx),
                             values=(mark, idx + 1, f"{format_time(s)} --> {format_time(e)}",
                                     t.replace("\n", " ")))

    def _on_select(self, evt):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if idx >= len(self.items):
            return
        self.selected_index = idx
        s, e, t = self.items[idx]
        self.ent_start.delete(0, "end")
        self.ent_start.insert(0, format_time(s))
        self.ent_end.delete(0, "end")
        self.ent_end.insert(0, format_time(e))
        self.ent_text.delete("1.0", "end")
        self.ent_text.insert("1.0", t)
        if self._no_seek_idx == idx:
            self._no_seek_idx = None
            return
        self.seek(s)

    def apply_edit(self):
        if self.selected_index is None:
            messagebox.showinfo("Правка", "Сначала выбери строку в списке.")
            return
        idx = self.selected_index
        s_txt = self.ent_start.get().strip()
        e_txt = self.ent_end.get().strip()
        s = parse_time_str(s_txt)
        e = parse_time_str(e_txt)
        if s is None:
            messagebox.showerror("Ошибка", f"Неверный формат начала: «{s_txt}»\nПример: 00:00:05,500")
            return
        if e is None:
            messagebox.showerror("Ошибка", f"Неверный формат конца: «{e_txt}»\nПример: 00:00:10,000")
            return
        if e < s:
            messagebox.showwarning("Правка", "Конец не может быть раньше начала.")
            return
        t = self.ent_text.get("1.0", "end").strip()
        self._push_undo()
        self.items[idx] = [s, e, t]
        self.refresh_tree()
        self.tree.selection_set(str(idx))
        self.log(f"Строка {idx + 1} обновлена (таймкоды сохранены).")

    def fix_names_now(self):
        if not self.items:
            return
        self._push_undo()
        for i in range(len(self.items)):
            self.items[i][2] = apply_palladius(self.items[i][2])
        self.refresh_tree()
        self.log("Имена обработаны.")

    def cleanup_now(self):
        if not self.items:
            return
        self._push_undo()
        self.items = cleanup_items(self.items, self.log)
        self.checked.clear()
        self.refresh_tree()

    # ---------- СОХРАНЕНИЕ ----------
    def save_srt_dialog(self, only_checked=False):
        if not self.items:
            messagebox.showwarning("Сохранение", "Субтитров нет.")
            return
        if only_checked:
            idxs = sorted(i for i in self.checked if 0 <= i < len(self.items))
            if not idxs:
                messagebox.showwarning("Сохранение", "Отметь галочками строки (✓) для сохранения.")
                return
            to_save = [self.items[i] for i in idxs]
        else:
            to_save = self.items

        if self.out_path:
            init_dir = os.path.dirname(self.out_path) or "."
            base_name = os.path.splitext(os.path.basename(self.out_path))[0]
            init_name = (base_name + "_checked.srt") if only_checked else os.path.basename(self.out_path)
        else:
            base_src = self.srt_path_var.get() or self.media_path.get() or "subtitles.srt"
            init_dir = os.path.dirname(base_src) or "."
            base_name = os.path.splitext(os.path.basename(base_src))[0]
            init_name = base_name + ("_checked.srt" if only_checked else "_final.srt")

        p = filedialog.asksaveasfilename(
            title="Сохранить субтитры (можно изменить имя и формат)",
            defaultextension=".srt",
            initialdir=init_dir,
            initialfile=init_name,
            filetypes=[
                ("SRT субтитры", "*.srt"),
                ("WebVTT", "*.vtt"),
                ("ASS/SSA", "*.ass *.ssa"),
                ("Все файлы", "*.*")
            ]
        )
        if p:
            write_subtitles(p, to_save)
            self.out_path = p
            self.log(f"Сохранено {len(to_save)} строк: {p}")
            messagebox.showinfo("Сохранение", f"Сохранено:\n{p}")

    # ---------- ОБРАБОТКА ----------
    def _apply_generated(self, suggested_out, items):
        self.out_path = suggested_out
        self.items = items
        self.checked.clear()
        self.selected_index = None
        self.refresh_tree()
        self.status_var.set("Готово (в памяти). Проверь и сохрани кнопкой «Сохранить...».")

    def start_generate(self):
        if self.busy:
            return
        media = self.media_path.get().strip()
        srt = self.srt_path_var.get().strip()
        if not srt:
            messagebox.showwarning("Внимание", "Выбери файл субтитров (.srt/.ass/.vtt/.sub/.smi).")
            return

        langs = {"Авто": "auto", "Китайский (zh)": "zh", "Английский (en)": "en",
                 "Японский (ja)": "ja", "Русский (ru)": "ru"}
        options = {
            "language": langs.get(self.lang_var.get(), "auto"),
            "translate": bool(self.v_trans.get()),
            "palladius": bool(self.v_pall.get()),
            "use_existing_srt": bool(self.v_exist.get()),
            "explicit_srt_path": srt,
            "explicit_media_path": media or None,
        }

        self._push_undo()
        self.busy = True
        self.btn_run.config(state="disabled", text="Обрабатываю...")
        self.progress["value"] = 0
        self.status_var.set("Идёт обработка...")
        self.stop_playback()

        def worker():
            try:
                suggested, items = process_task(
                    srt, options,
                    log_cb=lambda m: self.root.after(0, lambda m=m: self.log(m)),
                    prog_cb=lambda v: self.root.after(0, lambda v=v: self.progress.configure(value=v))
                )
                self.root.after(0, lambda s=suggested, it=items: self._apply_generated(s, it))
            except Exception as ex:
                err = traceback.format_exc()
                msg = str(ex)
                self.root.after(0, lambda m=msg: self.log("ОШИБКА: " + m))
                try:
                    with open("srtmaker_error.log", "a", encoding="utf-8") as f:
                        f.write(err + "\n")
                except Exception:
                    pass
                self.root.after(0, lambda m=msg: messagebox.showerror("Ошибка", m))
            finally:
                self.root.after(0, self._finish)

        threading.Thread(target=worker, daemon=True).start()

    def _finish(self):
        self.busy = False
        self.btn_run.config(state="normal", text="Обработать субтитры")

    def log(self, m):
        self.log_q.put(m)

    def _poll_log(self):
        try:
            while True:
                m = self.log_q.get_nowait()
                print("[LOG]", m)
        except queue.Empty:
            pass
        self.root.after(150, self._poll_log)

if __name__ == "__main__":
    try:
        root = tk.Tk()
        app = SrtApp(root)
        root.mainloop()
    except Exception:
        log_fatal("Падение GUI:\n" + traceback.format_exc())
