"""Works out from the words alone what kind of memory something is, so that nobody has to choose it."""

import re
from typing import Tuple

from contracts.memory.models import MemoryCategory, MemoryTier

_DATED = re.compile(
    r"\b(?:today|tonight|tomorrow|day after tomorrow|this (?:week|weekend|month|evening)|next (?:week|month|sunday|monday|tuesday|wednesday"
    r"|thursday|friday|saturday)|ajke|agamikal|kalke|porshu)\b|আজ(?:কে|\s)|আগামীকাল|কালকে|পরশু|আগামী সপ্তাহ|এই সপ্তাহ",
    re.IGNORECASE,
)
_RULE = re.compile(
    r"\b(?:always|never|every (?:time|day|morning|night|week)|from now on|whenever|make sure|do not|don't|call me|remind me before"
    r"|sobsomoy|sob somoy|kokhono|prottek|protidin|ekhon theke)\b|সবসময়|সবসময়|কখনো|প্রতিদিন|প্রতিবার|এখন থেকে|যখনই",
    re.IGNORECASE,
)
_TASTE = re.compile(
    r"\b(?:prefers?|likes?|loves?|enjoys?|hates?|dislikes?|favou?rites?|rather have|pochondo|priyo|prio|bhalo lage|valo lage|bhalobash\w*)\b"
    r"|পছন্দ|ভালো লাগে|ভালোবাস|প্রিয়|প্রিয়",
    re.IGNORECASE,
)


def sort_memory(content: str) -> Tuple[MemoryCategory, MemoryTier]:
    """Standing rules and tastes come first in the profile; something tied to a day is only kept for some days."""
    if _RULE.search(content):
        return MemoryCategory.PROCEDURAL, MemoryTier.LONG_TERM
    if _TASTE.search(content):
        return MemoryCategory.PREFERENCE, MemoryTier.LONG_TERM
    if _DATED.search(content):
        return MemoryCategory.EPISODIC, MemoryTier.SHORT_TERM
    return MemoryCategory.FACT, MemoryTier.LONG_TERM
