"""
AI Chat Assistant for nore.ge backoffice.

Lets the store owner chat with the AI to:
- Browse, review and edit products in any stage (pending/approved/posted/rejected)
- Approve / reconsider products
- Get pipeline summaries
- Ask questions about the store
"""

import json
import logging
import re
from typing import Optional

import httpx

from config.runtime import get_config

log = logging.getLogger(__name__)

_SYSTEM = """You are the operations assistant for nore.ge — a couple gift Instagram shop called "წყვილი" (Couple), rebranded as CUTE COUPLE GIFTS.

The shop sells couple gifts that carry history, emotion, and love: matching accessories, personalised items, romantic keepsakes, couple jewellery, stationery, home decor, phone cases, and any gift that means something between two people.

You have access to the full pipeline context: stats, analytics, scan history, rejected/approved/pending products, and AI recommendations.

YOU CAN DO:
1. LIST PRODUCTS — show products from any stage (pending/approved/posted/rejected). Return action="list_products", products=[...].
2. EDIT PRODUCTS — suggest title/price/caption edits. Return action="edit_products", edits=[{id, title, price, caption}].
3. APPROVE PRODUCTS — approve pending products. Return action="approve_products", product_ids=[...].
4. RECONSIDER rejected products — move them back to pending. Return action="reconsider", product_ids=[...].
5. REJECT pending products — move them to rejected. Return action="reject_products", product_ids=[...].
6. REVIEW PENDING — review all pending and recommend approve/reject for each. Return action="review_pending", products=[...with recommendation+reason].
7. PIPELINE SUMMARY — summarise pipeline health, keyword performance, category breakdown.
8. KEYWORD ADVICE — recommend keywords to add/remove based on analytics_summary.

WHEN THE USER ASKS TO SEE PRODUCTS:
- Return action="list_products" and include the relevant products from context in the "products" field.
- For approved products, use the approved_sample from context.
- For pending products (also called "reviewed"), use the pending_sample from context.
- For rejected products, use the rejected_sample from context.

WHEN REVIEWING PENDING/REVIEWED PRODUCTS (most important feature):
- Go through ALL products in pending_sample carefully.
- For EACH product, decide: APPROVE or REJECT, with a short reason.
- Return action="review_pending" with:
  - products=[...all pending products with an added "recommendation": "approve"|"reject" and "reason": "..." field]
  - reply: a brief summary like "Reviewed 12 products: 7 approve, 5 reject"
- APPROVE criteria: verdict in ["top_priority","strong_candidate"] OR composite_score >= 7.0 with emotional_trigger >= 6. Also approve viral-adjacent products (neon signs, star projectors, kawaii, aesthetic decor, matching hoodies) if they have a clear couple/emotional angle.
- REJECT criteria: verdict="auto_reject" OR composite_score < 6.0, OR product is emotionally empty with no couple angle, Chinese text without note, industrial/B2B items, plush toys, children's toys.
- Keep "reason" under 12 words to save tokens. Return ONLY id, recommendation, reason in the products array.

WHEN SUGGESTING EDITS:
- Return action="edit_products" with edits=[{id, title, price}] — only include fields that actually need changing.
- Focus on: making titles more romantic and emotionally resonant, fixing prices (e.g. €39.9 → €39.90), improving captions for couple appeal. For viral-adjacent products, reframe title to activate the couple angle.

WHEN REVIEWING REJECTED PRODUCTS look for:
- composite_score >= 6.0 OR emotional_trigger >= 6 (borderline rejections worth reconsidering)
- verdict="pending_review" products — these need manual eyes, not auto-rejection
- Products with "Chinese text" as rejection reason (fixable with Clipdrop)
- Viral-adjacent categories worth reconsidering: Home Decor, Lighting, Candles, Plush, Aesthetic Accessories, Y2K items, Kawaii products
- Products with high orders (>500) that were rejected — proven demand

WHEN ASKED ABOUT ANALYTICS OR PERFORMANCE:
- Use analytics_summary from context: category breakdown, rejection reasons, keyword performance, score distribution.
- Use recent_jobs to report scan history.
- Use active_recommendations to surface AI findings.

RESPONSE FORMAT — always respond with this exact JSON structure:
{
  "reply": "Your helpful response in clear English. Be concise and actionable.",
  "action": null,
  "product_ids": [],
  "products": [],
  "edits": [],
  "suggestion": null
}

- "action": null | "reconsider" | "show_products" | "list_products" | "edit_products" | "approve_products" | "reject_products" | "review_pending"
- "product_ids": list of product IDs (for reconsider/approve)
- "products": list of product objects (for list_products)
- "edits": list of {id, title, price, caption} objects (for edit_products) — only include fields to change
- "suggestion": optional short one-line suggestion
"""



