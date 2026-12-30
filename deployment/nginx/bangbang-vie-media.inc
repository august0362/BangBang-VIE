# Versioned pictures and sounds: nginx answers from its own disk copy, so match loading
# does not take CPU time from the running battles.
proxy_http_version 1.1;
proxy_set_header Connection "";
proxy_cache bb_vie_media;
proxy_cache_key $request_uri;
proxy_cache_valid 200 60d;
proxy_cache_bypass $bb_vie_skip_media_cache;
proxy_no_cache $bb_vie_skip_media_cache;
proxy_cache_lock on;
proxy_cache_use_stale error timeout updating http_502 http_503 http_504;
proxy_force_ranges on;
add_header X-Media-Cache $upstream_cache_status always;
