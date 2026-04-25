import json
import os
import requests
from bs4 import BeautifulSoup
import yt_dlp
import logging
import re
from collections import Counter
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse, urlunparse

from scraper import NewsScraper

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class MediaCollector:
    def __init__(self, download_base_dir="downloads"):
        self.download_base_dir = download_base_dir
        self.max_search_queries = 6
        self.max_search_results_per_query = 6
        self.max_platform_search_queries = 4
        self.max_platform_results_per_query = 3
        self.max_video_candidates = 12
        self.max_enriched_candidates = 6
        self.max_downloaded_search_videos = 3
        self.supported_video_hosts = (
            'youtube.com',
            'youtu.be',
            'tiktok.com',
            'instagram.com',
            'tv.naver.com',
            'video.naver.com',
            'vimeo.com',
            'dailymotion.com',
        )
        self.supported_video_extensions = ('.mp4', '.mov', '.m4v', '.webm', '.mkv')
        self.platform_search_specs = {
            'tiktok': {
                'site_query': 'site:tiktok.com',
                'relevance_floor': 0.44,
                'reason': 'TikTok 平台主动检索命中',
                'query_suffixes': ['news', 'performance', 'fancam'],
            },
            'instagram': {
                'site_query': 'site:instagram.com/reel OR site:instagram.com/p',
                'relevance_floor': 0.42,
                'reason': 'Instagram 平台主动检索命中',
                'query_suffixes': ['reel', 'performance', 'behind'],
            },
            'naver_tv': {
                'site_query': 'site:tv.naver.com',
                'relevance_floor': 0.46,
                'reason': 'Naver TV 平台主动检索命中',
                'query_suffixes': ['clip', 'news', 'stage'],
            },
        }
        self.platform_candidate_caps = {
            'youtube': 5,
            'tiktok': 3,
            'instagram': 3,
            'naver_tv': 3,
        }
        self.metadata_scraper = NewsScraper()
        self.metadata_cache = {}
        if not os.path.exists(download_base_dir):
            try:
                os.makedirs(download_base_dir, exist_ok=True)
            except OSError as e:
                logger.error(f"Failed to create download directory {download_base_dir}: {e}")

    def _sanitize_filename(self, filename):
        """Sanitizes the filename to be safe for file systems."""
        return re.sub(r'[\\/*?:"<>|]', "", filename).strip()[:100]  # Limit length

    def _get_news_folder(self, title):
        """Creates and returns a directory for a specific news item."""
        safe_title = self._sanitize_filename(title)
        folder_path = os.path.join(self.download_base_dir, safe_title)
        if not os.path.exists(folder_path):
            try:
                os.makedirs(folder_path, exist_ok=True)
            except OSError as e:
                logger.error(f"Failed to create folder {folder_path}: {e}")
        return folder_path

    def _build_asset_record(self, path, asset_type, role, **metadata):
        """Creates a small metadata record for a downloaded asset."""
        record = {
            'path': path,
            'type': asset_type,
            'role': role,
            'basename': os.path.basename(path) if path else '',
        }
        for key, value in metadata.items():
            if value is not None:
                record[key] = value
        return record

    def _normalize_text(self, text):
        return re.sub(r'\s+', ' ', (text or '')).strip()

    def _detect_platform(self, url):
        netloc = urlparse(url or '').netloc.lower()
        if 'youtube.com' in netloc or 'youtu.be' in netloc:
            return 'youtube'
        if 'tv.naver.com' in netloc:
            return 'naver_tv'
        if 'naver.com' in netloc:
            return 'naver'
        if 'tiktok.com' in netloc:
            return 'tiktok'
        if 'instagram.com' in netloc:
            return 'instagram'
        return netloc or 'unknown'

    def _is_supported_video_url(self, url):
        parsed = urlparse(url or '')
        if parsed.scheme not in ('http', 'https'):
            return False

        path = (parsed.path or '').lower()
        if path.endswith(self.supported_video_extensions):
            return True

        netloc = parsed.netloc.lower()
        if 'tiktok.com' in netloc:
            return (
                re.search(r'/@[^/]+/(video|photo)/', path) is not None
                or path.startswith('/t/')
            )
        if 'instagram.com' in netloc:
            return any(path.startswith(prefix) for prefix in ('/reel/', '/p/', '/tv/'))
        if 'naver.com' in netloc:
            return (
                'tv.naver.com' in netloc
                or 'video.naver.com' in netloc
                or '/embed/' in path
                or re.search(r'/v/\d+', path) is not None
            )
        return any(host in netloc for host in self.supported_video_hosts)

    def _canonicalize_video_url(self, url):
        if not url:
            return ''

        candidate = (url or '').strip()
        if candidate.startswith('//'):
            candidate = f'https:{candidate}'

        parsed = urlparse(candidate)
        if not parsed.scheme or not parsed.netloc:
            return candidate

        netloc = parsed.netloc.lower()
        path = parsed.path or ''

        if 'youtube.com' in netloc or 'youtu.be' in netloc:
            video_id = ''
            if 'youtu.be' in netloc:
                video_id = path.strip('/').split('/')[0]
            elif path == '/watch':
                video_id = parse_qs(parsed.query).get('v', [''])[0]
            elif path.startswith('/embed/'):
                video_id = path.split('/embed/', 1)[1].split('/')[0]
            elif path.startswith('/shorts/'):
                video_id = path.split('/shorts/', 1)[1].split('/')[0]

            if video_id:
                return f'https://www.youtube.com/watch?v={video_id}'

        if 'instagram.com' in netloc:
            for prefix in ('/reel/', '/p/', '/tv/'):
                if path.startswith(prefix):
                    media_id = path.split(prefix, 1)[1].strip('/').split('/')[0]
                    if media_id:
                        return f'https://www.instagram.com{prefix}{media_id}/'

        if 'tiktok.com' in netloc:
            if re.search(r'/@[^/]+/(video|photo)/', path):
                parts = [part for part in path.split('/') if part]
                if len(parts) >= 4:
                    return f'https://www.tiktok.com/@{parts[1]}/{parts[2]}/{parts[3]}'
            if path.startswith('/t/'):
                short_id = path.split('/t/', 1)[1].strip('/').split('/')[0]
                if short_id:
                    return f'https://www.tiktok.com/t/{short_id}'

        if 'tv.naver.com' in netloc and '/embed/' in path:
            clip_id = path.split('/embed/', 1)[1].strip('/').split('/')[0]
            if clip_id:
                return f'https://tv.naver.com/v/{clip_id}'

        filtered_query = []
        for key, values in parse_qs(parsed.query, keep_blank_values=True).items():
            if key.lower().startswith('utm_'):
                continue
            for value in values:
                filtered_query.append((key, value))

        return urlunparse((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.params,
            urlencode(filtered_query, doseq=True),
            '',
        ))

    def _keyword_weight(self, term):
        if not term:
            return 0
        if re.search(r'[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]', term):
            return 2.5
        return max(1.0, min(len(term) / 3.0, 3.5))

    def _infer_material_type(self, candidate):
        text = " ".join([
            candidate.get('title', ''),
            candidate.get('description', ''),
            candidate.get('uploader', ''),
        ]).lower()
        if any(keyword in text for keyword in ['teaser', 'trailer', 'preview']):
            return 'teaser'
        if any(keyword in text for keyword in ['fancam', 'focus cam']):
            return 'fancam'
        if any(keyword in text for keyword in ['performance', 'dance practice', 'stage', 'live clip']):
            return 'performance'
        if any(keyword in text for keyword in ['interview', 'press', 'media call', 'showcase']):
            return 'interview'
        if any(keyword in text for keyword in ['news', 'breaking', 'update', 'headline', 'dispatch']):
            return 'news_clip'
        if any(keyword in text for keyword in ['behind', 'behind the scenes', 'making']):
            return 'behind'
        if any(keyword in text for keyword in ['mv', 'music video']):
            return 'mv'
        return 'general_video'

    def _extract_visual_tags(self, candidate):
        text = " ".join([
            candidate.get('title', ''),
            candidate.get('description', ''),
            candidate.get('uploader', ''),
        ]).lower()
        tag_map = {
            'performance': ['performance', 'stage', 'dance practice', 'stage mix'],
            'news': ['news', 'update', 'breaking', 'headline'],
            'interview': ['interview', 'press', 'showcase', 'media'],
            'behind': ['behind', 'making', 'backstage'],
            'fancam': ['fancam', 'focus cam'],
            'vertical': ['shorts', 'reel', 'tiktok'],
            'official': ['official', 'entertainment', 'labels', 'music'],
        }
        tags = []
        for tag, keywords in tag_map.items():
            if any(keyword in text for keyword in keywords):
                tags.append(tag)
        return tags[:6]

    def _refresh_candidate_annotations(self, candidate):
        candidate['material_type'] = self._infer_material_type(candidate)
        candidate['visual_tags'] = self._extract_visual_tags(candidate)
        return candidate

    def _extract_search_terms(self, news_item):
        """Builds weighted search terms from title, summary, article text and analyzer hints."""
        weighted_terms = []

        def add_term(term, weight=1.0):
            cleaned = self._normalize_text(term)
            if not cleaned or len(cleaned) < 2:
                return
            lowered = cleaned.lower()
            if lowered in {
                'kpop', 'k-pop', 'idol', 'news', 'video', 'watch', 'update',
                'official', 'article', 'photo', 'photos', 'breaking'
            }:
                return
            weighted_terms.append((cleaned, weight))

        add_term(news_item.get('title'), 4.5)
        add_term(news_item.get('original_title'), 4.5)

        for keyword in news_item.get('matched_keywords', []) or []:
            add_term(keyword, 3.0)

        text_blob = " ".join([
            news_item.get('title', ''),
            news_item.get('original_title', ''),
            news_item.get('summary', ''),
            news_item.get('article_content', ''),
        ])

        for phrase in re.findall(r'\b[A-Z][A-Za-z0-9&\'.-]+(?:\s+[A-Z][A-Za-z0-9&\'.-]+){0,2}\b', text_blob):
            add_term(phrase, 2.4)

        stopwords = {
            'this', 'that', 'with', 'from', 'have', 'will', 'after', 'about', 'their',
            'there', 'while', 'into', 'just', 'they', 'been', 'more', 'than', 'when',
            'where', 'which', 'what', 'your', 'news', 'video', 'watch', 'official',
            'article', 'kpop', 'group', 'idol', 'star', 'show', 'says', 'over'
        }
        english_tokens = re.findall(r"[A-Za-z][A-Za-z0-9&'.-]{2,}", text_blob)
        token_counts = {}
        for token in english_tokens:
            lowered = token.lower()
            if lowered in stopwords:
                continue
            token_counts[lowered] = token_counts.get(lowered, 0) + 1

        for token, count in sorted(token_counts.items(), key=lambda item: (-item[1], -len(item[0]))):
            if count < 2:
                continue
            add_term(token, 1.8 + min(count * 0.2, 0.8))
            if len(weighted_terms) >= 20:
                break

        deduped = []
        seen = set()
        for term, weight in sorted(weighted_terms, key=lambda item: (-item[1], -len(item[0]))):
            normalized = term.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            deduped.append({
                'term': term,
                'weight': round(weight, 2)
            })
            if len(deduped) >= 12:
                break
        return deduped

    def _build_search_queries(self, news_item):
        terms = self._extract_search_terms(news_item)
        top_terms = [item['term'] for item in terms[:6]]
        title = self._normalize_text(news_item.get('title', ''))
        original_title = self._normalize_text(news_item.get('original_title', ''))
        source = self._normalize_text(news_item.get('source', ''))

        queries = []

        def add_query(value):
            value = self._normalize_text(value)
            if not value:
                return
            lowered = value.lower()
            if lowered not in [query.lower() for query in queries]:
                queries.append(value)

        add_query(original_title)
        add_query(title)

        if top_terms:
            add_query(" ".join(top_terms[:3]))
            add_query(f"{' '.join(top_terms[:2])} official")
            add_query(f"{' '.join(top_terms[:2])} performance")

        if source and top_terms:
            add_query(f"{top_terms[0]} {source}")

        return queries[:self.max_search_queries], terms

    def _build_platform_search_queries(self, news_item, search_terms):
        compact_terms = []
        seen_terms = set()
        stopwords = {
            'watch', 'video', 'official', 'news', 'update', 'drops', 'drop', 'performance',
            'mv', 'teaser', 'stage', 'clip', 'for', 'with', 'from', 'that', 'this'
        }

        def add_term(term):
            normalized = self._normalize_text(term)
            if not normalized:
                return
            word_count = len(normalized.split())
            lowered = normalized.lower()
            if word_count > 4 or lowered in seen_terms or lowered in stopwords:
                return
            seen_terms.add(lowered)
            compact_terms.append(normalized)

        for keyword in news_item.get('matched_keywords', []) or []:
            add_term(keyword)

        for term_info in search_terms:
            add_term(term_info.get('term', ''))

        title_blob = " ".join([
            news_item.get('title', ''),
            news_item.get('original_title', ''),
            news_item.get('summary', ''),
        ])
        for phrase in re.findall(r'\b[A-Z][A-Za-z0-9&\'.-]+(?:\s+[A-Z][A-Za-z0-9&\'.-]+){0,2}\b', title_blob):
            add_term(phrase)

        for token in re.findall(r"[A-Za-z][A-Za-z0-9&'.-]{2,}", title_blob):
            add_term(token)

        queries = []
        seen_queries = set()

        def add_query(value):
            normalized = self._normalize_text(value)
            lowered = normalized.lower()
            if not normalized or lowered in seen_queries:
                return
            seen_queries.add(lowered)
            queries.append(normalized)

        if compact_terms:
            add_query(compact_terms[0])
            add_query(f"{compact_terms[0]} performance")
        if len(compact_terms) >= 2:
            add_query(f"{compact_terms[0]} {compact_terms[1]}")
        if len(compact_terms) >= 3:
            add_query(f"{compact_terms[0]} {compact_terms[1]} {compact_terms[2]}")

        return queries[:self.max_platform_search_queries]

    def _score_video_candidate(self, candidate, search_terms):
        title = (candidate.get('title') or '').lower()
        description = (candidate.get('description') or '').lower()
        uploader = (candidate.get('uploader') or '').lower()
        text = " ".join([title, description, uploader])

        score = 0.0
        matched_terms = []
        for term_info in search_terms:
            term = term_info.get('term', '')
            lowered = term.lower()
            if not lowered:
                continue
            if lowered in text:
                weighted_score = 0.08 * min(term_info.get('weight', 1.0), 3.5)
                score += weighted_score
                matched_terms.append(term)

        duration_ms = candidate.get('duration_ms')
        if duration_ms:
            if 12000 <= duration_ms <= 180000:
                score += 0.16
            elif duration_ms <= 420000:
                score += 0.08
            elif duration_ms > 1200000:
                score -= 0.08

        official_signals = ['official', 'mv', 'teaser', 'performance', 'stage', 'fancam', 'clip', 'news']
        if any(signal in text for signal in official_signals):
            score += 0.08
        if any(signal in uploader for signal in ['official', 'entertainment', 'labels', 'music', 'tv']):
            score += 0.06

        title_words = set(re.findall(r"[a-z0-9&'.-]+", title))
        query_words = set()
        for term_info in search_terms[:5]:
            query_words.update(re.findall(r"[a-z0-9&'.-]+", term_info.get('term', '').lower()))
        overlap = len(title_words & query_words)
        if overlap:
            score += min(0.06 * overlap, 0.24)

        score = max(0.0, min(score, 0.98))
        if matched_terms:
            reason = f"命中关键词: {', '.join(matched_terms[:4])}"
        elif duration_ms:
            reason = "时长适合作为短视频素材"
        else:
            reason = "标题与新闻主题存在弱相关"
        return round(score, 3), matched_terms[:6], reason

    def _build_video_candidate(self, url, platform, discovery_source, title='', duration_ms=None,
                               thumbnail_url='', uploader='', description='', search_query='',
                               relevance_score=None, matched_terms=None, relevance_reason=''):
        candidate = {
            'id': self._sanitize_filename(f"{platform}_{discovery_source}_{title or url}")[:80] or platform,
            'platform': platform,
            'discovery_source': discovery_source,
            'title': self._normalize_text(title),
            'url': self._canonicalize_video_url(url),
            'thumbnail_url': thumbnail_url or '',
            'duration_ms': duration_ms,
            'matched_terms': matched_terms or [],
            'relevance_score': relevance_score if relevance_score is not None else 0.0,
            'relevance_reason': relevance_reason or '',
            'download_status': 'pending',
            'local_path': '',
            'asset_type': 'video',
            'search_query': search_query or '',
            'uploader': uploader or '',
            'description': self._normalize_text(description)[:240],
            'material_type': 'general_video',
            'visual_tags': [],
        }
        return self._refresh_candidate_annotations(candidate)

    def _append_candidate(self, candidates, seen_urls, url, discovery_source, search_terms,
                          title='', description='', thumbnail_url='', search_query='',
                          uploader='', relevance_floor=0.0, relevance_reason=''):
        canonical_url = self._canonicalize_video_url(url)
        if not canonical_url or not self._is_supported_video_url(canonical_url):
            return
        if canonical_url in seen_urls:
            return

        candidate = self._build_video_candidate(
            url=canonical_url,
            platform=self._detect_platform(canonical_url),
            discovery_source=discovery_source,
            title=title,
            thumbnail_url=thumbnail_url,
            uploader=uploader,
            description=description,
            search_query=search_query
        )
        score, matched_terms, score_reason = self._score_video_candidate(candidate, search_terms)
        candidate['relevance_score'] = max(round(relevance_floor, 3), score)
        candidate['matched_terms'] = matched_terms
        candidate['relevance_reason'] = relevance_reason or score_reason
        self._refresh_candidate_annotations(candidate)
        seen_urls.add(canonical_url)
        candidates.append(candidate)

    def _fetch_candidate_metadata(self, candidate):
        url = self._canonicalize_video_url(candidate.get('url'))
        if not url:
            return {}
        if url in self.metadata_cache:
            return dict(self.metadata_cache[url])

        metadata = {}
        platform = candidate.get('platform')
        try:
            if platform == 'youtube':
                ydl_opts = {
                    'quiet': True,
                    'no_warnings': True,
                    'skip_download': True,
                    'ignoreerrors': True,
                    'noplaylist': True,
                }
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                if info:
                    duration = info.get('duration')
                    metadata = {
                        'title': info.get('title', ''),
                        'description': info.get('description', ''),
                        'uploader': info.get('uploader', '') or info.get('channel', ''),
                        'thumbnail_url': info.get('thumbnail', ''),
                        'duration_ms': int(duration * 1000) if isinstance(duration, (int, float)) else None,
                    }
            else:
                meta = self.metadata_scraper.fetch_public_video_metadata(url, platform=platform)
                if meta.get('status') == 'success':
                    metadata = {
                        'title': meta.get('title', ''),
                        'description': meta.get('description', ''),
                        'uploader': meta.get('author', '') or meta.get('creator', ''),
                        'thumbnail_url': meta.get('thumbnail_url', ''),
                        'duration_ms': meta.get('duration_ms'),
                    }
        except Exception as e:
            logger.warning(f"Failed to enrich candidate metadata for {url}: {e}")

        self.metadata_cache[url] = dict(metadata)
        return metadata

    def _enrich_candidates(self, candidates, search_terms):
        for candidate in candidates[:self.max_enriched_candidates]:
            metadata = self._fetch_candidate_metadata(candidate)
            if metadata.get('title'):
                candidate['title'] = self._normalize_text(metadata['title'])
            if metadata.get('description'):
                candidate['description'] = self._normalize_text(metadata['description'])[:240]
            if metadata.get('uploader'):
                candidate['uploader'] = metadata['uploader']
            if metadata.get('thumbnail_url'):
                candidate['thumbnail_url'] = metadata['thumbnail_url']
            if metadata.get('duration_ms'):
                candidate['duration_ms'] = metadata['duration_ms']
            self._refresh_candidate_annotations(candidate)
            score, matched_terms, reason = self._score_video_candidate(candidate, search_terms)
            candidate['relevance_score'] = max(candidate.get('relevance_score', 0.0), score)
            if matched_terms:
                candidate['matched_terms'] = matched_terms
            if reason:
                candidate['relevance_reason'] = reason
        return candidates

    def _build_pool_summary(self, candidates):
        platform_counter = Counter()
        material_counter = Counter()
        downloaded_count = 0
        for candidate in candidates:
            platform_counter[candidate.get('platform') or 'unknown'] += 1
            material_counter[candidate.get('material_type') or 'general_video'] += 1
            if candidate.get('download_status') == 'downloaded':
                downloaded_count += 1
        return {
            'candidate_count': len(candidates),
            'downloaded_candidate_count': downloaded_count,
            'platform_distribution': dict(platform_counter),
            'material_type_distribution': dict(material_counter),
        }

    def _iter_video_objects(self, value):
        if isinstance(value, dict):
            if value.get('@type') == 'VideoObject':
                yield value
            for nested in value.values():
                yield from self._iter_video_objects(nested)
        elif isinstance(value, list):
            for item in value:
                yield from self._iter_video_objects(item)

    def _extract_search_result_url(self, href):
        if not href:
            return ''

        absolute_href = urljoin('https://duckduckgo.com', href)
        parsed = urlparse(absolute_href)
        if 'duckduckgo.com' in parsed.netloc and parsed.path.startswith('/l/'):
            redirected = parse_qs(parsed.query).get('uddg', [''])[0]
            if redirected:
                return unquote(redirected)
        return absolute_href

    def _matches_platform_search_spec(self, url, platform_key):
        parsed = urlparse(self._canonicalize_video_url(url))
        netloc = parsed.netloc.lower()
        path = (parsed.path or '').lower()

        if platform_key == 'tiktok':
            return 'tiktok.com' in netloc and (
                re.search(r'/@[^/]+/(video|photo)/', path) is not None
                or path.startswith('/t/')
            )
        if platform_key == 'instagram':
            return 'instagram.com' in netloc and any(path.startswith(prefix) for prefix in ('/reel/', '/p/', '/tv/'))
        if platform_key == 'naver_tv':
            return (
                'tv.naver.com' in netloc
                and ('/v/' in path or '/embed/' in path)
            )
        return False

    def _parse_search_engine_results(self, html, engine_name):
        soup = BeautifulSoup(html, 'lxml')
        results = []

        if engine_name == 'duckduckgo':
            for node in soup.select('.result'):
                link_tag = node.select_one('.result__a')
                if not link_tag:
                    continue
                results.append({
                    'url': self._extract_search_result_url(link_tag.get('href', '')),
                    'title': self._normalize_text(link_tag.get_text(" ", strip=True)),
                    'snippet': self._normalize_text(
                        node.select_one('.result__snippet').get_text(" ", strip=True)
                    ) if node.select_one('.result__snippet') else ''
                })
        elif engine_name == 'bing':
            for node in soup.select('li.b_algo'):
                link_tag = node.select_one('h2 a')
                if not link_tag:
                    continue
                snippet_tag = node.select_one('.b_caption p')
                results.append({
                    'url': link_tag.get('href', ''),
                    'title': self._normalize_text(link_tag.get_text(" ", strip=True)),
                    'snippet': self._normalize_text(
                        snippet_tag.get_text(" ", strip=True)
                    ) if snippet_tag else ''
                })

        return results

    def _search_platform_candidates(self, query, search_terms, platform_key):
        spec = self.platform_search_specs.get(platform_key)
        if not spec or not query:
            return []

        logger.info(f"Searching related videos on {platform_key} for query: {query}")
        candidates = []
        seen_urls = set()
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36',
            'Accept-Language': 'en-US,en;q=0.9',
        }
        query_variants = [query]
        for suffix in spec.get('query_suffixes', []):
            candidate_query = f"{query} {suffix}"
            if candidate_query.lower() not in [value.lower() for value in query_variants]:
                query_variants.append(candidate_query)
            if len(query_variants) >= 2:
                break
        search_engines = [
            ('bing', 'https://www.bing.com/search'),
            ('duckduckgo', 'https://html.duckduckgo.com/html/'),
        ]

        for query_variant in query_variants:
            search_query = f"{query_variant} {spec['site_query']}"
            for engine_name, url in search_engines:
                try:
                    response = requests.get(
                        url,
                        params={'q': search_query},
                        headers=headers,
                        timeout=5,
                        verify=False
                    )
                    response.raise_for_status()
                except Exception as e:
                    logger.warning(f"{platform_key} search failed on {engine_name} for '{query_variant}': {e}")
                    continue

                for result in self._parse_search_engine_results(response.text, engine_name):
                    candidate_url = result.get('url', '')
                    if not self._matches_platform_search_spec(candidate_url, platform_key):
                        continue

                    self._append_candidate(
                        candidates,
                        seen_urls,
                        candidate_url,
                        f'{platform_key}_search',
                        search_terms,
                        title=result.get('title', ''),
                        description=result.get('snippet', ''),
                        search_query=query_variant,
                        relevance_floor=spec.get('relevance_floor', 0.0),
                        relevance_reason=spec.get('reason', '')
                    )

                    if len(candidates) >= self.max_platform_results_per_query:
                        break

                if len(candidates) >= self.max_platform_results_per_query:
                    break
            if len(candidates) >= self.max_platform_results_per_query:
                break

        return candidates

    def _extract_article_video_candidates(self, article_url, news_item, search_terms):
        if not article_url:
            return []

        candidates = []
        seen_urls = set()
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36'
        }

        try:
            response = requests.get(article_url, headers=headers, timeout=10, verify=False)
            if response.status_code != 200:
                return []
        except Exception as e:
            logger.warning(f"Failed to inspect article for external video links: {article_url} ({e})")
            return []

        soup = BeautifulSoup(response.content, 'lxml')
        content_area = soup.select_one('article, .article_body, .entry-content, #dic_area, .news_end')
        if not content_area:
            content_area = soup

        for iframe in content_area.find_all('iframe', src=True):
            self._append_candidate(
                candidates,
                seen_urls,
                urljoin(article_url, iframe['src']),
                'article_iframe',
                search_terms,
                title=iframe.get('title') or news_item.get('title', ''),
                relevance_floor=0.74,
                relevance_reason='新闻正文发现嵌入视频播放器'
            )

        for video_tag in content_area.find_all(['video', 'source']):
            src = video_tag.get('src') or video_tag.get('data-src')
            if not src:
                continue
            self._append_candidate(
                candidates,
                seen_urls,
                urljoin(article_url, src),
                'article_video_tag',
                search_terms,
                title=news_item.get('title', ''),
                relevance_floor=0.7,
                relevance_reason='新闻正文包含原生视频资源'
            )

        for anchor in content_area.find_all('a', href=True):
            href = urljoin(article_url, anchor['href'])
            if not self._is_supported_video_url(href):
                continue
            self._append_candidate(
                candidates,
                seen_urls,
                href,
                'article_link',
                search_terms,
                title=anchor.get_text(" ", strip=True) or news_item.get('title', ''),
                relevance_floor=0.56,
                relevance_reason='新闻正文引用外部视频链接'
            )

        for meta in soup.find_all('meta'):
            key = (meta.get('property') or meta.get('name') or '').lower()
            content = meta.get('content')
            if key in {'og:video', 'og:video:url', 'og:video:secure_url', 'twitter:player:stream'} and content:
                self._append_candidate(
                    candidates,
                    seen_urls,
                    urljoin(article_url, content),
                    'article_meta_video',
                    search_terms,
                    title=news_item.get('title', ''),
                    thumbnail_url=meta.get('image', '') or news_item.get('image_url', ''),
                    relevance_floor=0.68,
                    relevance_reason='页面元数据声明了视频资源'
                )

        for script in soup.find_all('script', attrs={'type': 'application/ld+json'}):
            raw_json = (script.string or script.get_text() or '').strip()
            if not raw_json:
                continue
            try:
                payload = json.loads(raw_json)
            except Exception:
                continue

            for video_object in self._iter_video_objects(payload):
                for key in ('contentUrl', 'embedUrl', 'url'):
                    url = video_object.get(key)
                    if not url:
                        continue
                    self._append_candidate(
                        candidates,
                        seen_urls,
                        urljoin(article_url, url),
                        'article_structured_video',
                        search_terms,
                        title=video_object.get('name') or news_item.get('title', ''),
                        description=video_object.get('description', ''),
                        thumbnail_url=video_object.get('thumbnailUrl', ''),
                        relevance_floor=0.72,
                        relevance_reason='页面结构化数据声明了视频对象'
                    )

        return candidates

    def _search_youtube_candidates(self, query, search_terms):
        if not query:
            return []

        logger.info(f"Searching related videos on YouTube for query: {query}")
        candidates = []
        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'skip_download': True,
            'ignoreerrors': True,
            'noplaylist': True,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(
                    f"ytsearch{self.max_search_results_per_query}:{query}",
                    download=False
                )
        except Exception as e:
            logger.warning(f"YouTube search failed for '{query}': {e}")
            return []

        for entry in info.get('entries', []) or []:
            if not entry:
                continue
            candidate_url = entry.get('webpage_url') or entry.get('url')
            if candidate_url and candidate_url.startswith('/watch'):
                candidate_url = f"https://www.youtube.com{candidate_url}"
            if not candidate_url:
                continue

            duration = entry.get('duration')
            duration_ms = int(duration * 1000) if isinstance(duration, (int, float)) else None
            candidate = self._build_video_candidate(
                url=candidate_url,
                platform='youtube',
                discovery_source='youtube_search',
                title=entry.get('title', ''),
                duration_ms=duration_ms,
                thumbnail_url=entry.get('thumbnail', ''),
                uploader=entry.get('uploader', '') or entry.get('channel', ''),
                description=entry.get('description', ''),
                search_query=query
            )
            score, matched_terms, reason = self._score_video_candidate(candidate, search_terms)
            candidate['relevance_score'] = score
            candidate['matched_terms'] = matched_terms
            candidate['relevance_reason'] = reason
            candidates.append(candidate)

        return candidates

    def _discover_related_videos(self, news_item):
        queries, search_terms = self._build_search_queries(news_item)
        platform_queries_input = self._build_platform_search_queries(news_item, search_terms)
        candidates = []
        platform_queries = []

        direct_video_url = news_item.get('video_url')
        link = news_item.get('link') or ''
        if direct_video_url:
            candidates.append(
                self._build_video_candidate(
                    url=direct_video_url,
                    platform=self._detect_platform(direct_video_url),
                    discovery_source='embedded_video',
                    title=news_item.get('title', ''),
                    search_query='embedded',
                    relevance_score=0.99,
                    matched_terms=[item['term'] for item in search_terms[:4]],
                    relevance_reason='新闻页已内嵌视频素材'
                )
            )
        elif 'youtube.com' in (link or '') or 'youtu.be' in (link or ''):
            candidates.append(
                self._build_video_candidate(
                    url=link,
                    platform='youtube',
                    discovery_source='source_link',
                    title=news_item.get('title', ''),
                    search_query='source_link',
                    relevance_score=0.96,
                    matched_terms=[item['term'] for item in search_terms[:4]],
                    relevance_reason='新闻源链接本身即视频页面'
                )
            )

        article_candidates = self._extract_article_video_candidates(link, news_item, search_terms)
        if article_candidates:
            candidates.extend(article_candidates)

        for query in queries:
            candidates.extend(self._search_youtube_candidates(query, search_terms))

        for platform_key in self.platform_search_specs:
            for query in platform_queries_input:
                platform_queries.append({
                    'platform': platform_key,
                    'query': query
                })
                candidates.extend(self._search_platform_candidates(query, search_terms, platform_key))

        deduped = []
        seen_urls = set()
        platform_counts = {}
        ranked_candidates = sorted(candidates, key=lambda item: item.get('relevance_score', 0), reverse=True)
        self._enrich_candidates(ranked_candidates, search_terms)
        for candidate in sorted(ranked_candidates, key=lambda item: item.get('relevance_score', 0), reverse=True):
            normalized_url = (candidate.get('url') or '').strip().lower()
            if not normalized_url or normalized_url in seen_urls:
                continue
            platform = candidate.get('platform') or 'unknown'
            platform_cap = self.platform_candidate_caps.get(platform, 2)
            if platform_counts.get(platform, 0) >= platform_cap:
                continue
            seen_urls.add(normalized_url)
            deduped.append(candidate)
            platform_counts[platform] = platform_counts.get(platform, 0) + 1
            if len(deduped) >= self.max_video_candidates:
                break

        return {
            'queries': queries,
            'platform_queries': platform_queries,
            'keywords': search_terms,
            'selected_candidate_id': None,
            'search_strategy': {
                'article_video_discovery': True,
                'youtube_search_enabled': True,
                'platform_searches': list(self.platform_search_specs.keys()),
            },
            'pool_summary': self._build_pool_summary(deduped),
            'candidates': deduped
        }

    def download_images_from_article(self, article_url, folder_path):
        """Scrapes and downloads high-quality images from the article."""
        try:
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
            }
            response = requests.get(article_url, headers=headers, timeout=10, verify=False)
            if response.status_code != 200:
                logger.error(f"Failed to fetch article for images: {article_url}")
                return []

            soup = BeautifulSoup(response.content, 'lxml')
            
            # Target common content areas to avoid ads/sidebar images
            content_area = soup.select_one('article, .article_body, .entry-content, #dic_area, .news_end')
            if not content_area:
                content_area = soup  # Fallback to whole page

            img_tags = content_area.find_all('img')
            downloaded_files = []

            for i, img in enumerate(img_tags):
                img_url = img.get('src') or img.get('data-src')
                if not img_url:
                    continue

                # Handle relative URLs
                img_url = urljoin(article_url, img_url)

                # Skip small icons/tracking pixels based on keywords or rudimentary extension check
                if any(x in img_url.lower() for x in ['icon', 'logo', 'button', 'pixel', 'avatar']):
                    continue
                
                # Download
                try:
                    img_data = requests.get(img_url, headers=headers, timeout=5, verify=False).content
                    if len(img_data) < 10 * 1024: # Skip images smaller than 10KB
                        continue
                        
                    ext = os.path.splitext(urlparse(img_url).path)[1]
                    if not ext or ext.lower() not in ['.jpg', '.jpeg', '.png', '.webp']:
                        ext = '.jpg'
                        
                    filename = f"image_{i+1}{ext}"
                    filepath = os.path.join(folder_path, filename)
                    
                    with open(filepath, 'wb') as f:
                        f.write(img_data)
                    
                    downloaded_files.append(filepath)
                    logger.info(f"Downloaded image: {filename}")
                except Exception as e:
                    logger.warning(f"Failed to download image {img_url}: {e}")

            return downloaded_files
        except Exception as e:
            logger.error(f"Error scraping images from {article_url}: {e}")
            return []

    def download_video(self, video_url, folder_path, filename_prefix='video'):
        """Downloads video using yt-dlp."""
        video_url = self._canonicalize_video_url(video_url)
        if not video_url:
            return None
            
        try:
            ydl_opts = {
                'outtmpl': os.path.join(folder_path, f'{filename_prefix}.%(ext)s'),
                'format': 'bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',  # Limit to 1080p
                'noplaylist': True,
                'quiet': True,
                'no_warnings': True,
                'merge_output_format': 'mp4'
            }
            
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                logger.info(f"Downloading video from {video_url}...")
                ydl.download([video_url])
                
            # Find the downloaded file
            for file in os.listdir(folder_path):
                if file.startswith(filename_prefix) and file.lower().endswith(('.mp4', '.mkv', '.webm', '.mov')):
                    return os.path.join(folder_path, file)
            return None
        except Exception as e:
            logger.error(f"Error downloading video {video_url}: {e}")
            return None

    def process_news_item(self, news_item):
        """
        Orchestrates the media collection for a single news item.
        Returns a dictionary with paths to downloaded assets.
        """
        title = news_item.get('title', 'Untitled')
        link = news_item.get('link')
        video_url = self._canonicalize_video_url(news_item.get('video_url'))
        
        logger.info(f"Processing media for: {title}")
        
        folder_path = self._get_news_folder(title)
        
        assets = {
            'folder_path': folder_path,
            'images': [],
            'video': None,
            'asset_inventory': [],
            'cover_candidates': [],
            'video_search': {
                'queries': [],
                'keywords': [],
                'selected_candidate_id': None,
                'search_strategy': {},
                'pool_summary': {},
                'candidates': []
            }
        }

        related_videos = self._discover_related_videos(news_item)
        assets['video_search'] = related_videos

        # 1. Download direct/embedded primary video first when available
        if video_url:
            assets['video'] = self.download_video(video_url, folder_path, filename_prefix='video_primary')
        elif link and ('youtube.com' in link or 'youtu.be' in link):
             # If the main link is YouTube, treat it as video url
             assets['video'] = self.download_video(link, folder_path, filename_prefix='video_primary')

        if assets['video']:
            primary_source_url = video_url or self._canonicalize_video_url(link)
            assets['asset_inventory'].append(
                self._build_asset_record(
                    assets['video'],
                    'video',
                    'primary',
                    source='news_source',
                    platform=self._detect_platform(primary_source_url),
                    url=primary_source_url,
                    relevance_score=0.99,
                    relevance_reason='新闻源自带视频已下载'
                )
            )
            for candidate in assets['video_search']['candidates']:
                if candidate.get('url') == primary_source_url:
                    candidate['download_status'] = 'downloaded'
                    candidate['local_path'] = assets['video']
                    assets['video_search']['selected_candidate_id'] = candidate['id']
                    break

        downloaded_search_count = 0
        max_search_downloads = self.max_downloaded_search_videos if not assets['video'] else max(1, self.max_downloaded_search_videos - 1)
        for index, candidate in enumerate(assets['video_search']['candidates'], start=1):
            if candidate.get('download_status') == 'downloaded':
                continue
            if candidate.get('relevance_score', 0) < 0.18:
                continue
            if downloaded_search_count >= max_search_downloads:
                break

            filename_prefix = f"video_search_{index}"
            local_path = self.download_video(candidate.get('url'), folder_path, filename_prefix=filename_prefix)
            if not local_path:
                candidate['download_status'] = 'failed'
                continue

            downloaded_search_count += 1
            candidate['download_status'] = 'downloaded'
            candidate['local_path'] = local_path

            role = 'primary' if not assets['video'] else 'broll'
            if not assets['video']:
                assets['video'] = local_path
                assets['video_search']['selected_candidate_id'] = candidate['id']
            elif not assets['video_search']['selected_candidate_id']:
                assets['video_search']['selected_candidate_id'] = candidate['id']

            assets['asset_inventory'].append(
                self._build_asset_record(
                    local_path,
                    'video',
                    role,
                    source='external_search',
                    platform=candidate.get('platform'),
                    url=candidate.get('url'),
                    duration_ms=candidate.get('duration_ms'),
                    relevance_score=candidate.get('relevance_score'),
                    relevance_reason=candidate.get('relevance_reason'),
                    search_query=candidate.get('search_query'),
                    title=candidate.get('title'),
                    material_type=candidate.get('material_type'),
                )
            )
        
        # 2. Download Images from Article
        # Only if it's not a YouTube link (YouTube usually just has a thumbnail)
        if 'youtube.com' not in link and 'youtu.be' not in link:
            assets['images'] = self.download_images_from_article(link, folder_path)
        else:
            # Download max res thumbnail for YouTube
            if news_item.get('image_url'):
                try:
                    img_data = requests.get(news_item['image_url'], verify=False).content
                    filepath = os.path.join(folder_path, "thumbnail.jpg")
                    with open(filepath, 'wb') as f:
                        f.write(img_data)
                    assets['images'].append(filepath)
                    assets['asset_inventory'].append(
                        self._build_asset_record(filepath, 'image', 'broll')
                    )
                    if len(assets['cover_candidates']) < 3:
                        assets['cover_candidates'].append(filepath)
                except:
                    pass

        for image_path in assets['images']:
            if image_path not in [record['path'] for record in assets['asset_inventory']]:
                assets['asset_inventory'].append(
                    self._build_asset_record(image_path, 'image', 'broll', source='article_image')
                )

        if assets['images'] and not assets['cover_candidates']:
            assets['cover_candidates'] = assets['images'][:3]

        assets['video_search']['pool_summary'] = self._build_pool_summary(assets['video_search']['candidates'])

        return assets

if __name__ == "__main__":
    # Test run
    collector = MediaCollector()
    test_item = {
        'title': 'Test Download',
        'link': 'https://www.soompi.com/article/1647895wpp/watch-babymonster-drops-performance-video-for-like-that',
        'video_url': None
    }
    # collector.process_news_item(test_item)
