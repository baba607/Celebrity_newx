# News Verification — Balanced Rule (Celebrity_newx)

> **Verify pehle, lekin verification akela video rok nahi sakta.**
> Video banna hi hai — bas fake / weak khabar se nahi banna hai.

## Kaise kaam karta hai

1. **Fetch** (`fetch_news.py`) — Google News RSS + BBC Hindi se latest
   Hindi news, slots 06:00 / 11:00 / 15:00 IST (ye timing nahi badli).
2. **Verify** (`scripts/verify_news.py`) — har story ki jaanch:
   duplicate hatana, source tier, corroboration, freshness, score.
3. **Script** (`gen_scripts.py`) — sirf usable stories se script;
   DEVELOPING wali khabar par "कहा जाता है..." framing.
4. **Video** — pehle jaisa hi: 1080×1920, Kokoro `hm_omega`, captions,
   music 0.25.

## Score (0–100)

| Component | Points | Kya dekhta hai |
|---|---|---|
| Verification | 35 | Source tier + kitni independent sources + original evidence |
| Trending | 25 | Kitni sites par same story (popularity — sachchai ka proof nahi) |
| Freshness | 15 | Kitni ghante purani hai |
| Audience interest | 15 | Topic weight (Bollywood / celebrity / cricket / Tollywood / Hollywood) |
| Video potential | 10 | Headline video ke layak hai ya nahi |

## Status

| Status | Matlab | Video? |
|---|---|---|
| VERIFIED (≥70) | ≥2 independent sources, ya 1 trusted source + original evidence | ✅ Haan |
| DEVELOPING (50–69) | Credible hai, poori pushti baki hai | ✅ Haan — "कहा जाता है..." ke saath |
| UNVERIFIED (<50) | Sirf viral post / anonymous claim / weak source | ❌ Nahi |
| REJECTED | Duplicate, >24h purani, fake/death-hoax pattern, ya sensitive topic bina strong evidence | ❌ Nahi |

## Sensitive topics — hard gate

मौत / निधन, तलाक, अफेयर, गिरफ्तारी, गंभीर बीमारी, legal आरोप —
in par **sirf VERIFIED** story ka video banega. DEVELOPING sensitive
story **held for review** hoti hai, fact ki tarah auto-publish nahi hoti.

## Agar 3 verified stories na milen?

**1 ya 2 video hi banao.** Quota poora karne ke liye UNVERIFIED /
REJECTED khabar kabhi use mat karo. Agar 0 usable story ho, to us
slot ka video nahi banega — aur log mein saaf likha hoga kyun.

## Source tiers

- **Trusted:** Variety, Hollywood Reporter, Deadline, People,
  Hindustan Times, Indian Express, BBC Hindi, Times of India, NDTV,
  News18, ANI, PTI (config `config/topics.yaml` → `verification:`).
- **Medium:** baaki established news sites.
- **Low:** unknown / social-only / aggregator jiska publisher naam
  hi nahi hai. Google News items mein `source` field use hota hai.

## Report

Har run ke baad `output/report.md` aur `output/report.json` bante hain:
date, research time, total collected, duplicates removed, verified /
developing / unverified / rejected counts, selected top stories
(score + status + reason), aur video production status.

## Yaad rakhne wali baatein

- Trending hona sachchai ka proof nahi hai — sirf popularity ka signal hai.
- Har story ke saath original article URL aur publication date save hoti hai.
- Fake AI photo ko real event ka visual mat banao.
- Purani khabar ko current batakar publish mat karo.
- Ek hi story ko multiple videos mein repeat mat karo, jab tak
  significant new development na ho.
- Source ka credit video description mein do.
