"""Bounded public HTTP collection, robots checks, feed/HTML parsing and discovery."""
import hashlib
import ipaddress
import os
import re
import socket
import subprocess
import sys
import json
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit, urljoin, parse_qsl, urlencode
from urllib.robotparser import RobotFileParser
import httpx
import feedparser
from bs4 import BeautifulSoup
from ddgs import DDGS
from . import config

class FetchError(ValueError):
    pass

_robots = {}
_last = {}
_cooldown = {}
_lock = threading.Lock()

def canonical(url):
    p = urlsplit(url.strip())
    if p.scheme.lower() not in ('http', 'https') or not p.hostname or p.username or p.password:
        raise FetchError('Use a public HTTP or HTTPS URL without credentials')
    if p.port not in (None, 80, 443):
        raise FetchError('Only standard web ports are allowed')
    host = p.hostname.lower().rstrip('.')
    if ':' in host:
        host = '[' + host + ']'
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
         if not k.lower().startswith('utm_') and k.lower() not in ('fbclid', 'gclid')]
    return urlunsplit((p.scheme.lower(), host, p.path or '/', urlencode(sorted(q)), ''))

def public_url(url):
    url = canonical(url)
    host = urlsplit(url).hostname
    if host in ('localhost',) or host.endswith(('.local', '.internal')):
        raise FetchError('Private network addresses are not allowed')
    try:
        literal = ipaddress.ip_address(host)
        if not literal.is_global:
            raise FetchError('Private or reserved IP addresses are not allowed')
    except ValueError as exc:
        if isinstance(exc, FetchError):
            raise
    try:
        addresses = socket.getaddrinfo(host, None)
    except OSError as exc:
        if config.TRUSTED_EGRESS_PROXY and (os.getenv('HTTPS_PROXY') or os.getenv('https_proxy')):
            return url
        raise FetchError('DNS lookup failed') from exc
    if not addresses or any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):
        raise FetchError('Private or reserved IP addresses are not allowed')
    return url

def paced(host, delay=1.5):
    with _lock:
        wait = max(0, _last.get(host, 0) + delay - time.monotonic())
        _last[host] = time.monotonic() + wait
    if wait:
        time.sleep(wait)

def _get(url, delay=1.5):
    public_url(url)
    host = urlsplit(url).netloc
    remaining = _cooldown.get(host, 0) - time.monotonic()
    if remaining > 0:
        raise FetchError(f'Rate-limit cooldown active for {round(remaining)} seconds')
    paced(host, delay)
    with httpx.Client(timeout=config.TIMEOUT, follow_redirects=False,
                      headers={'User-Agent': config.USER_AGENT, 'Accept': 'text/html, application/rss+xml, application/atom+xml, application/xml, text/plain'},
                      trust_env=True) as client:
        with client.stream('GET', url) as r:
            if r.status_code == 429:
                retry = r.headers.get('retry-after', '3600')
                try:
                    seconds = max(60, int(retry))
                except ValueError:
                    from email.utils import parsedate_to_datetime
                    try:
                        seconds = max(60, (parsedate_to_datetime(retry) - datetime.now(timezone.utc)).total_seconds())
                    except (ValueError, TypeError):
                        seconds = 3600
                _cooldown[host] = time.monotonic() + seconds
            chunks = []
            total = 0
            for chunk in r.iter_bytes():
                total += len(chunk)
                if total > config.MAX_BYTES:
                    raise FetchError('Response exceeds 2 MB collection limit')
                chunks.append(chunk)
            return r.status_code, dict(r.headers), b''.join(chunks)

def robot_policy(url):
    p = urlsplit(url)
    origin = f'{p.scheme}://{p.netloc}'
    if origin in _robots and time.monotonic() - _robots[origin][0] < 3600:
        return _robots[origin][1:]
    robot_url = origin + '/robots.txt'
    # Follow robots redirects only after validating each destination. Never recurse.
    for _ in range(5):
        status, headers, body = _get(robot_url)
        if status in (301, 302, 303, 307, 308):
            robot_url = public_url(urljoin(robot_url, headers.get('location', '')))
            continue
        break
    parser = RobotFileParser()
    if status in (404, 410):
        parser.parse(['User-agent: *', 'Allow: /'])
    elif status == 200:
        parser.parse(body.decode('utf-8', errors='replace').splitlines())
    else:
        raise FetchError(f'Cannot establish robots permission (HTTP {status}); collection paused')
    delay = max(1.5, parser.crawl_delay(config.USER_AGENT) or parser.crawl_delay('*') or 0)
    rate = parser.request_rate(config.USER_AGENT) or parser.request_rate('*')
    if rate and rate.requests:
        delay = max(delay, rate.seconds / rate.requests)
    if delay > 60:
        raise FetchError('Site requests a long crawl delay; use a permitted feed or manual export')
    _robots[origin] = (time.monotonic(), parser, delay)
    return parser, delay

