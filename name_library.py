# -*- coding: utf-8 -*-
import os, json, re

NAMES_DIR = "names"

def list_libraries():
    if not os.path.isdir(NAMES_DIR):
        return []
    return sorted(
        os.path.splitext(f)[0]
        for f in os.listdir(NAMES_DIR)
        if f.lower().endswith(".json")
    )

def load_library(name):
    path = os.path.join(NAMES_DIR, name + ".json")
    if not os.path.exists(path):
        raise RuntimeError(f"Библиотека имён не найдена: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def apply_library(items, library):
    if not library:
        return 0

    ignore = set()
    for x in library.get("ignore", []):
        s = str(x).strip()
        if s:
            ignore.add(s)

    replace_map = {}
    for ch in library.get("characters", []):
        name = str(ch.get("name", "")).strip()
        if not name:
            continue
        for a in ch.get("aliases", []):
            a = str(a).strip()
            if a:
                replace_map[a.lower()] = name

    count = 0
    for it in items:
        text = it[2]
        skip = False
        for ig in ignore:
            if ig and ig in text:
                skip = True
                break
        if skip:
            continue

        new_text = text
        for alias_low, name in replace_map.items():
            if alias_low in new_text.lower():
                new_text = re.sub(re.escape(alias_low), name, new_text, flags=re.IGNORECASE)

        if new_text != text:
            it[2] = new_text
            count += 1
    return count