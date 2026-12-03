# -*- coding: utf-8 -*-
import datetime
import sys
sys.stdout.reconfigure(encoding='utf-8')

stamps = [1794065647, 1793961441, 1741271646, 1739031688, 1715594556, 1711464536]
print('timestamp -> datetime')
for s in stamps:
    d = datetime.datetime.fromtimestamp(s)
    print('  %s -> %s' % (s, d.strftime('%Y-%m-%d %H:%M')))

print()
now = datetime.datetime.now()
print('now:', now.strftime('%Y-%m-%d %H:%M'))
print()
oldest = min(stamps)
newest = max(stamps)
print('oldest:', datetime.datetime.fromtimestamp(oldest).strftime('%Y-%m-%d'))
print('newest:', datetime.datetime.fromtimestamp(newest).strftime('%Y-%m-%d'))
print('span days:', (newest - oldest) // 86400)
print()
print('=> default time range is "last 7/30 days", these videos span months/years,')
print('   so they get filtered out by the date range even after time format is fixed.')
