cd /tmp/anat
for j in "dev.py rp" "dev.py dl" "dev.py iabp" "dev.py iabp0" "dev.py hm" "heart2.py lafa" "heart2.py tvad" "body.py va" "body.py vv" "heart2.py ra-va" "heart2.py ra-vv" "body.py rp-route" "body.py dl-route" "body.py iabp-route" "body.py hm-route" "body.py tvad-route" "body.py lafa-route"; do python3 -I $j hi 2>&1 | grep -E "RT|rror"; done; echo ALLDONE
