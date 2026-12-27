"""Fixed synthetic two-period scenario. Never calls a company API."""
import json
import random
from datetime import datetime, timedelta, timezone
from ingest import IST


def iso(ts):
    return ts.astimezone(timezone.utc).isoformat()


def generate():
    rng = random.Random(42)
    messages = []
    for i in range(14000):
        day = i // 500
        zone = rng.choice(("Kadikoy", "Besiktas", "Sisli"))
        # Hold zone selection constant in distribution. Only Kadikoy changes.
        changed = day >= 14 and zone == "Kadikoy"
        start = datetime(2026, 11, 1, tzinfo=IST) + timedelta(
            days=day, seconds=rng.randrange(8*3600, 86400))
        minutes = {"Kadikoy": 18, "Besiktas": 17, "Sisli": 19}[zone]
        duration = max(240, round(rng.gauss(minutes + 4*changed, 4)*60))
        quote = (20 + 8*changed) * 60
        cancelled = rng.random() < .05
        end = start + timedelta(seconds=120 if cancelled else duration)
        lag = 7200 if rng.random() < .04 else 30
        row = dict(id=f"O{i:06}", revision=1, zone=zone, placed=iso(start),
                   closed=iso(end), received=iso(end+timedelta(seconds=lag)),
                   outcome="cancelled" if cancelled else "delivered", quoted_seconds=quote)
        if i % 50 == 0:
            # Stale cancellation later replaced by the authoritative version.
            messages.append(dict(row, outcome="cancelled", closed=iso(start),
                                 received=iso(start+timedelta(seconds=5))))
            row["revision"] = 2
        messages.append(row)
        if i % 20 == 0:
            messages.append(row.copy())
    messages += [dict(messages[0], quoted_seconds=-1) for _ in range(12)]
    rng.shuffle(messages)
    return b"".join((json.dumps(m, sort_keys=True)+"\n").encode() for m in messages)
