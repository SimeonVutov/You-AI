"""Choose a single configured speaker for a turn."""

from .contracts import IDENTIFIER, Context, RunError, Values, integer, keys, require
from .models import Models


def validate_selector(settings: Values, models: Models) -> None:
    speakers = settings["speakers"]
    default = settings["default"]
    require(default in speakers, "Default speaker must be listed")
    for name, role in speakers.items():
        require(IDENTIFIER.fullmatch(name) and name != "auto", f"Invalid speaker: {name}")
        require(isinstance(role, str) and IDENTIFIER.fullmatch(role), f"Invalid role for {name}")
    models.resolve(speakers[default])

    for rule in settings["rules"]:
        keys(rule, {"terms", "prefixes", "max_words", "speaker"}, "speaker rule")
        choice = rule.get("speaker")
        require(("terms" in rule) != ("prefixes" in rule), "Specify terms or prefixes")
        terms = rule.get("terms", rule.get("prefixes"))
        if "max_words" in rule:
            integer(rule["max_words"], 1, 1000, "max_words")
        require(isinstance(choice, str) and choice in speakers, "Unknown speaker in rule")
        require(
            isinstance(terms, list)
            and terms
            and all(isinstance(t, str) and t.strip() for t in terms),
            "Speaker rules need non-empty terms",
        )


def matches(text: str, rule: Values) -> bool:
    if "max_words" in rule and len(text.split(None, rule["max_words"])) > rule["max_words"]:
        return False
    if "terms" in rule:
        return any(term.casefold() in text for term in rule["terms"])
    for prefix in rule["prefixes"]:
        start = prefix.casefold()
        if text.startswith(start) and (len(text) == len(start) or text[len(start)] in " ,.!?:\n\t"):
            return True
    return False


async def select(ctx: Context, data: Values, settings: Values) -> Values:
    speakers = settings["speakers"]
    default = settings["default"]
    choice = default
    source = "default"

    if ctx.speaker is not None:
        if ctx.speaker not in speakers:
            raise RunError(f"Unknown speaker. Choose from {', '.join(speakers)}")
        choice = ctx.speaker
        source = "override"
    else:
        text = data["text"].casefold()
        for rule in settings["rules"]:
            if matches(text, rule):
                choice = rule["speaker"]
                source = "rule"
                break

    # An optional model can share the default server's port. Check its alias
    # before dispatch. Ordinary default turns need no extra HTTP round trip.
    if speakers[choice] != speakers[default] and not await ctx.available(speakers[choice]):
        if source == "override":
            raise RunError(f"Speaker {choice} unavailable. Check its binding and running server.")
        ctx.event("notice", message=f"Speaker {choice} unavailable. Using {default}.")
        choice = default
        source = "fallback"

    role = speakers[choice]
    ctx.event("speaker.selected", speaker=choice, role=role, source=source)
    return {"role": role}
