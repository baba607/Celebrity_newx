"""Celebrity_newx multi-agent content pipeline (docs/content-rules.md).

Five agents, module by module, each with a JSON in/out contract:

  1. trend_agent    — what is trending today (evergreen buckets + fresh)
  2. research_agent — detail + facts for a trend item (never invents)
  3. verify_agent   — verify (wraps scripts/verify_news.py) + per-video SEO
  4. publish_agent  — publish a built video with that video's SEO metadata
  5. insights_agent — self-learning from state.json / insights.json

Orchestrated by pipeline.py (agents 1 -> 2 -> 3), called from
scripts/run.py before gen_scripts. All agents are stdlib (+ PyYAML)
only — free tier, no paid APIs.
"""
