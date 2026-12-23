"""Reduces a spoken or written request to the few words worth searching for, without an LLM."""

from __future__ import annotations

import re
from typing import List

_MAX_KEYWORDS = 8

# Loanwords people say in Bangla for things that are named in English on disk.
_BANGLA_TO_ENGLISH = {
    "সিভি": "cv", "রিজিউমে": "resume", "রেজুমে": "resume", "রিজিউম": "resume", "গিটহাব": "github",
    "লিংকডইন": "linkedin", "পিডিএফ": "pdf", "ডকুমেন্ট": "document", "প্রজেক্ট": "project", "রিপোর্ট": "report",
    "ইনভয়েস": "invoice", "সার্টিফিকেট": "certificate", "বাজেট": "budget", "ছবি": "photo", "ভিডিও": "video", "লিংক": "link",
}
# Bangla case endings, longest first.
_BANGLA_SUFFIXES = ("গুলোতে", "গুলোর", "গুলো", "গুলা", "টাতে", "টার", "ের", "তে", "টা", "টি", "র", "ে")

_FILLER = {
    # English
    "a", "about", "all", "an", "and", "any", "are", "at", "can", "check", "could", "do", "document", "documents", "does",
    "drive", "drives", "file", "files", "find", "folder", "for", "from", "get", "give", "have", "i", "in", "indexed", "inside",
    "is", "it", "list", "locate", "look", "looking", "me", "my", "named", "of", "on", "one", "open", "or", "pc", "please",
    "related", "search", "see", "show", "some", "that", "the", "their", "there", "these", "this", "to", "user", "users",
    "using", "want", "what", "where", "which", "with", "you", "your",
    # Bangla
    "আছে", "আচ্ছা", "আমাকে", "আমার", "আমি", "এই", "একটা", "একটু", "এটা", "ওই", "ওকে", "কর", "করে", "করো", "কি", "কিনা", "কী", "কোথায়",
    "কোন", "কোনো", "খুঁজে", "খোঁজ", "চেক", "জন্য", "তাড়াতাড়ি", "তাহলে", "তুমি", "তোমার", "থেকে", "দাও", "দেখাও", "দেখো", "নাকি",
    "পারছ", "পারছো", "পারছি", "পারো", "ফাইল", "ফোল্ডার", "বলো", "বলতে", "বের", "বুঝতে", "মধ্যে", "যে", "সব", "সার্চ", "হবে",
    "জানি", "না", "হ্যাঁ",
}


def _normalize(word: str) -> str:
    if not re.search(r"[\u0980-\u09FF]", word):
        return word
    for suffix in ("", *_BANGLA_SUFFIXES):
        stem = word[: len(word) - len(suffix)] if suffix and word.endswith(suffix) else (word if not suffix else "")
        if stem in _BANGLA_TO_ENGLISH:
            return _BANGLA_TO_ENGLISH[stem]
        if stem in _FILLER:
            return stem
    return word


def extract_search_keywords(request: str) -> List[str]:
    """Returns the words that identify what to look for, or an empty list when the request names nothing."""
    quoted = re.findall(r"[\"'“‘`]([^\"'”’`]{2,80})[\"'”’`]", request or "")
    text = " ".join(quoted) if quoted else (request or "")
    # Bangla vowel signs are combining marks, which \w does not match.
    words = re.findall(r"(?:[\w\u0980-\u09FF]|(?<=\w)[.-](?=\w))+", text.lower())
    kept = [w for w in map(_normalize, words) if w not in _FILLER and len(w) > 1]
    return list(dict.fromkeys(kept))[:_MAX_KEYWORDS]
