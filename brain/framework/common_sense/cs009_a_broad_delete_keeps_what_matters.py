"""CS009 - A broad delete keeps what matters.

Before a broad delete: is every file here saved somewhere else, checked, and none of it the only copy? List what goes, prove each copy elsewhere (a repository, a bucket, a backup) by size or hash, and delete only that list.
Why: A recursive delete is the one command that cannot be taken back.
One of the common-sense hooks; the engine is cs_core.py beside this file.
"""
HOOK = {'id': 'CS009',
 'area': 'data',
 'title': 'A broad delete keeps what matters',
 'ask': 'Before a broad delete: is every file here saved somewhere else, checked, and none of it the only copy?',
 'rule': 'List what goes, prove each copy elsewhere (a repository, a bucket, a backup) by size or hash, and delete '
         'only that list.',
 'why': 'A recursive delete is the one command that cannot be taken back.',
 'events': 'tool',
 'gate': ['rm ', 'remove-item', 'del ', 'rmdir', 'rmtree'],
 'cmd': '\\brm\\s+-[a-z]*r|remove-item\\b[^\\n]*-recurse|\\bdel\\s+/s|\\brmdir\\s+/s|shutil\\.rmtree',
 # a temp folder in the delete's own part of the command, or in the cd just before it (a /tmp/ elsewhere in a chained
 # command is no veto)
 'not': [r'(?:^|[;&|\n])[^;&|\n]*(?:(?:scratchpad|[\\/]tmp[\\/]|[\\/]temp[\\/]|__pycache__|node_modules|\.pytest_cache'
         r'|cs_selftest)[^;&|\n]*(?:\brm\s+-[a-z]*r|remove-item\b|\bdel\s+/s|\brmdir\s+/s|shutil\.rmtree)'
         r'|(?:\brm\s+-[a-z]*r|remove-item\b|\bdel\s+/s|\brmdir\s+/s|shutil\.rmtree)[^;&|\n]*(?:scratchpad|[\\/]tmp[\\/]'
         r'|[\\/]temp[\\/]|__pycache__|node_modules|\.pytest_cache|cs_selftest))'
         r'|\bcd\s+[^;&|\n]*(?:scratchpad|[\\/]tmp[\\/]|[\\/]temp[\\/])[^;&|\n]*(?:&&|;)\s*[^;&|\n]*'
         r'(?:\brm\s+-[a-z]*r|remove-item\b|\bdel\s+/s|\brmdir\s+/s|shutil\.rmtree)'],
 'need_tool': 3,
 'pri': 3,
 'fire': ['c:rm -rf /home/user/projects/archive/old_runs', 'c:Remove-Item -Recurse -Force D:\\data\\old_results'],
 'quiet': ['c:rm -f notes.txt', 'c:rm -rf /tmp/build_cache']}


if __name__ == "__main__":
    import cs_core
    cs_core.run(HOOK)
