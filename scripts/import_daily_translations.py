"""Import reviewed ChatGPT packs without sending anything to a model API."""
import json
import argparse
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.storage import ROOT, Store
from backend.daily_translation import import_packs
from backend.cloudflare_translation import restore_completed

parser = argparse.ArgumentParser()
parser.add_argument('--report', type=Path)
parser.add_argument('--keep-going', action='store_true',
                    help='Collection: report an unusable pack as a warning, never hold back the news')
args = parser.parse_args()
store = Store(os.getenv('CULTURE_DESK_DB', ROOT / 'runtime/culture-desk.db'))
store.restore_public_snapshot(ROOT / 'data/live.json')
cloudflare = restore_completed(store)
report = import_packs(store)
report['imported'] = list(dict.fromkeys(report['imported'] + cloudflare['restored']))
report['recovered_cloudflare'] = cloudflare
print(json.dumps(report, ensure_ascii=False, indent=2))
if args.report: args.report.write_text(json.dumps(report, ensure_ascii=False))
for item in report['invalid']:
    print('::warning::Translation pack not imported: ' + item['file'] + ' ' + item['reason'])
if report['invalid'] and not args.keep_going:
    raise SystemExit(1)
