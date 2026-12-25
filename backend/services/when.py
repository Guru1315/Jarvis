"""Finds the date, the time and the length in "next Tuesday at 3 pm for half an hour".

Small models are bad at this: qwen3:4b made "next Tuesday" a Monday, and "14 February" a day in
the past. These fixed rules are either right or find nothing. Then the field stays empty, and
you fill it in yourself.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = (
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december",
)  # fmt: skip

# Spoken numbers arrive as words. The longer ones come first, so "forty five" is not "forty".
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
_ONES = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
_NUMBERS = {f"{tens}[- ]{one}": value + digit for tens, value in _TENS.items()
            for digit, one in enumerate(_ONES, 1)}  # fmt: skip
_NUMBERS |= {word: 10 + extra for extra, word in enumerate(
    ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
     "eighteen", "nineteen"))}  # fmt: skip
_NUMBERS |= _TENS | {"sixty": 60, "ninety": 90} | {one: digit for digit, one in enumerate(_ONES, 1)}
_FIRSTS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth")
_ORDINALS = {f"{tens}[- ]{word}": value + digit for tens, value in (("twenty", 20), ("thirty", 30))
             for digit, word in enumerate(_FIRSTS, 1)}  # fmt: skip
_ORDINALS |= {word: 10 + extra for extra, word in enumerate(
    ("tenth", "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth",
     "seventeenth", "eighteenth", "nineteenth", "twentieth"))}  # fmt: skip
_ORDINALS |= {"thirtieth": 30} | {word: digit for digit, word in enumerate(_FIRSTS, 1)}

_DAY_NAME = "|".join(_WEEKDAYS)
_SHORT_DAY = r"mon|tues?|wed|thu(?:rs?)?|fri|sat|sun"
_MONTH_NAME = "|".join(rf"{name[:3]}(?:{name[3:]})?" if name[3:] else name for name in _MONTHS)
_MONTH_NAME = _MONTH_NAME.replace("sep(?:tember)?", "sep(?:t(?:ember)?)?")
_CLOCK = r"(\d{1,2})(?:[:.](\d{2}))?"


@dataclass(frozen=True)
class When:
    day: date | None = None
    start: time | None = None
    minutes: int | None = None


def find_when(text: str, now: datetime) -> When:
    text = _tidy(text)
    moment, text = _find_moment(text, now)
    if moment:
        return When(moment.date(), moment.time(), _find_length(text)[0])
    half = _half_of_the_day(text)
    minutes, text = _find_length(text)
    day, text = _find_day(text, now.date())
    start, minutes_between = _find_time(text, half)
    return When(day, start, minutes_between or minutes)


def find_shift(text: str) -> timedelta | None:
    """ "An hour later", "two days earlier"."""
    pattern = r"\b(half an|an?|\d+) (hour|minute|min|day|week)s? (later|earlier)\b"
    if not (found := re.search(pattern, _tidy(text))):
        return None
    amount = {"half an": 0.5, "a": 1.0, "an": 1.0}.get(found[1]) or min(float(found[1]), 5000)
    minutes = {"hour": 60, "day": 24 * 60, "week": 7 * 24 * 60}.get(found[2], 1)
    return timedelta(minutes=amount * minutes) * (1 if found[3] == "later" else -1)


def _tidy(text: str) -> str:
    text = text.casefold().replace("’", "'")
    text = re.sub(r"\b([ap])\.? ?m\b\.?", r"\1m", text)
    for word, number in _ORDINALS.items():
        text = re.sub(rf"\b{word}\b", f"{number}th", text)
    for word, number in _NUMBERS.items():
        text = re.sub(rf"\b{word}\b", str(number), text)
    return " ".join(text.split())


def _without(text: str, found: re.Match[str]) -> str:
    """What was used once must not be used again: the 14 in "14 May" is not a time."""
    return f"{text[: found.start()]} | {text[found.end() :]}"


def _find_moment(text: str, now: datetime) -> tuple[datetime | None, str]:
    """ "In two hours", "in half an hour"."""
    if found := re.search(r"\bin (half an|an?|\d+) (hour|minute|min)s?\b", text):
        amount = {"half an": 0.5, "a": 1, "an": 1}.get(found[1]) or float(found[1])
        moment = now + timedelta(minutes=amount * (60 if found[2] == "hour" else 1))
        return moment.replace(second=0, microsecond=0), _without(text, found)
    return None, text


def _find_length(text: str) -> tuple[int | None, str]:
    not_a_length = r"(?! (?:late|early|before|after|earlier|later|ago|walk|drive|notice))"
    rules: tuple[tuple[str, Callable[[re.Match[str]], float]], ...] = (
        (r"\b(?:an|1) hour and a half\b", lambda _: 90),
        (r"\b(\d+) and a half hours?\b", lambda m: int(m[1]) * 60 + 30),
        (r"\b(?:three|3) quarters of an hour\b", lambda _: 45),
        (r"\b(?:a )?quarter of an hour\b", lambda _: 15),
        (r"\bhalf(?: an|[- ]a[n]?)?[- ]hour\b", lambda _: 30),
        (
            r"\b(\d+(?:\.\d+)?)[- ]?(?:hours?|hrs?|h)\b(?:,? (?:and )?(\d+) ?min(?:ute)?s?\b)?",
            lambda m: float(m[1]) * 60 + int(m[2] or 0),
        ),
        (r"\b(?:for|lasts?|takes?) (?:about )?an hour\b", lambda _: 60),
        (r"\b(\d+)[- ]?min(?:ute)?s?\b", lambda m: int(m[1])),
    )
    for pattern, length in rules:
        if found := re.search(pattern + not_a_length, text):
            return round(length(found)), _without(text, found)
    return None, text


def _find_day(text: str, today: date) -> tuple[date | None, str]:
    year = r"(?:,? (\d{4}))?"
    rules: tuple[tuple[str, Callable[[re.Match[str]], date | None]], ...] = (
        (r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", lambda m: _date(int(m[1]), int(m[2]), int(m[3]))),
        # The day comes first, as in most of the world.
        (
            r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})\b",
            lambda m: _date(int(m[3]), int(m[2]), int(m[1])),
        ),
        (r"\b(\d{1,2})/(\d{1,2})\b(?!/)", lambda m: _next(today, int(m[2]), int(m[1]))),
        (
            rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({_MONTH_NAME})\b\.?{year}",
            lambda m: _next(today, _month(m[2]), int(m[1]), m[3]),
        ),
        (
            rf"\b({_MONTH_NAME})\b\.? (?:the )?(\d{{1,2}})(?:st|nd|rd|th)?\b"
            rf"(?![:.]\d| ?[ap]m\b){year}",
            lambda m: _next(today, _month(m[1]), int(m[2]), m[3]),
        ),
        (r"\b(?:the )?day after tomorrow\b", lambda _: today + timedelta(2)),
        (r"\btomorrow\b", lambda _: today + timedelta(1)),
        (r"\b(?:today|tonight|this (?:morning|afternoon|evening))\b", lambda _: today),
        (r"\byesterday\b", lambda _: today - timedelta(1)),
        (r"\bin (an?|\d+) (day|week)s?\b", lambda m: today + _span(m[1], m[2])),
        (rf"\bnext week(?:,? on)? ({_DAY_NAME})\b", lambda m: _in_week(today, m[1], 1)),
        (
            rf"\b(?:(next|this) )?({_DAY_NAME})(?: (next week|week)\b)?",
            lambda m: _weekday(today, m[1], m[2], m[3]),
        ),
        (rf"\b(next|this|on) ({_SHORT_DAY})\b", lambda m: _weekday(today, m[1], m[2], None)),
        (r"\bthe (\d{1,2})(?:st|nd|rd|th)\b", lambda m: _next_with_day(today, int(m[1]))),
    )
    for pattern, resolve in rules:
        matches = list(re.finditer(pattern, text))
        days = {resolve(found) for found in matches}
        if len(days) == 1 and None not in days:
            return days.pop(), _without(text, matches[0])
        if days:
            return None, _without(text, matches[0])  # Two different days: that is for you to say.
    return None, text


def _find_time(text: str, half: str | None) -> tuple[time | None, int | None]:
    """The start, and the minutes until the end if there is one, as in "from 3 to 5 pm"."""
    found = re.search(
        rf"\b(from |between )?{_CLOCK} ?(am|pm)? ?(?:-|–|to|until|till|and) ?{_CLOCK} ?(am|pm)?\b",
        text,
    )
    if found and (found[1] or found[7] or (found[3] and found[6])):
        end_half = found[7]
        start_half = found[4]
        if not start_half and end_half:
            # "3 to 5 pm" starts in the afternoon, "11 to 1 pm" in the morning.
            crosses_noon = int(found[2]) % 12 > int(found[5]) % 12
            start_half = "am" if crosses_noon and end_half == "pm" else end_half
        start = _clock(found[2], found[3], start_half or half)
        end = _clock(found[5], found[6], end_half)
        if start and end:
            minutes = (end.hour * 60 + end.minute) - (start.hour * 60 + start.minute)
            if minutes < 0 and not end_half:
                minutes += 12 * 60
            return start, minutes if minutes > 0 else None

    past = r"\b(half|quarter|\d{1,2})(?: minutes?)? (past|to) (\d{1,2})\b ?(am|pm)?"
    if (found := re.search(past, text)) and (found[2] == "past" or not found[1].isdigit()):
        shift = {"half": 30, "quarter": 15}.get(found[1]) or int(found[1])
        if hour := _clock(found[3], None, found[4] or half):
            moment = datetime.combine(date(2000, 1, 2), hour)
            moment += timedelta(minutes=shift if found[2] == "past" else -shift)
            return moment.time(), None

    for pattern in (
        rf"\b{_CLOCK} ?(am|pm|o'?clock)\b",
        r"\b(\d{1,2}):(\d{2})\b()",
        rf"\bat {_CLOCK}\b()(?! ?(?:%|percent|rupees|dollars|euros|people|persons))",
    ):
        if found := re.search(pattern, text):
            return _clock(found[1], found[2], found[3] if found[3] in ("am", "pm") else half), None
    if re.search(r"\b(?:noon|midday)\b", text):
        return time(12), None
    return None, None


def _half_of_the_day(text: str) -> str | None:
    if re.search(r"\bmorning\b", text):
        return "am"
    return "pm" if re.search(r"\b(?:afternoon|evening|tonight|night)\b", text) else None


def _clock(hour: str, minute: str | None, half: str | None) -> time | None:
    hours, minutes = int(hour), int(minute or 0)
    if half and 1 <= hours <= 12:
        hours = hours % 12 + (12 if half == "pm" else 0)
    elif not half and 1 <= hours <= 6 and len(hour) == 1:
        hours += 12  # "At 3" is hardly ever at night. "03:00" is.
    return time(hours, minutes) if hours < 24 and minutes < 60 else None


def _date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _next(today: date, month: int, day: int, year: str | None = None) -> date | None:
    if year:
        return _date(int(year), month, day)
    this_year = _date(today.year, month, day)
    return this_year if this_year and this_year >= today else _date(today.year + 1, month, day)


def _next_with_day(today: date, day: int) -> date | None:
    this_month = _date(today.year, today.month, day)
    if this_month and this_month >= today:
        return this_month
    following = today.replace(day=1) + timedelta(32)
    return _date(following.year, following.month, day)


def _month(name: str) -> int:
    return next(n for n, month in enumerate(_MONTHS, 1) if month.startswith(name[:3]))


def _span(amount: str, unit: str) -> timedelta:
    count = int(amount) if amount.isdigit() else 1
    return timedelta(days=min(count, 5000) * (7 if unit == "week" else 1))


def _in_week(today: date, name: str, weeks: int) -> date:
    monday = today - timedelta(today.weekday())
    return monday + timedelta(_number_of(name) + 7 * weeks)


def _weekday(today: date, which: str | None, name: str, week: str | None) -> date:
    """ "Friday" is the next one. "Next Friday" is the one in the next week, from Monday on."""
    if which == "next" or week == "next week":
        return _in_week(today, name, 1)
    ahead = (_number_of(name) - today.weekday()) % 7
    if ahead == 0 and which != "this":
        ahead = 7
    return today + timedelta(ahead + (7 if week == "week" else 0))


def _number_of(name: str) -> int:
    return next(n for n, day in enumerate(_WEEKDAYS) if day.startswith(name[:3]))
