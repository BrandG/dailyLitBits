from google import genai
from google.genai import types
import anthropic
import config
import time
import random
import json
import re

# Use the recommended model name for the new SDK
GENAI_MODEL_NAME = config.GEMINI_MODEL

# AI_PROVIDER picks who writes recaps, blurbs and recommendations. Prompts are
# shared; only the call differs. Gemini stays the default so that changing
# provider is a deliberate .env edit, not a side effect of an upgrade.
PROVIDER = config.AI_PROVIDER

# Initialize client if API key is present
client = None
if config.GEMINI_API_KEY:
    client = genai.Client(api_key=config.GEMINI_API_KEY)

claude = None
if config.ANTHROPIC_API_KEY:
    # The SDK retries 429s and 5xx itself, with backoff; five attempts rides
    # out a rate-limit burst during a long recap backfill.
    claude = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=5)

# Token use of the most recent Claude call, for tools/recap_trial.py.
# output_tokens includes thinking, which is billed as output.
last_usage = {}

# Server-side refusal fallback exists for Opus and Sonnet, not for Haiku 5.5
# (there, a fallbacks list is a 400 and "default" does nothing).
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _claude_complete(prompt, model=None, max_tokens=16000):
    """One Claude call. Returns the text, or None on a refusal or any error.

    None is what the Gemini path returns for a blocked prompt, so a declined
    chunk is skipped and the recap chain carries on, as it does for Gemini's
    PROHIBITED_CONTENT. Effort is the thinking control on current models
    (thinking cannot be turned off on Sonnet/Opus 5.6); low suits a
    two-sentence summary and keeps billed thinking small.
    """
    global last_usage
    if not claude:
        print("   [AI Error] No ANTHROPIC_API_KEY found or client not initialized.")
        return None

    model = model or config.ANTHROPIC_MODEL
    params = dict(
        model=model,
        max_tokens=max_tokens,
        output_config={"effort": config.ANTHROPIC_EFFORT},
        messages=[{"role": "user", "content": prompt}],
    )
    try:
        if "haiku" in model:
            response = claude.messages.create(**params)
        else:
            response = claude.beta.messages.create(
                betas=[FALLBACK_BETA], fallbacks="default", **params)
    except anthropic.APIStatusError as e:
        print(f"   [AI Error] Claude {e.status_code}: {e.message}")
        return None
    except anthropic.APIConnectionError as e:
        print(f"   [AI Error] Claude connection failed: {e}")
        return None

    last_usage = {"input_tokens": response.usage.input_tokens,
                  "output_tokens": response.usage.output_tokens,
                  "model": response.model}

    if response.stop_reason == "refusal":
        category = getattr(response.stop_details, "category", None)
        print(f"   [AI Blocked] Claude refusal ({category}): skipping this chunk.")
        return None

    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        print(f"   [AI Error] Claude returned no text (stop_reason {response.stop_reason}).")
        return None
    return text


def complete(prompt):
    """Plain text completion on whichever provider is configured."""
    if PROVIDER == "anthropic":
        return _claude_complete(prompt)
    if not client:
        return None
    response = client.models.generate_content(model=GENAI_MODEL_NAME, contents=prompt)
    return response.text.strip() if response.text else None

# Define safety settings for the new SDK
SAFETY_SETTINGS = [
    types.SafetySetting(category='HARM_CATEGORY_HARASSMENT', threshold='BLOCK_NONE'),
    types.SafetySetting(category='HARM_CATEGORY_HATE_SPEECH', threshold='BLOCK_NONE'),
    types.SafetySetting(category='HARM_CATEGORY_SEXUALLY_EXPLICIT', threshold='BLOCK_NONE'),
    types.SafetySetting(category='HARM_CATEGORY_DANGEROUS_CONTENT', threshold='BLOCK_NONE'),
]

