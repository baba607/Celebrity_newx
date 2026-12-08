# Celebrity_newx — Permanent Content Rules (पक्के नियम)

> Anil ke niyam, 2026-12-08. Ye hamesha yaad rakhne hain. Brand banne se
> pehle kachra nahi chalega — har video factual, har video ka apna SEO,
> aur system hamesha free / free-tier par.

## 1. Content mix — Evergreen + Trending

Har video do mein se ek (ya dono) hoti hai:

**Evergreen (lifetime — samay ke saath chalti rahe):**
- **Bollywood badi films:** kab release ho rahi hai, release date, trailer
- **Box office:** kis recent badi movie ka collection kitna hua (₹ करोड़),
  konsi **hit** rahi, konsi **flop** rahi
- **Cricket match:** **aaj** konsa match hai, **kal** konsa match hone wala
  hai, **kal ke match** mein kisne kitne run banaye, kisne kitne wicket liye
- **Cricket records:** bade-bade records — konsa record toota, konsa
  naya record bana
- **WWE:** aaj WWE mein **kiska return** hua, kon **kitni baar champion**
  bana, kon **kitne match jeeta / haara**, WWE ke bade **anokhe records**

**Trending:** jo aaj trend mein hai, us par video — trending ke hisab se
video banti hai, taaki video aur channel dono grow karein.

**Factual hona compulsory hai:** naam, date, number — sab khabar se.
Koi invented date / naam / number nahi. Jisme fact nahi, wo story skip.

## 2. SEO — har video ka apna

Keywords, tags, description **har video ke liye usi video ke topic +
trending terms se** bante hain. Ek hi tags/description set sab videos
par **kabhi nahi chipkana**. Sirf brand hashtag `#CelebrityNewx` fixed hai.

## 3. Free / free-tier only

Poora system free hai ya free tier par: RSS, stdlib, Kokoro (offline,
keyless), free AI provider chain (OpenRouter / NVIDIA / Cloudflare /
Groq — key hone par, nahi to deterministic factual fallback). Koi paid
API nahi. Jitni jugaad chahiye, lagao — lekin paid nahi.

## 4. Paanch AI agents — module by module

```
output/news.json (fetch_news.py)
        │
        ▼
┌──────────────────┐
│ 1. trend_agent   │  aaj kya trend mein hai? (evergreen buckets +
│                  │  freshness + source tier) → ranked trend list
└────────┬─────────┘
         ▼
┌──────────────────┐
│ 2. research_agent│  trend item ki detail: description + article
│                  │  body (10s timeout, paywall-safe) + facts
│                  │  (runs, wickets, ₹ करोड़, dates, champion
│                  │  counts) — kabhi invent nahi karta
└────────┬─────────┘
         ▼
┌──────────────────┐
│ 3. verify_agent  │  verify_news.py wrap (VERIFIED / DEVELOPING /
│                  │  UNVERIFIED / REJECTED, sensitive hard gate)
│                  │  + per-video SEO (title, description, tags
│                  │  10-15, keywords, hashtags) — usi story se
└────────┬─────────┘
         ▼
   gen_scripts → make_video → gen_meta (existing flow)
         │
         ▼
┌──────────────────┐
│ 4. publish_agent │  video + usi video ka SEO meta → YT / FB / IG
│                  │  (Threads/Telegram optional), per-platform result
└────────┬─────────┘
         ▼
┌──────────────────┐
│ 5. insights_agent│  state.json + insights.json padhta hai: kaunsa
│                  │  bucket / slot / hook chala? Best bucket/slot
│                  │  ki report likhta hai aur bucket weights ko
│                  │  bounds (5-20, ±2/run) mein adjust karta hai.
│                  │  Engagement data nahi hai to "no engagement
│                  │  data yet — weights unchanged" likhta hai,
│                  │  number invent nahi karta.
└──────────────────┘
```

Orchestrator: `scripts/agents/pipeline.py` (agents 1 → 2 → 3), jo
`scripts/run.py` se har slot se pehle chalta hai. Pipeline fail ho to
slot kabhi block nahi hota — purana fetch → verify → gen_scripts path
use hota hai.

Har agent standalone bhi chal sakta hai:

```bash
python3 -m scripts.agents.trend_agent    --news output/news.json --out output/trends.json
python3 -m scripts.agents.research_agent --input output/trends.json --out output/research.json
python3 -m scripts.agents.verify_agent   --input output/research.json --out output/verified_seo.json
python3 -m scripts.agents.publish_agent  --video output/video_1100.mp4 --meta output/meta.json --dry-run
python3 -m scripts.agents.insights_agent --state state.json --insights output/insights.json
python3 -m scripts.agents.pipeline       --news output/news.json --out output/pipeline.json
```

## 5. Buckets aur weights

`config/topics.yaml` mein `buckets:` + `bucket_weights:` dekho.
Insights agent weights ko engagement se adjust karta hai — kabhi zero
nahi karta, kabhi ek run mein ±2 se zyada nahi badalta.
