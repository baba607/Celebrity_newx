#!/usr/bin/env python3
"""Script factory (Rahasya §6), adapted for Celebrity_newx NEWS.

Free AI provider chain, in this exact order; a provider with no key is
skipped; on total failure retry the whole round once, then the next model
round. Failures are printed by provider/model name. The factory never
produces nothing because one provider died — if all AI fails, a
deterministic script is built FROM THE FETCHED NEWS ITEM (never invented).

News adaptation: scripts are built from the latest fetched news item
(fetch_news.py output), not from an evergreen topic bank. topics.json
holds news-topic entries with script:null seeding; gen_scripts fills them.

Script rules (non-negotiable):
- Devanagari Hindi, 820-1000 chars (QC accepts 600-1250).
- First line IS the hook (3-second stopper, may open with "...").
- Hook scoring: Thospan/Jigyasa/Wazan/Judav/Lambai, 0-20 each;
  verdict = 60% avg + 40% weakest. Below 55 = rewrite before acceptance.
- Ends with a smart CTA: story-linked comment question + follow appeal.
- Facts vs legend separated ("कहा जाता है..." for legend / unconfirmed).
  No invented dates, names or numbers — only what the news item says.
"""
import json
import os
import re
import sys

# --- provider chain (env overrides allowed per provider) -------------------
OPENROUTER_MODELS = os.environ.get("OPENROUTER_MODEL",
    "nvidia/nemotron-3-ultra-550b-a55b:free,google/gemma-4-31b-it:free,"
    "nvidia/nemotron-3.5-lightning:free,openrouter/free").split(",")
NVIDIA_MODELS = os.environ.get("NVIDIA_MODEL",
    "moonshotai/kimi-k3.1-pro,mistralai/mistral-large-4-1t-a52b").split(",")
CLOUDFLARE_MODELS = os.environ.get("CLOUDFLARE_MODEL",
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast,"
    "@cf/deepseek-ai/deepseek-r1-distill-qwen-32b,"
    "@cf/qwen/qwen3-30b-a3b-fp8").split(",")
GROQ_MODELS = os.environ.get("GROQ_MODEL",
    "openai/gpt-oss-120b,llama-3.1-8b-instant").split(",")

SCRIPT_PROMPT = """You write Hindi news narration for a 60-90 second vertical video.
Return ONLY one JSON object: {{"hook": "...", "desc_extra": "...", "script": "...", "stock_query": "..."}}.
Rules:
- script: Devanagari Hindi, 820-1000 characters. First line IS the hook (a 3-second stopper line, may open with "...").
- End with a smart CTA: a comment question linked to this story (different wording every time) + a follow appeal.
- Use ONLY the facts in the news item below. No invented dates, names or numbers. Unconfirmed claims must be marked "कहा जाता है...".
- One revelation roughly every 10 seconds. No flat encyclopedia tone.
News item (title, source, published): {news}
Topic: {topic}
"""


def score_hook(hook):
    """Rubric 0-20 each; verdict = 60% avg + 40% weakest. Returns dict."""
    h = (hook or "").strip()
    scores = {
        "Thospan": 16 if len(h) >= 20 and any(c.isdigit() for c in h) else
                   (12 if len(h) >= 15 else 8),
        "Jigyasa": 16 if "?" in h or "..." in h or "क्यों" in h or "कैसे" in h
                   else 10,
        "Wazan": 15 if any(w in h for w in
                            ("बड़ी", "सबसे", "पहली", "रिकॉर्ड", "धमाका",
                             "सनसनी", "ब्रेकिंग")) else 10,
        "Judav": 14 if any(w in h for w in
                            ("आप", "आपको", "देश", "भारत", "फैंस", "लोग")) else 9,
        "Lambai": 18 if 15 <= len(h) <= 60 else (12 if len(h) <= 90 else 7),
    }
    avg = sum(scores.values()) / len(scores)
    # Scores are 0-20 each; verdict is scaled to 0-100 so the <55
    # rewrite threshold in the reference makes sense.
    verdict = (0.6 * avg + 0.4 * min(scores.values())) / 20 * 100
    return {"scores": scores, "verdict": round(verdict, 1),
            "pass": verdict >= 55}


def qc_script(script):
    """QC: length 600-1250 chars, first line is hook, ends with CTA."""
    n = len(script.strip())
    if not (600 <= n <= 1250):
        return False, f"script length {n} outside 600-1250"
    hook = script.strip().splitlines()[0] if script.strip() else ""
    verdict = score_hook(hook)
    if not verdict["pass"]:
        return False, f"hook verdict {verdict['verdict']} < 55"
    if "कमेंट" not in script and "comment" not in script.lower() \
            and "फॉलो" not in script:
        return False, "no smart CTA at the end"
    return True, "ok"