def fetch(url):
    url = public_url(url)
    for _ in range(6):
        parser, delay = robot_policy(url)
        if not parser.can_fetch(config.USER_AGENT, url):
            raise FetchError('Disallowed by robots.txt')
        status, headers, body = _get(url, delay)
        if status in (301, 302, 303, 307, 308):
            url = public_url(urljoin(url, headers.get('location', '')))
            continue
        if status != 200:
            raise FetchError(f'HTTP {status}; no bypass attempted')
        ctype = headers.get('content-type', '').lower()
        if ctype and not any(t in ctype for t in ('html', 'xml', 'text', 'json')):
            raise FetchError('Not a supported public web page or feed')
        text = body.decode('utf-8', errors='replace')
        return {'url': url, 'text': text, 'headers': headers}
    raise FetchError('Too many redirects')

def short(text, words=24):
    return ' '.join(text.split()[:words])

def clean(text):
    return re.sub(r'\s+', ' ', BeautifulSoup(text or '', 'html.parser').get_text(' ', strip=True)).strip()

def content_hash(text):
    return hashlib.sha256(re.sub(r'\s+', ' ', text).strip().encode()).hexdigest()

def date_iso(value):
    if not value:
        return None
    try:
        from email.utils import parsedate_to_datetime
        try:
            dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            dt = parsedate_to_datetime(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        # Future publication dates are not trusted as observed developments.
        if dt > datetime.now(timezone.utc):
            return None
        return dt.astimezone(timezone.utc).isoformat(timespec='seconds')
    except (ValueError, TypeError, OverflowError):
        return None

def parse_document(doc):
    text, url = doc['text'], doc['url']
    feed = feedparser.parse(text)
    if feed.entries:
        records = []
        for entry in feed.entries[:config.MAX_ITEMS]:
            link = entry.get('link')
            if not link:
                continue
            try:
                link = canonical(urljoin(url, link))
            except ValueError:
                continue
            body = clean(entry.get('summary', '') or entry.get('description', ''))
            title = clean(entry.get('title', 'Untitled feed item'))
            if not body:
                body = title
            records.append({'title': title[:300], 'url': link, 'text': body[:16000],
                            'published_at': date_iso(entry.get('published') or entry.get('updated')),
                            'evidence_kind': 'feed_excerpt'})
        return {'title': feed.feed.get('title', url), 'records': records, 'links': [], 'feeds': []}
    soup = BeautifulSoup(text, 'html.parser')
    # A page opting out of snippets is left alone.
    for meta in soup.find_all('meta', attrs={'name': re.compile('^(robots|SignalStackResearch)$', re.I)}):
        if 'nosnippet' in meta.get('content', '').lower():
            raise FetchError('Page requests nosnippet; evidence extraction skipped')
    title = soup.title.get_text(' ', strip=True) if soup.title else urlsplit(url).netloc
    links = []
    for a in soup.select('a[href]'):
        try:
            u = canonical(urljoin(url, a['href']))
            label = a.get_text(' ', strip=True)
            if label and u != canonical(url):
                links.append({'url': u, 'title': label[:180]})
        except ValueError:
            pass
    feeds = []
    for link in soup.select('link[rel="alternate"]'):
        if any(x in link.get('type', '') for x in ('rss', 'atom')) and link.get('href'):
            feeds.append(urljoin(url, link['href']))
    published = None
    for attr, val in [('property', 'article:published_time'), ('name', 'date'), ('itemprop', 'datePublished')]:
        meta = soup.find('meta', attrs={attr: val})
        if meta:
            published = date_iso(meta.get('content'))
            break
    if not published and soup.find('time', datetime=True):
        published = date_iso(soup.find('time', datetime=True)['datetime'])
    description = soup.find('meta', attrs={'name': 'description'})
    description = description.get('content', '') if description else ''
    for tag in soup.select('script, style, nav, footer, header, form, noscript, svg, aside'):
        tag.decompose()
    main = soup.find('main') or soup.find('article') or soup.body or soup
    body = main.get_text(' ', strip=True)
    if len(body) < 100:
        raise FetchError('No substantial readable content; may require JavaScript or authentication')
    lower = (title + ' ' + body[:700]).lower()
    if any(x in lower for x in ('just a moment...', 'verify you are human', 'access denied', 'enable javascript and cookies to continue')):
        raise FetchError('Access protection encountered; no bypass attempted')
    return {'title': title[:300], 'description': description, 'links': links[:200], 'feeds': feeds,
            'records': [{'title': title[:300], 'url': url, 'text': body[:20000],
                         'published_at': published, 'evidence_kind': 'page_excerpt'}]}

def search(query, limit=8):
    """Free metasearch; metadata is discovery only, never a collected development."""
    try:
        # Providers occasionally ignore socket timeouts. Isolate search in a child
        # process so a stalled free engine cannot freeze the entire monitoring run.
        script = ('import json,sys; from ddgs import DDGS; '
                  'print(json.dumps(list(DDGS(timeout=8).text(sys.argv[1],max_results=int(sys.argv[2]),backend="bing"))))')
        result = subprocess.run([sys.executable, '-c', script, query, str(limit)],
                                capture_output=True, text=True, timeout=25, check=True)
        rows = json.loads(result.stdout)
        result = []
        for row in rows:
            try:
                result.append({'title': row.get('title', '')[:250],
                               'url': canonical(row.get('href') or row.get('url', '')),
                               'snippet': row.get('body', '')[:600], 'query': query})
            except ValueError:
                continue
        return result
    except Exception as exc:
        raise FetchError(f'Free search unavailable: {type(exc).__name__}; try again or add public URLs') from exc
