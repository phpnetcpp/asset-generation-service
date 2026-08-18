import asyncio
import base64
import random
from typing import Literal
from xml.sax.saxutils import escape

from pydantic import BaseModel, Field

from ..errors import UpstreamUnavailable
from ..models import AssetKind
from .base import RunContext, WorkflowDefinition, WorkflowResult
from .registry import registry

_DIMENSIONS = {"1:1": (640, 640), "16:9": (960, 540), "4:5": (560, 700)}

_PALETTES = {
    "studio": ("#f5f5f4", "#1c1917", "#a8a29e"),
    "lifestyle": ("#fef3c7", "#78350f", "#f59e0b"),
    "flat-lay": ("#e0f2fe", "#0c4a6e", "#0284c7"),
    "neon": ("#1e1b4b", "#f5d0fe", "#a21caf"),
}


class ProductImageInputs(BaseModel):
    product: str = Field(
        min_length=2,
        max_length=120,
        title="Product",
        description="The product to render.",
        examples=["Ceramic pour-over kettle"],
    )
    style: Literal["studio", "lifestyle", "flat-lay", "neon"] = Field(
        default="studio", title="Style"
    )
    aspect_ratio: Literal["1:1", "16:9", "4:5"] = Field(default="1:1", title="Aspect ratio")
    notes: str | None = Field(
        default=None, max_length=280, title="Art direction notes", description="Optional."
    )


@registry.register
class ProductImageWorkflow(WorkflowDefinition[ProductImageInputs]):
    """The flaky one.

    Image generation fans out to a rate-limited upstream service, so this
    workflow fails a configurable fraction of the time to exercise the
    retry path end to end.
    """

    slug = "product_image"
    name = "Generate product image"
    description = "Renders a product shot in a chosen style and aspect ratio."
    kind = AssetKind.IMAGE
    input_model = ProductImageInputs
    timeout_seconds = 30.0

    def asset_name(self, inputs: ProductImageInputs) -> str:
        return f"Image: {inputs.product}"

    async def execute(self, inputs: ProductImageInputs, ctx: RunContext) -> WorkflowResult:
        width, height = _DIMENSIONS[inputs.aspect_ratio]
        await asyncio.sleep(random.uniform(1.5, 3.5) * ctx.settings.workflow_speed_factor)

        if random.random() < ctx.settings.image_workflow_failure_rate:
            # Cost is still recorded for the failed attempt: upstream charged us.
            raise UpstreamUnavailable(
                "Image service returned 503 (capacity). This is safe to retry.",
                cost_micro_usd=500,
            )

        return WorkflowResult(
            content={
                "format": "image",
                "mime_type": "image/svg+xml",
                "width": width,
                "height": height,
                "data_uri": _render_placeholder(inputs, width, height),
                "prompt_echo": inputs.notes or "",
            },
            cost_micro_usd=8000 + width * height // 200,
            metadata={"model": "mock-diffusion-v2", "aspect_ratio": inputs.aspect_ratio},
        )


def _render_placeholder(inputs: ProductImageInputs, width: int, height: int) -> str:
    background, ink, accent = _PALETTES[inputs.style]
    label = escape(inputs.product)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="{width}" height="{height}" fill="{background}"/>'
        f'<circle cx="{width / 2}" cy="{height / 2}" r="{min(width, height) / 3.2}" '
        f'fill="{accent}" opacity="0.35"/>'
        f'<text x="50%" y="{height / 2}" text-anchor="middle" fill="{ink}" '
        f'font-family="Helvetica, Arial, sans-serif" font-size="{min(width, height) / 16}" '
        f'font-weight="600">{label}</text>'
        f'<text x="50%" y="{height / 2 + min(width, height) / 11}" text-anchor="middle" '
        f'fill="{ink}" font-family="Helvetica, Arial, sans-serif" '
        f'font-size="{min(width, height) / 26}" opacity="0.7">'
        f"{escape(inputs.style)} &#183; {inputs.aspect_ratio}</text>"
        f"</svg>"
    )
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"
