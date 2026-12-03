#!/bin/zsh
# snapshot_prune.sh <dir> [keep] - keep the newest <keep> (default 5) store snapshots in <dir>, remove the older ones.
# Retention set by the maker: the newest 5. Only exact brain.sqlite3.YYYY-MM-DD names count,
# sorted by name (the date), so a .tmp copy, a -shm/-wal side file or any other file is never chosen; the side files of
# a removed snapshot go with it. Prints one line per removed snapshot.
set -u
dir=${1:?usage: snapshot_prune.sh <dir> [keep]}
keep=${2:-5}
[[ $keep == <1-> ]] || { print -u2 "keep must be a positive integer"; exit 2; }
snaps=( $dir/brain.sqlite3.20[0-9][0-9]-[0-1][0-9]-[0-3][0-9](N.On) )   # plain files, newest name first
for old in ${snaps[$(( keep + 1 )),-1]}; do
  /bin/rm -f -- $old $old-shm $old-wal && print -r -- "removed $old"
done
exit 0
