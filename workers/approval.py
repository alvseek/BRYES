"""Which steps look irreversible, and whether the user approved them.

The worker is told to compare each step with the user's approvals. This is the second net behind
that: it knows a step only by the words on a button. It cannot see what a button without a clear
name does, what a shortcut does, or another language than the few words below. So a step it lets
through is not thereby harmless.
"""
import json
import os
import re

VARIABLE = "BRYES_APPROVED"          # a JSON list, set by whoever starts the worker

# kind: (words on a button, words in a request or approval)
_KINDS = {
    "hand over": (r"submit|send|post|publish|book now|kirim",
                  r"submit\w*|send\w*|post|publish\w*|book|hand\w* in|kirim\w*"),
    "destroy": (r"delete|remove|erase|discard|empty|uninstall|reset|overwrite|hapus",
                r"delet\w*|remov\w*|eras\w*|discard\w*|empty|uninstall\w*|reset\w*|overwrit\w*|hapus\w*"),
}
_PAY = r"pay|pay now|buy now|place (?:your )?order|bayar|(?:complete|confirm) (?:order|purchase|payment)"
_BUTTONS = {"Button", "SplitButton", "MenuItem", "Hyperlink"}
_LONGEST_NAME = 6                    # words; a longer one is a sentence, such as a mail's subject


def _has(words, text):
    return re.search(rf"\b(?:{words})\b", text, re.IGNORECASE) is not None


def approved():
    """The user's approvals, as the starter of this worker passed them. None passed: none given."""
    try:
        given = json.loads(os.environ.get(VARIABLE) or "[]")
    except ValueError:
        return []
    return [str(item) for item in given] if isinstance(given, list) else []


def refusal(control, given):
    """Why this control must not be pressed, or None."""
    name = control.get("name", "")
    if control.get("role") not in _BUTTONS or len(name.split()) > _LONGEST_NAME:
        return None
    if _has(_PAY, name):
        return f'"{name}" pays, and a worker never pays'
    for button, words in _KINDS.values():
        if _has(button, name) and not any(_has(words, item) for item in given):
            return f'"{name}" looks irreversible, and approved_irreversible does not name it'
    return None


def unapproved_words(task, given):
    """Words in a task that ask for an irreversible step which no approval names."""
    found = []
    for _, words in _KINDS.values():
        asked = re.search(rf"\b(?:{words})\b", task, re.IGNORECASE)
        if asked and not any(_has(words, item) for item in given):
            found.append(asked[0].lower())
    return found
