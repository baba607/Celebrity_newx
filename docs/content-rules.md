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

## 6. Evergreen-records fallback — jab koi khabar na bane

**Rule (पक्का):** agar kisi slot mein koi verified/factual news story
pass nahi karti, to slot khaali nahi chhodega aur filler/padding bhi
nahi banega — **evergreen records video** banega.

- **Bank:** `data/records.json` — 68 verified records (bollywood 33,
  cricket 13, olympic 5, football 5, indian 4, hockey 3, world 3,
  asian 2). Har record mein id, category (world / indian / asian /
  olympic / football / hockey / cricket / **bollywood**), Hindi title,
  who, what (exact numbers), when, where, source aur 2–3 line Hindi
  explanation hai. Sirf wahi record bank mein hai jo ek real source
  (ICC, Olympics.com, FIFA, Guinness, ESPNcricinfo, Wikipedia,
  Box Office India, Bollywood Hungama, Sacnilk...) se verify hua ho —
  number, saal ya naam invent nahi karte. Verify na ho sake to record
  bank mein daalte hi nahi.
- **Bollywood records (category `bollywood`):** sabse zyada films
  (मिथुन चक्रवर्ती — 350+), sabse zyada hits (सलमान खान — 18 फिल्में
  ₹100 करोड़ क्लब में), sabse zyada flops (मिथुन — 180 फ्लॉप),
  lagatar hits (राजेश खन्ना — 15 सोलो हिट, 1969–71) aur lagatar flops
  (मिथुन — 33, 1998–2007), sabse hit hero-heroine jodi
  (धर्मेंद्र–हेमा मालिनी — 28 फिल्में, 15 जुबली हिट), sabse hit
  hero-director jodi (अमिताभ–मनमोहन देसाई — लगातार 6 सुपरहिट),
  sabse zyada hits wala director (मनमोहन देसाई — 20 में से 13
  ब्लॉकबस्टर), sabse zyada flops wala director (राम गोपाल वर्मा —
  26 फ्लॉप), sabse zyada Filmfare (दिलीप कुमार / शाहरुख खान — 8–8
  Best Actor; नूतन / काजोल — 5–5 Best Actress), pehli ₹100 करोड़
  फिल्म (गजनी, 2008), pehli ₹200 करोड़ (3 इडियट्स, 2009), pehli
  ₹300 करोड़ (पीके, 2015), pehli ₹500 करोड़ (धूम 3, 2013), sabse
  zyada kamane wali film (दंगल — ₹2,070 करोड़), sabse lambi theatre
  run (दिलवाले दुल्हनिया ले जाएंगे — मराठा मंदिर में 1,009 हफ्ते;
  शोले — मिनर्वा में 5 साल).
- **Director top lists (format `list`, category `bollywood`):**
  director ki top-5/top-10 blockbuster फिल्में — film ka naam, saal
  aur (verify ho sake to) collection ke saath. Abhi bank mein 9
  directors hain: राजकुमार हिरानी (top 5 — पीके ₹769.89 करोड़),
  संजय लीला भंसाली (top 10 — पद्मावत ₹545.93 करोड़), यश चोपड़ा
  (top 5), करण जौहर (top 5 — हर फिल्म ₹100 करोड़ क्लब में),
  रोहित शेट्टी (top 10 — 10 फिल्में ₹100 करोड़ क्लब में),
  एस. एस. राजामौली (top 5 — बाहुबली 2 ₹1,810 करोड़),
  मणि रत्नम (top 5), सिद्धार्थ आनंद (top 5 — पठान ₹1,055 करोड़),
  कबीर खान (top 5 — बजरंगी भाईजान ₹921.93 करोड़). Kisi director
  ki exact top-5/10 by collection verify na ho to wo director bank
  mein nahi aata. List wale record ki script mein list seedha
  padhi jaati hai — "{who} ने {what} किया है" wala template list
  par nahi lagta.
- **Smart agent (Agent 6):** `scripts/agents/evergreen_agent.py`
  - Kabhi ek hi record 30 din ke andar dobara nahi chunega
    (`output/evergreen_history.json` + `state.json` dono check karta
    hai).
  - Category rotate karta hai — ek hi category do slots lagatar nahi.
  - Slot ka trending bucket match kare to us category ko preference
    deta hai (jaise cricket_records bucket → cricket record;
    bollywood_records / box_office bucket → bollywood record).
  - Script sirf us record ke verified facts se banta hai —
    kya/kyu/kab/kahan/kisne, numbers ke saath — 600–1250 characters.
  - Bank khaali ho ya saare records 30 din mein use ho chuke hon to
    clear error deta hai, fake script kabhi nahi banata.
- **Wiring:** `scripts/run.py` mein — agar news pipeline zero usable
  drafts deta hai to evergreen agent chalega aur uski script se video
  banega, log mein `[run] no news video possible — evergreen record
  video: <id>` aayega. `scripts/agents/pipeline.py` mein ye fallback
  step document hai (`evergreen_fallback` field) — pipeline khud koi
  news story invent karke slot nahi bharta.

```bash
python3 -m scripts.agents.evergreen_agent --state state.json --out output/evergreen.json
```
