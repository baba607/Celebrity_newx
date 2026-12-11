"""New-style sample builder (Anil, 2026-12-10) — ONE photo, headline on top,
detail below in pages (headline + max 8 lines per page), dark gradient so
text is always readable, no credit/source on screen, music 0.25.

Thin wrapper over scripts/newstyle_video.py: the approved Ronaldo 900
goals sample, with its exact sentences/headline/photo. The shared
builder does the rendering, TTS, encoding and verification.
Local-only sample builder. Does NOT push, does NOT post.
Usage: .venv/bin/python scripts/newstyle_sample.py [--photo PATH]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from newstyle_video import build_newstyle_video  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "output", "newstyle_work")
os.makedirs(WORK, exist_ok=True)

HEADLINE = "900 — क्रिस्टियानो रोनाल्डो ने ये कैसे कर दिखाया?"

# Each fact exactly once, no repeats, no source named, no filler.
SENTENCES = [
    "5 सितंबर 2024 की रात लिस्बन में क्रिस्टियानो रोनाल्डो ने इतिहास रच दिया।",
    "पुर्तगाल ने नेशंस लीग में क्रोएशिया को 2-1 से हराया, और रोनाल्डो ने 34वें मिनट में नूनो मेंडिस के क्रॉस पर अपना 900वां करियर गोल दागा।",
    "इसके साथ ही वे आधिकारिक मैचों में 900 गोल करने वाले दुनिया के पहले खिलाड़ी बन गए।",
    "यह उनका पुर्तगाल के लिए 131वां गोल था, और 39 साल की उम्र में उन्होंने घुटनों के बल बैठकर जश्न मनाया।",
    "900 गोलों में क्लब फुटबॉल के 769 गोल और देश के लिए 131 गोल शामिल हैं।",
    "रोनाल्डो बोले, 900 गोल किसी और मील के पत्थर जैसे लगते हैं, लेकिन सिर्फ मैं जानता हूं कि हर दिन मेहनत करके 900वें गोल तक पहुंचना कितना मुश्किल है।",
    "ऐसी ही बड़ी खबरों के लिए फॉलो करें Celebrity_newx।",
]


def main():
    photo = sys.argv[sys.argv.index("--photo") + 1] if "--photo" in sys.argv \
        else os.path.join("/tmp/cricket_check", "ronaldo1.jpg")
    assert os.path.exists(photo), f"photo missing: {photo}"
    out_mp4 = os.path.join(ROOT, "output", "newstyle_sample.mp4")
    # narrate_headline=False preserves the approved sample exactly:
    # the headline is shown on every page but not spoken.
    build_newstyle_video(SENTENCES, HEADLINE, photo, out_mp4, WORK,
                         narrate_headline=False)


if __name__ == "__main__":
    main()
