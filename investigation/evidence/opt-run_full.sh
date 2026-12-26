#!/bin/bash
set -e
export NIFT_BIN=/root/bin/nift
mkdir -p /data/tmp
if [ ! -s /data/full-duplicate-skip.json ]; then
  /usr/bin/time -v python3 /data/projects/opt-agent/scripts/find_duplicates.py --raw /data/raw/metadata/edan --out /data/full-duplicate-skip.json --workers 6 --tmp /data/tmp > /root/full-dups.log 2>/root/full-dups.time
fi
echo DUPS_DONE
for m in agent faithful; do
  name=opt-$m-full
  rm -rf /data/projects/$name
  mkdir -p /data/projects/$name/public/assets /data/projects/$name/generated /data/projects/$name/.nift
  cp -r /data/projects/opt-$m/scripts /data/projects/$name/scripts
  cp -r /data/projects/opt-$m/templates /data/projects/$name/templates
  cp -r /data/projects/opt-$m/public/assets/. /data/projects/$name/public/assets/
  cp /data/full-duplicate-skip.json /data/projects/$name/generated/duplicate-skip.json
  cat > /data/projects/$name/.nift/config.json <<'CFG'
{"config":{"content-dir":"content/","content-ext":".html","output-dir":"public/","output-ext":".html","default-template":"templates/template.html","build-threads":-1,"incremental-mode":"modified","optional-content":true,"minify-exts":[]}}
CFG
  cd /data/projects/$name
  /usr/bin/time -v python3 scripts/prepare.py --raw /data/raw/metadata/edan --workers 6 > /root/full-prep-$m.log 2>/root/full-prep-$m.time
  echo PREP_$m done
  python3 scripts/build_search.py --workers 6 > /root/full-search-$m.log 2>/root/full-search-$m.time
  echo SEARCH_$m done
  /usr/bin/time -v /root/bin/nift build --all > /root/full-build-$m.log 2>/root/full-build-$m.time
  echo BUILD_$m done
done
echo FULL_DONE
