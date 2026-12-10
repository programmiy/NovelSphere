import sys
import os
import re

APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_ROOT not in sys.path:
    sys.path.insert(0, APP_ROOT)

from scripts.fetch_unreviewed import get_items

items, _ = get_items(limit=3000)

samples = []
for it in items:
    curr = it.get('translated', '')
    if "그どころか" in curr or "そろそろ" in curr or "確かに" in curr or "いわゆる" in curr or re.search(r'[っッー]', curr):
        samples.append(it)
        if len(samples) >= 15:
            break

for idx, s in enumerate(samples):
    print(f"[{idx+1}] ID:{s['id']}")
    print(f"  ORIG: {s['original']}")
    print(f"  CURR: {s['translated']}\n")
