"""Trusted example plugin. Only loaded via an explicit --plugin argument."""

from youai.contracts import Context, Processor, Registry, Values

API_VERSION = 1


async def annotate(ctx: Context, data: Values, settings: Values) -> Values:
    ctx.event("annotation.ready")
    return {"text": settings["label"] + " · " + data["text"]}


def register(registry: Registry) -> None:
    registry.add(
        "example.label@1",
        Processor(
            inputs={"text": "text"},
            outputs={"text": "text"},
            settings={"label": "text"},
            run=annotate,
            retry_safe=True,
        ),
    )
