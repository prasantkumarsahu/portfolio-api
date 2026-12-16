"""Limits shared with the chat panel on the site (src/lib/chat/limits.ts there)."""

MAX_MESSAGE_CHARS = 500  # characters in one visitor message
MAX_MESSAGES = 40  # messages accepted in one request (the conversation so far)
CONTEXT_MESSAGES = 12  # most recent messages passed to the model, to bound cost
MAX_OUTPUT_TOKENS = 700  # cap on the length of one answer