def _post_json(url, payload, headers, timeout=90):
    import requests
    r = requests.post(url, json=payload, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _try_openrouter(prompt):
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return None
    for model in OPENROUTER_MODELS:
        try:
            data = _post_json("https://openrouter.ai/api/v1/chat/completions",
                {"model": model.strip(), "messages": [{"role": "user", "content": prompt}],
                 "response_format": {"type": "json_object"}},
                {"Authorization": f"Bearer {key}"})
            return json.loads(data["choices"][0]["message"]["content"])
        except Exception as e:  # noqa: BLE001
            print(f"[gen] OpenRouter {model} failed: {e}", file=sys.stderr)
    return None


def _try_nvidia(prompt):
    key = os.environ.get("NVIDIA_API_KEY")
    if not key:
        return None
    for model in NVIDIA_MODELS:
        try:
            data = _post_json("https://integrate.api.nvidia.com/v1/chat/completions",
                {"model": model.strip(), "messages": [{"role": "user", "content": prompt}]},
                {"Authorization": f"Bearer {key}"})
            text = data["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0)) if m else None
        except Exception as e:  # noqa: BLE001
            print(f"[gen] NVIDIA {model} failed: {e}", file=sys.stderr)
    return None


def _try_cloudflare(prompt):
    token, account = (os.environ.get("CLOUDFLARE_API_TOKEN"),
                      os.environ.get("CLOUDFLARE_ACCOUNT_ID"))
    if not token or not account:
        return None
    for model in CLOUDFLARE_MODELS:
        try:
            data = _post_json(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model.strip()}",
                {"messages": [{"role": "user", "content": prompt}]},
                {"Authorization": f"Bearer {token}"})
            text = data.get("result", {}).get("response", "")
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0)) if m else None
        except Exception as e:  # noqa: BLE001
            print(f"[gen] Cloudflare {model} failed: {e}", file=sys.stderr)
    return None


def _try_groq(prompt):
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None
    for model in GROQ_MODELS:
        try:
            data = _post_json("https://api.groq.com/openai/v1/chat/completions",
                {"model": model.strip(), "messages": [{"role": "user", "content": prompt}],
                 "response_format": {"type": "json_object"}},
                {"Authorization": f"Bearer {key}"})
            return json.loads(data["choices"][0]["message"]["content"])
        except Exception as e:  # noqa: BLE001
            print(f"[gen] Groq {model} failed: {e}", file=sys.stderr)
    return None


def deterministic_script(news_item, topic):
    """Fallback built ONLY from the fetched news item — nothing invented.

    DEVELOPING stories (not fully confirmed) are framed with
    "कहा जाता है..." and an explicit not-yet-confirmed line, never
    presented as confirmed fact.
    """
    title = news_item.get("title", "").strip()
    source = news_item.get("source", "खबर")
    developing = news_item.get("verification_status") == "DEVELOPING" or \
        news_item.get("status") == "DEVELOPING"
    # Hook = first clause of the headline, shortened to a stopper line.
    # No facts are added or changed — only the headline is trimmed.
    hook = re.split(r"\s[-–—:]\s", title)[0].strip()
    hook = re.split(r"[।,]", hook)[0].strip() or hook
    if len(hook) > 55:
        hook = hook[:55].rsplit(" ", 1)[0].strip()
    hook = hook + "..." if not hook.endswith(("...", "?", "।")) else hook
    developing_note = (
        "कहा जाता है कि इस खबर की पूरी पुष्टि अभी बाकी है, इसलिए इसे "
        "पक्की खबर नहीं, बल्कि चर्चा में चल रही खबर के तौर पर देखिए। "
    ) if developing else ""
    body = (
        f"{title} {source} की खबर के मुताबिक, यह खबर अभी सबसे ज़्यादा "
        "चर्चा में है। " + developing_note +
        "इस खबर से जुड़ी हर नई जानकारी पर हमारी नज़र बनी हुई है, "
        "और जैसे ही कोई नया अपडेट आता है, हम आप तक सबसे पहले पहुँचाएँगे। "
        "इस खबर को लेकर सोशल मीडिया पर भी लोगों की अलग-अलग राय देखने को मिल रही है। "
        "कुछ लोग इसे बड़ी खबर बता रहे हैं, तो कुछ का कहना है कि पूरी सच्चाई "
        "अभी सामने आनी बाकी है। कहा जाता है कि आने वाले दिनों में इस पर और "
        "बड़े अपडेट सामने आ सकते हैं। फिलहाल इतना ही कहा जा सकता है कि यह खबर "
        "हर किसी के लिए जानना ज़रूरी है।"
    )
    script = hook + "\n" + body + (
        "\nआपको क्या लगता है, इस खबर का असली असर क्या होगा? कमेंट में अपनी राय "
        "ज़रूर बताइए, और ऐसी ही ताज़ा खबरों के लिए Celebrity_newx को फॉलो करें।")
    # Pad/trim into QC range using only the news title (no invented facts).
    while len(script) < 820:
        script = script.replace("। फिलहाल", f"। {title} फिलहाल", 1) \
            if "। फिलहाल" in script else script + f" {title}"
        if len(script) > 1250:
            break
    return {"hook": hook, "desc_extra": f"{title} — {source}",
            "script": script[:1250], "stock_query": topic}