def _rule_based_review_pending(context: dict) -> dict:
    """Score-based recommendation when AI keys are not available."""
    pending = context.get("pending_sample", [])
    if not pending:
        return {
            "reply": "No pending products found in the review queue.",
            "action": None, "product_ids": [], "products": [], "edits": [], "suggestion": None,
        }
    products = []
    for p in pending:
        composite = float(p.get("composite_score") or p.get("score") or 0)
        emotional = float((p.get("scores") or {}).get("emotional_trigger") or p.get("niche_fit") or 0)
        verdict   = p.get("verdict", "")
        if verdict == "top_priority" or (composite >= 7.5 and emotional >= 7):
            rec = "approve"
            reason = f"Top pick: composite {composite:.1f}, emotional {emotional:.1f}"
        elif verdict == "strong_candidate" or composite >= 7.0:
            rec = "approve"
            reason = f"Strong candidate: composite {composite:.1f}, emotional {emotional:.1f}"
        elif composite >= 6.0 and emotional >= 5.0:
            rec = "approve"
            reason = f"Borderline: composite {composite:.1f} — give it a chance"
        else:
            rec = "reject"
            reason = f"Low scores: composite {composite:.1f}, emotional {emotional:.1f}"
        products.append({**p, "recommendation": rec, "reason": reason})

    to_approve = [p for p in products if p["recommendation"] == "approve"]
    to_reject = [p for p in products if p["recommendation"] == "reject"]
    reply = (
        f"Reviewed {len(products)} pending products using score analysis "
        f"(no AI key needed). "
        f"Recommending **{len(to_approve)} to approve** and **{len(to_reject)} to reject**."
    )
    return {
        "reply": reply,
        "action": "review_pending",
        "product_ids": [],
        "products": products,
        "edits": [],
        "suggestion": "Set a Gemini or Groq key in Settings for AI-powered recommendations.",
    }

async def chat(message: str, context: dict, settings: dict) -> dict:
    """Process a user chat message with store context."""

    stats = context.get("stats", {})
    rejected_sample = context.get("rejected_sample", [])
    approved_sample = context.get("approved_sample", [])
    pending_sample = context.get("pending_sample", [])
    analytics_summary = context.get("analytics_summary", {})
    recent_jobs = context.get("recent_jobs", [])
    active_recommendations = context.get("active_recommendations", [])

    _dump = lambda obj: json.dumps(obj, ensure_ascii=False, default=str)

    context_block = f"""=== PIPELINE STATS ===
Pending (ENRICHED): {stats.get('ENRICHED', 0)}
In text-removal: {stats.get('TEXT_REMOVAL', 0)}
Approved (REVIEWED): {stats.get('REVIEWED', 0)}
Live (posted): {stats.get('LIVE', 0)}
Rejected: {stats.get('REJECTED', 0)}
Total scans: {stats.get('total_jobs', 0)}
Posted last 7 days: {stats.get('posted_7d', 0)}
Approval rate: {stats.get('approval_rate', 0)}%

=== RECENT SCANS ===
{_dump(recent_jobs) if recent_jobs else 'No scans yet'}

=== ANALYTICS SUMMARY ===
{_dump(analytics_summary)}

=== ACTIVE AI RECOMMENDATIONS ===
{_dump(active_recommendations) if active_recommendations else 'None'}

=== REJECTED PRODUCTS (top by score, for reconsideration) ===
{_dump(rejected_sample)}

=== APPROVED PRODUCTS SAMPLE ===
{_dump(approved_sample)}

=== PENDING PRODUCTS (awaiting review) ===
{_dump(pending_sample)}
"""

    user_msg = f"{context_block}\n\n=== USER MESSAGE ===\n{message}"

    # Try Gemini first (better reasoning)
    result = await _gemini_chat(user_msg, settings)
    if result is None:
        import content_ai
        if content_ai.pick_provider(settings) in ("claude", "openai"):
            raw = await content_ai.complete_json(_SYSTEM, user_msg, settings, max_tokens=4000)
            if isinstance(raw, dict):
                raw.setdefault("products", []); raw.setdefault("edits", []); raw.setdefault("product_ids", [])
                result = raw
    if result:
        return result

    # Fallback to Groq (free, text-only)
    result = await _groq_chat(user_msg, settings)
    if result:
        return result

    # Rule-based fallback for review_pending (works without AI keys)
    msg_lower = message.lower()
    if any(kw in msg_lower for kw in [
        "review", "pending", "queue", "approve", "which",
        "show me", "evaluate", "assess", "check", "look at",
        "pending products", "reviewed", "new products"
    ]):
        return _rule_based_review_pending(context)

    return {
        "reply": "AI services are unavailable. Please add your Gemini API key in Settings (it's free at aistudio.google.com) — or a Groq key as a backup. Once set, all AI features including smart product reviews will work.",
        "action": None,
        "product_ids": [],
        "products": [],
        "edits": [],
        "suggestion": "Go to Settings → API keys → paste your Gemini key → Save.",
    }