def generate_recap(current_text_chunk, previous_recap=None, model=None):
    """A 'story so far' through this chunk. model names a Claude model to use
    regardless of AI_PROVIDER, which is how tools/recap_trial.py compares."""
    use_claude = PROVIDER == "anthropic" or model is not None
    if not (claude if use_claude else client):
        key = "ANTHROPIC_API_KEY" if use_claude else "GEMINI_API_KEY"
        print(f"   [AI Error] No {key} found or client not initialized.")
        return None

    # Prepare Prompt
    if not previous_recap:
        prompt = f"""
        You are a literary assistant analyzing a classic public domain novel.
        Summarize the following opening book excerpt in 2-3 sentences.
        Focus on identifying the main characters and the setting. Use specific names.

        STYLE:
        - Plain text only: no markdown, no asterisks, no headings, no bullet points.
        - At most 60 words.
        - Report what happens. No commentary on themes, tone or significance.
        
        CONTEXT: This is a fictional story (Public Domain). Do not censor literary themes.
        
        TEXT:
        {current_text_chunk[:10000]} 
        """
    else:
        prompt = f"""
        You are writing a 'Previously On' recap for a serialized novel.
        
        CONTEXT: This is a fictional story (Public Domain).
        
        STORY CONTEXT (What happened before):
        {previous_recap}
        
        NEW TEXT (Just happened):
        {current_text_chunk[:10000]}
        
        TASK:
        Write a concise (2-3 short sentences) summary of the NEW TEXT that integrates it with the STORY CONTEXT.
        - Explicitly name characters (e.g. use "Gregor", not "he").
        - Explain how the plot has advanced.
        - Start with "Previously:" or just the summary.

        STYLE:
        - Plain text only: no markdown, no asterisks, no headings, no bullet points.
        - At most 60 words.
        - Report what happens. No commentary on themes, tone or significance.
        """

    if use_claude:
        return _claude_complete(prompt, model=model)

    # --- RETRY LOGIC ---
    max_retries = 5
    base_delay = 5 # seconds

    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=GENAI_MODEL_NAME,
                contents=prompt,
                config=types.GenerateContentConfig(
                    safety_settings=SAFETY_SETTINGS,
                    # timeout is set differently in the new SDK or managed by the client
                )
            )
            
            # A prompt-level block is deterministic, so retrying the same
            # prompt only burns the backoff. PROHIBITED_CONTENT is one of
            # Gemini's non-configurable filters: the BLOCK_NONE settings above
            # do not affect it, and neither does sending no safety settings.
            # Classic literature trips it - Dostoevsky, Joyce and Tolstoy all
            # did during the 2026-10-26 recap run. Report and give up on this
            # one chunk rather than the whole book.
            feedback = getattr(response, "prompt_feedback", None)
            blocked = getattr(feedback, "block_reason", None) if feedback else None
            if blocked:
                print(f"   [AI Blocked] {blocked}: skipping this chunk, not retrying.")
                return None

            if not response.text:
                raise ValueError("Model returned empty response")

            return response.text.strip()
            
        except Exception as e:
            # Check for rate limiting or other retriable errors
            error_str = str(e).lower()
            if "429" in error_str or "resource_exhausted" in error_str:
                jitter = random.uniform(0, 3)
                wait_time = (base_delay * (2 ** attempt)) + jitter
                print(f"   [429 Hit] {e}") 
                print(f"   -> Cooling down for {wait_time:.2f}s...")
                time.sleep(wait_time)
            else:
                print(f"   [AI Error] Attempt {attempt+1} failed: {e}")
                time.sleep(2) 
    
    print("   [AI Error] Max retries exceeded.")
    return None

def get_recommendations(read_titles, available_books):
    """
    Asks Gemini to pick 3 books from 'available_books' based on 'read_titles'.
    Returns a list of 3 book_ids.
    """
    if not (claude if PROVIDER == "anthropic" else client):
        return []

    # Convert available books to a lightweight text list for the prompt
    library_text = ""
    for b in available_books:
        library_text += f"{b['id']}: {b['title']} by {b['author']}\n"

    prompt = f"""
    You are a librarian.

    THE USER HAS READ:
    {", ".join(read_titles)}

    THE AVAILABLE LIBRARY:
    {library_text}

    TASK:
    Select exactly 3 books from the LIBRARY that the user would enjoy based on what they have read.
    Provide a brief reason for each (but we only need the IDs).

    OUTPUT FORMAT:
    Return ONLY a raw JSON list of the book IDs. Do not use markdown blocks.
    Example: ["pg123", "pg99", "pg45"]
    """

    try:
        text = complete(prompt)
        if not text:
            return []

        # Cleanup: Remove markdown code blocks if Gemini adds them
        if text.startswith("```"):
            text = re.sub(r"^```json|^```", "", text).strip()
            text = re.sub(r"```$", "", text).strip()

        return json.loads(text)

    except Exception as e:
        print(f"   [AI Recommendation Error] {e}")
        return []