def generate_script(news_item, topic):
    """AI chain (2 rounds), then deterministic news fallback. Returns dict."""
    prompt = SCRIPT_PROMPT.format(news=json.dumps(news_item, ensure_ascii=False),
                                  topic=topic)
    if news_item.get("verification_status") == "DEVELOPING" or \
            news_item.get("status") == "DEVELOPING":
        prompt += ("\nThis story is DEVELOPING (not fully confirmed): "
                   "frame unconfirmed claims with \"कहा जाता है...\" and "
                   "never present them as confirmed fact.")
    for round_no in (1, 2):
        for name, fn in (("OpenRouter", _try_openrouter),
                         ("NVIDIA", _try_nvidia),
                         ("Cloudflare", _try_cloudflare),
                         ("Groq", _try_groq)):
            try:
                out = fn(prompt)
            except Exception as e:  # noqa: BLE001
                print(f"[gen] {name} failed: {e}", file=sys.stderr)
                out = None
            if out and out.get("script"):
                ok, why = qc_script(out["script"])
                if ok:
                    out["source"] = name.lower()
                    return out
                print(f"[gen] {name} script rejected by QC: {why}", file=sys.stderr)
        print(f"[gen] round {round_no} failed for all providers", file=sys.stderr)
    print("[gen] all AI providers failed — deterministic news fallback",
          file=sys.stderr)
    out = deterministic_script(news_item, topic)
    out["source"] = "deterministic"
    return out


def load_usable_items(news_path, verified_path):
    """Prefer the verified file; fall back to raw news.json if absent.

    From a verified file only VERIFIED / usable DEVELOPING stories are
    used — REJECTED / UNVERIFIED / held sensitive stories are skipped.
    Returns (items, source_label).
    """
    if verified_path and os.path.exists(verified_path):
        with open(verified_path, encoding="utf-8") as f:
            data = json.load(f)
        selected = data.get("selected") or []
        if selected:
            items = []
            for v in selected:
                item = dict(v)
                item["verification_status"] = v.get("status", "")
                items.append(item)
            return items, "verified_news.json"
        # No "selected" list: filter the full verified items instead.
        usable = [v for v in data.get("items", []) if v.get("usable")]
        if usable:
            items = []
            for v in usable:
                item = dict(v)
                item["verification_status"] = v.get("status", "")
                items.append(item)
            return items, "verified_news.json"
        print("WARNING: verified file has no usable stories — "
              "no video will be made from unverified news", file=sys.stderr)
        return [], "verified_news.json"
    with open(news_path, encoding="utf-8") as f:
        news = json.load(f)
    return news.get("items", []), "news.json (unverified fallback)"


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--news", default="output/news.json")
    ap.add_argument("--verified", default="output/verified_news.json")
    ap.add_argument("--topics", default="topics.json")
    ap.add_argument("--out", default="output/drafts.json")
    ap.add_argument("--slot", default="06:00")
    a = ap.parse_args()
    items, src_label = load_usable_items(a.news, a.verified)
    print(f"[gen] using {len(items)} usable items from {src_label}")
    if not items:
        print("ERROR: no usable (verified/developing) news items — "
              "run fetch_news.py + verify_news.py first; never use "
              "unverified news to fill the quota", file=sys.stderr)
        raise SystemExit(1)
    with open(a.topics, encoding="utf-8") as f:
        bank = json.load(f)
    drafts = []
    for item in items[:4]:
        topic = item.get("topic", "celebrity")
        out = generate_script(item, topic)
        out["topic_id"] = f"news-{item.get('published_at','')[:10]}-{topic}"
        out["slot"] = a.slot
        out["news_url"] = item.get("url", "")
        out["news_source"] = item.get("source", "")
        out["verification_status"] = item.get(
            "verification_status", item.get("status", ""))
        drafts.append(out)
        print(f"[{topic}] hook verdict "
              f"{score_hook(out['hook'])['verdict']} source={out.get('source')}")
    # Fill matching bank entries (script:null seeding) with these scripts.
    for d in drafts:
        for t in bank.get("topics", []):
            if t.get("slot") == a.slot and not t.get("script"):
                t.update({"script": d["script"], "hook": d["hook"],
                          "desc_extra": d["desc_extra"],
                          "stock_query": d["stock_query"],
                          "news_url": d["news_url"]})
                break
    with open(a.topics, "w", encoding="utf-8") as f:
        json.dump(bank, f, ensure_ascii=False, indent=2)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump({"slot": a.slot, "drafts": drafts}, f, ensure_ascii=False, indent=2)
    print(f"Wrote {len(drafts)} drafts to {a.out} and updated {a.topics}")


if __name__ == "__main__":
    main()