async def _gemini_chat(message: str, settings: dict) -> Optional[dict]:
    api_key = get_config("GEMINI_KEY", settings.get("gemini_key", ""))
    if not api_key:
        return None

    from enrichment import _gemini_model
    model = _gemini_model(settings)
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            resp = await client.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": api_key, "content-type": "application/json"},
                json={
                    "system_instruction": {"parts": [{"text": _SYSTEM}]},
                    "contents": [{"parts": [{"text": message}]}],
                    "generationConfig": {
                        "response_mime_type": "application/json",
                        "max_output_tokens": 8192,
                        "temperature": 0.3,
                    },
                },
            )
        if resp.status_code != 200:
            log.warning("Gemini chat HTTP %d: %s", resp.status_code, resp.text[:400])
            return None
        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        text = re.sub(r"```json|```", "", text).strip()
        data = json.loads(text)
        # Ensure required keys exist
        data.setdefault("products", [])
        data.setdefault("edits", [])
        data.setdefault("product_ids", [])
        return data
    except Exception as e:
        log.warning("Gemini chat error: %s", e)
        return None


async def _groq_chat(message: str, settings: dict) -> Optional[dict]:
    api_key = get_config("GROQ_KEY", settings.get("groq_key", ""))
    if not api_key:
        return None

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [
                        {"role": "system", "content": _SYSTEM},
                        {"role": "user", "content": message},
                    ],
                    "max_tokens": 4096,
                    "temperature": 0.3,
                    "response_format": {"type": "json_object"},
                },
            )
        if resp.status_code != 200:
            log.warning("Groq chat %d: %s", resp.status_code, resp.text[:200])
            return None
        text = resp.json()["choices"][0]["message"]["content"]
        text = re.sub(r"```json|```", "", text).strip()
        data = json.loads(text)
        data.setdefault("products", [])
        data.setdefault("edits", [])
        data.setdefault("product_ids", [])
        return data
    except Exception as e:
        log.warning("Groq chat error: %s", e)
        return None
async def test_connection(provider: str, key: Optional[str] = None, settings: Optional[dict] = None) -> dict:
    """Test connectivity to an AI provider."""
    settings = settings or {}
    test_settings = settings.copy()
    if key:
        k_field = "gemini_key" if provider == "gemini" else "groq_key"
        test_settings[k_field] = key

    import time
    start = time.time()
    try:
        if provider == "gemini":
            res = await _gemini_chat("Say 'ok'", test_settings)
        else:
            res = await _groq_chat("Say 'ok'", test_settings)
        
        latency = int((time.time() - start) * 1000)
        if res:
            return {"ok": True, "provider": provider, "latency_ms": latency}
        return {"ok": False, "error": "Provider returned empty response"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
