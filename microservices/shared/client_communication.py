"""Ground client-facing tone in the latest message, independently of workflow decisions."""

import html
import re


ACKNOWLEDGMENTS = {
    "time_sensitive": "I understand this is time-sensitive.",
    "waiting": "I understand you're waiting for an update.",
    "concern": "Thank you for raising your concern.",
    "personal_emergency": "I'm sorry you're dealing with this.",
    "loss": "I'm sorry for your loss.",
}

_QUOTED_HISTORY = re.compile(
    r"^\s*(?:>|On .{1,200} wrote:\s*$|(?:From|Sent|To|Subject):\s|"
    r"-{2,}\s*(?:Original Message|Forwarded message)\s*-{2,}|_{5,}|--\s*$)",
    re.I | re.M,
)

_FAMILY = r"(?:mother|father|parent|grandmother|grandfather|partner|spouse|sister|brother|child)"
_LOSS = (
    rf"\b(?:i|we) (?:just |recently )?lost (?:my|our) {_FAMILY}"
    r"(?=\s*(?:[.!?,;]|$)|\s+(?:yesterday|last (?:night|week|month))\b)|"
    rf"\b(?:my|our) {_FAMILY} "
    r"(?:has |just |recently )*(?:died|passed away)\b|\b(?:a bereavement|a death) in (?:my|our) family\b"
)
_EMERGENCY = (
    r"\b(?:due to|because of|dealing with|i have|we have|i had|we had) "
    r"(?:an? |my |our )?(?:family|medical) emergency\b"
)
_WAITING = (
    r"\b(?:i(?:'m| am)|we(?:'re| are)) still waiting\b|"
    r"\b(?:i|we) (?:still )?(?:have not|haven't|never) (?:yet )?"
    r"(?:heard back|heard from you|received (?:the|your|a|an|it)\b)"
)
_CONCERN = (
    r"\b(?:i(?:'m| am)|we(?:'re| are)) (?:very )?(?:concerned|worried|frustrated) (?:about|that|with|by)\b"
    r"|\b(?:my|our) concern is\b"
)
_NO_URGENCY = (
    r"\b(?:not|isn't|no longer|never) (?:an? |very |that )?(?:urgent|urgency|rush|time[- ]sensitive)\b"
    r"|\b(?:no (?:urgency|rush)|urgent care)\b"
)
_TIMING = (
    r"\b(?:urgent(?:ly)?|asap|time[- ]sensitive)\b|"
    r"\b(?:i|we) need (?:it|this|the (?:toc|outline|proposal|estimate|profile|agenda)) by\b|"
    r"\b(?:our|my|the) deadline is\b"
)


def latest_client_text(message: str) -> str:
    """Keep the sender's words before quoted or forwarded email history."""
    text = re.split(r"<blockquote\b|<div\b[^>]*class=[\"'][^\"']*gmail_quote", message or "", maxsplit=1, flags=re.I)[0]
    text = re.sub(r"(?i)<br\s*/?>|</(?:p|div|li)>", "\n", text)
    text = html.unescape(re.sub(r"<[^>\n]+>", "", text))
    return _QUOTED_HISTORY.split(text, maxsplit=1)[0].strip()


def client_communication_signal(message: str) -> str:
    """Return a wording cue based only on an explicit statement by the sender."""
    text = latest_client_text(message).lower().replace("’", "'")
    for signal, pattern in (("loss", _LOSS), ("personal_emergency", _EMERGENCY),
                            ("waiting", _WAITING), ("concern", _CONCERN)):
        if re.search(pattern, text):
            return signal
    if re.search(_TIMING, re.sub(_NO_URGENCY, "", text)):
        return "time_sensitive"
    return "routine"


def acknowledge_client_signal(body: str, signal: str) -> str:
    opening = ACKNOWLEDGMENTS.get(signal)
    if not opening or not body:
        return body
    wording = body.casefold().replace("’", "'")
    equivalents = {
        "loss": r"\b(?:condolences|sorry (?:to hear (?:about|of) |for )your loss)\b",
        "personal_emergency": r"\bsorry (?:to hear|you(?:'re| are) (?:dealing|going through))\b",
        "waiting": r"\b(?:sorry (?:for|about) the (?:wait|delay)|thank you for your patience)\b",
        "concern": r"\b(?:understand|hear|appreciate|share) your concern\b",
        "time_sensitive": r"\b(?:understand|recognize) (?:the urgency|your deadline|the time constraint)\b",
    }
    if opening.casefold() in wording or re.search(equivalents[signal], wording):
        return body
    lines = body.splitlines(keepends=True)
    if re.match(r"^\s*(?:hi|hello|dear)\b", lines[0], re.I) and len(lines) > 1:
        return lines[0].rstrip() + "\n\n" + opening + "\n\n" + "".join(lines[1:]).lstrip()
    return opening + "\n\n" + body
