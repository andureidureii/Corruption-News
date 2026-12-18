# Corruption watch collector

Reads news RSS feeds, keeps corruption-related items, tags type, stage and place with plain rules,
and writes the files the map page reads.

## Run it
    python3 collect.py                      # reads feeds.json, needs internet access
    python3 collect.py --file tests/fixture-feed.xml   # offline test with invented headlines

Output (in data/):
- live-events.json   put this next to the map page as data/live-events.json
- review.json        items with no place found, or a place guess to check by hand

## Before using a feed
Check the outlet's robots.txt and terms of use, and ask permission before showing their headlines on a public site.
Set a real contact email in UA at the top of collect.py. Run a few times a day, not more often.

## Add an outlet
Add a line to feeds.json: {"name": "...", "tier": "National outlet" or "Regional outlet", "url": "...feed address..."}

## Known limits
- Place matching uses the headline and the feed summary only. Same-name towns (for example Santa Maria) go to review.json.
- Rules catch common wording. Missed or wrong tags are expected, so read review.json and spot-check.
- 'Articles scanned' counts every placed article in the feeds, used for the per-100-articles view.

## Run on a schedule (GitHub Actions, outline)
Run collect.py every 6 hours, commit data/live-events.json, and let the site host serve it.
