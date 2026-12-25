"""Choose a single configured speaker for a turn."""

from .contracts import IDENTIFIER, Context, RunError, Values, keys, require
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
        keys(rule, {"terms", "speaker"}, "speaker rule")
        choice = rule.get("speaker")
        terms = rule.get("terms")
        require(isinstance(choice, str) and choice in speakers, "Unknown speaker in rule")
        require(
            isinstance(terms, list)
            and terms
            and all(isinstance(t, str) and t.strip() for t in terms),
            "Speaker rules need non-empty terms",
        )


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
            if any(term.casefold() in text for term in rule["terms"]):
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
