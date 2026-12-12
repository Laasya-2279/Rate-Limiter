"""Lua scripts: one atomic Redis call per decision, mirroring the in-memory algorithms.

Each script gets KEYS[1] = the state key and ARGV = limit, window, cost, now. `now` is empty in
production, in which case the script reads Redis's own clock (TIME), so every app server shares one
time source. Tests pass an explicit `now` so they can use a fake clock.

Each script returns {allowed (1/0), remaining, retry_after, reset_after}. Redis truncates Lua numbers
to integers in replies, so the two durations are returned as strings.
"""

_PRELUDE = """
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local cost = tonumber(ARGV[3])
local now
if ARGV[4] == '' then
  local t = redis.call('TIME')
  now = tonumber(t[1]) + tonumber(t[2]) / 1000000
else
  now = tonumber(ARGV[4])
end
local EPS = 1e-9
local function f(x) return string.format('%.9f', x) end
"""

FIXED_WINDOW = _PRELUDE + """
local idx = math.floor(now / window)
local st = redis.call('HMGET', KEYS[1], 'idx', 'n')
local used = 0
if st[1] and tonumber(st[1]) == idx then
  used = tonumber(st[2])
end
local until_reset = (idx + 1) * window - now
if used + cost <= limit then
  used = used + cost
  redis.call('HSET', KEYS[1], 'idx', idx, 'n', used)
  redis.call('PEXPIRE', KEYS[1], math.ceil(until_reset * 1000) + 1000)
  return {1, limit - used, f(0), f(until_reset)}
end
return {0, math.max(limit - used, 0), f(until_reset), f(until_reset)}
"""

SLIDING_LOG = _PRELUDE + """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
local entries = redis.call('ZRANGE', KEYS[1], 0, -1, 'WITHSCORES')
local total = 0
local costs = {}
local scores = {}
for i = 1, #entries, 2 do
  local c = tonumber(string.match(entries[i], '^(%d+):'))
  total = total + c
  costs[#costs + 1] = c
  scores[#scores + 1] = tonumber(entries[i + 1])
end
local n = #costs
if total + cost <= limit then
  redis.call('ZADD', KEYS[1], now, cost .. ':' .. string.format('%.6f', now) .. ':' .. n)
  redis.call('PEXPIRE', KEYS[1], math.ceil(window * 1000) + 1000)
  return {1, limit - (total + cost), f(0), f(window)}
end
local needed = total + cost - limit
local freed = 0
local retry = 0
for i = 1, n do
  freed = freed + costs[i]
  if freed >= needed then
    retry = scores[i] + window - now
    break
  end
end
local reset = scores[n] + window - now
return {0, math.max(limit - total, 0), f(retry), f(reset)}
"""

SLIDING_COUNTER = _PRELUDE + """
local function retry_after(prev, cur, elapsed)
  local left = window - elapsed
  local slack = limit - cost - cur
  if slack >= 0 and prev > 0 then
    local t = math.max(0, window * (1 - slack / prev) - elapsed)
    if t <= left then
      return t
    end
  end
  if cur == 0 then
    return left
  end
  local slack2 = limit - cost
  return left + math.max(0, window * (1 - slack2 / cur))
end

local function reset_after(prev, cur, elapsed)
  if cur > 0 then
    return (window - elapsed) + window
  end
  if prev > 0 then
    return window - elapsed
  end
  return 0
end

local idx = math.floor(now / window)
local st = redis.call('HMGET', KEYS[1], 'idx', 'cur', 'prev')
local stored_idx = tonumber(st[1])
local cur = 0
local prev = 0
if stored_idx ~= nil then
  cur = tonumber(st[2])
  prev = tonumber(st[3])
  if stored_idx ~= idx then
    if stored_idx == idx - 1 then
      prev = cur
    else
      prev = 0
    end
    cur = 0
  end
end

local elapsed = now - idx * window
local estimate = prev * (1 - elapsed / window) + cur
if estimate + cost <= limit + EPS then
  cur = cur + cost
  redis.call('HSET', KEYS[1], 'idx', idx, 'cur', cur, 'prev', prev)
  redis.call('PEXPIRE', KEYS[1], math.ceil(2 * window * 1000) + 1000)
  local remaining = math.max(0, math.floor(limit - (estimate + cost) + EPS))
  return {1, remaining, f(0), f(reset_after(prev, cur, elapsed))}
end
local remaining = math.max(0, math.floor(limit - estimate + EPS))
return {0, remaining, f(retry_after(prev, cur, elapsed)), f(reset_after(prev, cur, elapsed))}
"""

TOKEN_BUCKET = _PRELUDE + """
local rate = limit / window
local st = redis.call('HMGET', KEYS[1], 'tokens', 'last')
local tokens = tonumber(st[1])
local last = tonumber(st[2])
if tokens == nil then
  tokens = limit
  last = now
end
tokens = math.min(limit, tokens + math.max(0, now - last) * rate)
local ttl = math.ceil(window * 1000) + 1000
if tokens + EPS >= cost then
  tokens = tokens - cost
  redis.call('HSET', KEYS[1], 'tokens', tokens, 'last', now)
  redis.call('PEXPIRE', KEYS[1], ttl)
  return {1, math.floor(tokens + EPS), f(0), f((limit - tokens) / rate)}
end
redis.call('HSET', KEYS[1], 'tokens', tokens, 'last', now)
redis.call('PEXPIRE', KEYS[1], ttl)
return {0, math.floor(tokens + EPS), f((cost - tokens) / rate), f((limit - tokens) / rate)}
"""

SCRIPTS = {
    "fixed_window": FIXED_WINDOW,
    "sliding_log": SLIDING_LOG,
    "sliding_counter": SLIDING_COUNTER,
    "token_bucket": TOKEN_BUCKET,
}
