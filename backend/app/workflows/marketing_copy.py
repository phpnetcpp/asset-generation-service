import asyncio
import random
from typing import Literal

from pydantic import BaseModel, Field

from ..models import AssetKind
from .base import RunContext, WorkflowDefinition, WorkflowResult
from .registry import registry

_LENGTH_TO_WORDS = {"short": 40, "medium": 90, "long": 180}

_OPENERS = {
    "friendly": "Say hello to {topic}",
    "professional": "Introducing {topic}",
    "playful": "{topic}, but make it fun",
    "urgent": "Last chance: {topic}",
}

_CTAS = {
    "friendly": "Come take a look",
    "professional": "Request a demo",
    "playful": "Give it a whirl",
    "urgent": "Claim your spot today",
}


class MarketingCopyInputs(BaseModel):
    topic: str = Field(
        min_length=3,
        max_length=120,
        title="Topic",
        description="What the copy is about.",
        examples=["Autumn sneaker drop"],
    )
    tone: Literal["friendly", "professional", "playful", "urgent"] = Field(
        default="friendly", title="Tone"
    )
    length: Literal["short", "medium", "long"] = Field(default="medium", title="Length")


@registry.register
class MarketingCopyWorkflow(WorkflowDefinition[MarketingCopyInputs]):
    slug = "marketing_copy"
    name = "Generate marketing copy"
    description = "Writes a short campaign brief: headline, body and call to action."
    kind = AssetKind.TEXT
    input_model = MarketingCopyInputs
    timeout_seconds = 20.0

    def asset_name(self, inputs: MarketingCopyInputs) -> str:
        return f"Copy: {inputs.topic}"

    async def execute(self, inputs: MarketingCopyInputs, ctx: RunContext) -> WorkflowResult:
        words = _LENGTH_TO_WORDS[inputs.length]
        await asyncio.sleep(random.uniform(0.8, 2.2) * ctx.settings.workflow_speed_factor)

        headline = _OPENERS[inputs.tone].format(topic=inputs.topic)
        sentence = (
            f"{inputs.topic} is built for people who care about the details, "
            f"and it shows in every single one of them."
        )
        repeats = max(1, round(words / len(sentence.split())))
        body = " ".join([sentence] * repeats)

        return WorkflowResult(
            content={
                "format": "markdown",
                "headline": headline,
                "body": body,
                "call_to_action": _CTAS[inputs.tone],
            },
            # Pretend upstream billed us per generated word.
            cost_micro_usd=1200 + words * 40,
            metadata={"model": "mock-copy-v1", "word_target": words},
        )
