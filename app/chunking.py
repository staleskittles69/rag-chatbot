"""Overlapping character-window chunker.

Each segment (one PDF page, or a whole DOCX) is chunked independently, so a
chunk never spans two pages and its page reference is exact.
"""


def split_text(text, size, overlap):
    if size <= 0:
        raise ValueError("CHUNK_SIZE must be positive")
    overlap = max(0, min(overlap, size // 2))
    text = text.strip()
    if len(text) <= size:
        return [text] if text else []

    chunks, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            # Prefer to break on a paragraph, line or word boundary in the last 30% of the window.
            window_floor = start + int(size * 0.7)
            for sep in ("\n\n", "\n", ". ", " "):
                cut = text.rfind(sep, window_floor, end)
                if cut != -1:
                    end = cut + len(sep)
                    break
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(text):
            break
        next_start = end - overlap
        # Start the overlap on a word boundary where possible.
        space = text.find(" ", next_start, end)
        if space != -1:
            next_start = space + 1
        start = max(next_start, start + 1)  # always make progress
    return chunks


def chunk_segments(segments, size, overlap):
    """segments: [(page, text)] -> [(page, chunk_index, text)]"""
    out, index = [], 0
    for page, text in segments:
        for piece in split_text(text, size, overlap):
            out.append((page, index, piece))
            index += 1
    return out
