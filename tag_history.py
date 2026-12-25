# -*- coding: utf-8 -*-
import os, json

TAG_HISTORY_FILE = "srtmaker_tags.json"
MAX_TAG_HISTORY = 50

def load_tag_history():
    try:
        if os.path.exists(TAG_HISTORY_FILE):
            with open(TAG_HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return [str(x).strip() for x in data if str(x).strip()][:MAX_TAG_HISTORY]
    except Exception:
        pass
    return []

def save_tag_history(history):
    try:
        with open(TAG_HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history[:MAX_TAG_HISTORY], f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def remember_tag(history, tag):
    tag = tag.strip()
    if not tag:
        return history
    if tag in history:
        history.remove(tag)
    history.insert(0, tag)
    history = history[:MAX_TAG_HISTORY]
    save_tag_history(history)
    return history