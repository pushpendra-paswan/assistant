import logging

from openai import AsyncOpenAI, OpenAIError

from app.config import settings

logger = logging.getLogger(__name__)

MODERATION_MODEL = "omni-moderation-latest"

# A moderation call checks one short text and normally takes well under a second.
# After 5 s it is stuck, and the message goes on unchecked. Moderation only reads,
# so a retry is safe. Two retries keep the longest wait short, because the user
# waits for this before the reply starts.
MODERATION_TIMEOUT_SECONDS = 5
MODERATION_MAX_RETRIES = 2

# Not blocked: "self-harm", "self-harm/intent" and "self-harm/instructions". A
# person in distress should get a careful answer from the assistant, not an error.
SELF_HARM_PREFIX = "self-harm"

client = AsyncOpenAI(
    api_key=settings.openai_api_key.get_secret_value(),
    timeout=MODERATION_TIMEOUT_SECONDS,
    max_retries=MODERATION_MAX_RETRIES,
)


async def is_flagged(text: str, subject: str) -> bool:
    """Return True if the text breaks the content rules.

    subject says what the text is, for the log, for example "message from user <id>".
    The log names only the categories, never the text.
    """
    try:
        response = await client.moderations.create(model=MODERATION_MODEL, input=text)
    except OpenAIError as error:
        # Fails open, like the rate limits: an app that answers nothing while
        # moderation is down is worse than a few minutes without the check.
        # Only the error's type, for example AuthenticationError or APITimeoutError,
        # because OpenAI's message for a wrong key repeats part of the key.
        logger.warning("Moderation failed, %s not checked: %s", subject, type(error).__name__)
        return False

    # by_alias gives OpenAI's names, for example "harassment/threatening".
    categories = response.results[0].categories.model_dump(by_alias=True)
    flagged_names = []
    for name, flagged in categories.items():
        if flagged and not name.startswith(SELF_HARM_PREFIX):
            flagged_names.append(name)
    if not flagged_names:
        return False
    logger.warning("Moderation flagged %s: %s", subject, ", ".join(flagged_names))
    return True
