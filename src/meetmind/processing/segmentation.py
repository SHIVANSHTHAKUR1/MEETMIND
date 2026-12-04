"""Token-bounded transcript segmentation."""

from dataclasses import dataclass

from meetmind.domain.transcript import TranscriptSegment


@dataclass(frozen=True)
class TranscriptChunk:
    """A chunk of complete speaker turns."""

    index: int
    segments: list[TranscriptSegment]
    context: list[TranscriptSegment]


def estimate_tokens(text: str) -> int:
    """Estimate tokens cheaply without requiring a model tokenizer."""

    return max(1, (len(text) + 3) // 4)


def segment_transcript(
    segments: list[TranscriptSegment],
    target_tokens: int = 2_000,
    context_turns: int = 2,
) -> list[TranscriptChunk]:
    """Split a transcript on speaker-turn boundaries under the target budget."""

    if target_tokens < 1:
        raise ValueError("target_tokens must be positive")
    chunks: list[TranscriptChunk] = []
    current: list[TranscriptSegment] = []
    current_tokens = 0
    for segment in segments:
        segment_tokens = estimate_tokens(segment.text)
        if current and current_tokens + segment_tokens > target_tokens:
            chunks.append(
                TranscriptChunk(
                    index=len(chunks),
                    segments=current,
                    context=chunks[-1].segments[-context_turns:] if chunks else [],
                )
            )
            current = []
            current_tokens = 0
        current.append(segment)
        current_tokens += segment_tokens
    if current:
        chunks.append(
            TranscriptChunk(
                index=len(chunks),
                segments=current,
                context=chunks[-1].segments[-context_turns:] if chunks else [],
            )
        )
    return chunks
