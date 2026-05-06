"""Token estimation helpers."""


def estimate_tokens(text: str) -> int:
	"""
	Estimate token count from text.

	Uses the ~4 chars/token heuristic. For production, swap with tiktoken
	if the dependency is available.
	"""
	try:
		import tiktoken
		enc = tiktoken.encoding_for_model("gpt-4")
		return len(enc.encode(text))
	except ImportError:
		return max(1, len(text) // 4)
