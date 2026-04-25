import requests
import xml.etree.ElementTree as ET
from datetime import datetime
import json
import os
import time
import urllib.parse
import urllib3
import ssl
from bs4 import BeautifulSoup
import logging
import re

try:
    import translators as ts
except Exception:
    ts = None

# Disable SSL warnings for MVP testing
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

class NewsScraper:
    def __init__(self):
        # Sources
        self.rss_urls = [
            'https://www.soompi.com/feed',
            'https://www.koreaboo.com/feed/',
            'https://www.reddit.com/r/kpop/new/.rss' # Reddit r/kpop (New)
        ]
        
        # YouTube Channels for Official MV/Teasers
        self.youtube_channels = {
            'HYBE LABELS': 'UC3IZK6nASmwGUeeluUHbwkg',
            'SMTOWN': 'UCEf_Bc-KVd7onSeifS3py9g',
            'JYP Entertainment': 'UCaO6TYtlC8U-iH83Kruy3w',
            'YG Entertainment': 'UC_x5XG1OV2P6uYZ3njniqSg',
            '1theK': 'UCweOkPb1wVVH0Q0Tlj4a5Pw',
            'StarshipTV': 'UCn10iwExXP_jNGL1H12Cqdw',
            'Stone Music': 'UC_8V9S_U5O7Y3G-5q9k0Vw',
            'Mnet K-POP': 'UCe52oeb7Xv_KaJsEzcKXEJg',
            'KBS Kpop': 'UC5BMQOsAB8hKUyHu93Co0DA'
        }

        # Top 10 Groups Social Media & Official Accounts (For MVP)
        self.twitter_accounts = {
            'BTS': 'bts_bighit',
            'BLACKPINK': 'BLACKPINK',
            'SEVENTEEN': 'pledis_17',
            'Stray Kids': 'Stray_Kids',
            'TWICE': 'JYPETWICE',
            'NewJeans': 'NewJeans_ADOR',
            'IVE': 'IVEstarship',
            'aespa': 'aespa_official',
            'LE SSERAFIM': 'le_sserafim',
            'ENHYPEN': 'ENHYPEN'
        }

        # Weverse Community URLs (Public Notices)
        # Note: Scraping Weverse is difficult without API. 
        # For MVP, we will try to fetch from a 3rd party mirror or just placeholders.
        # But actually, Weverse web pages are SPA (React), scraping HTML won't give data easily.
        # We will keep this structure for future expansion or use a Twitter mirror for Weverse updates.
        self.weverse_communities = {}

        # Broader search queries for Naver - More focused on Idol Activities
        self.naver_queries = [
            "아이돌 컴백",   # Idol Comeback
            "아이돌 티저",   # Idol Teaser
            "아이돌 쇼케이스", # Idol Showcase
            "걸그룹 포토",    # Girl Group Photo (often airport/music show way)
            "보이그룹 포토",  # Boy Group Photo
            "KPOP MV"       # KPOP MV
        ]
        self.naver_news_base_url = "https://search.naver.com/search.naver?where=news&sm=tab_pge&sort=1&query={}"
        
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate',  # Explicitly disable brotli (br)
        }
        
        self.history_file = os.path.join(os.path.dirname(__file__), 'data/news_history.json')
        
        # Create a session
        self.session = requests.Session()
        self.session.headers.update(self.headers)  # Add headers back
        self.session.verify = False
        self._load_history()

    def fetch_article_content(self, url):
        """
        Fetches the full article content from the URL.
        Targeting Naver News structure primarily.
        """
        if not url: return ""
        
        try:
            # Skip non-html or known binary extensions
            if any(url.endswith(ext) for ext in ['.jpg', '.png', '.gif', '.mp4']):
                return ""

            response = self.session.get(url, timeout=10, verify=False)
            if response.status_code != 200:
                return ""
                
            soup = BeautifulSoup(response.content, 'lxml')
            
            # 1. Naver News (Mobile/PC)
            content_elem = soup.select_one('#dic_area, #articeBody, .news_end, .article_body')
            
            if content_elem:
                # Remove unwanted elements like scripts, styles, ads
                for tag in content_elem(['script', 'style', 'iframe', 'a']):
                    tag.decompose()
                
                text = content_elem.get_text(separator='\n', strip=True)
                return text
                
            # 2. Generic Fallback (e.g. Soompi, Koreaboo)
            generic_elem = soup.select_one('.article-content, .entry-content, article')
            if generic_elem:
                for tag in generic_elem(['script', 'style', 'iframe']):
                    tag.decompose()
                text = generic_elem.get_text(separator='\n', strip=True)
                return text

            return ""
            
        except Exception as e:
            # logging.warning(f"Failed to fetch content for {url}: {e}")
            return ""

    def _extract_video_url(self, link):
        """
        Attempts to extract a video URL from the news detail page.
        Supports: Naver TV embeds, YouTube embeds.
        """
        if not link: return None
        try:
            # Simple check to avoid fetching non-html files
            if link.endswith('.jpg') or link.endswith('.png'): return None

            response = self.session.get(link, timeout=10, verify=False)
            if response.status_code != 200: return None
            
            soup = BeautifulSoup(response.content, 'lxml')
            
            # 1. Check for Naver TV iframe
            iframe = soup.find('iframe', src=lambda s: s and 'tv.naver.com/embed' in s)
            if iframe:
                return iframe['src']
            
            # 2. Check for YouTube iframe
            iframe = soup.find('iframe', src=lambda s: s and 'youtube.com/embed' in s)
            if iframe:
                return iframe['src']
                
            return None
        except Exception:
            return None

    def _load_history(self):
        """Loads processed news history."""
        if os.path.exists(self.history_file):
            try:
                with open(self.history_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if data and isinstance(data, list):
                        if len(data) > 0 and isinstance(data[0], dict):
                             self.processed_urls = {item['link'] for item in data}
                        else:
                             self.processed_urls = set(data)
                    else:
                        self.processed_urls = set()
            except Exception as e:
                self.processed_urls = set()
        else:
            self.processed_urls = set()

    def _save_history(self, new_items=None):
        """Saves processed news history."""
        try:
            # Ensure directory exists
            os.makedirs(os.path.dirname(self.history_file), exist_ok=True)
            
            # Load existing data to append to it
            existing_data = []
            if os.path.exists(self.history_file):
                with open(self.history_file, 'r', encoding='utf-8') as f:
                    try:
                        data = json.load(f)
                        if isinstance(data, list):
                            existing_data = data
                            if existing_data and isinstance(existing_data[0], str):
                                existing_data = [{"link": url, "processed_at": datetime.now().isoformat()} for url in existing_data]
                    except:
                        pass
            
            if new_items:
                existing_data.extend(new_items)
                if len(existing_data) > 1000:
                    existing_data = existing_data[-1000:]
            
            with open(self.history_file, 'w', encoding='utf-8') as f:
                json.dump(existing_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            pass

    def _normalize_string(self, s):
        """Normalizes a string for comparison (removes whitespace, lowercase)."""
        return "".join(s.split()).lower()

    def translate_text(self, text, from_lang='ko', to_lang='zh-CN'):
        """Translates text to Chinese."""
        if not text: return ""
        if ts is None:
            return text
        try:
            return ts.translate_text(text, translator='google', from_language=from_lang, to_language=to_lang)
        except Exception as e:
            return text

    def fetch_naver_news(self):
        """
        Crawls Naver News for the latest K-pop updates.
        """
        all_items = []
        seen_links = set()
        seen_titles = set()

        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': '*/*',
            'Accept-Language': 'ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7',
            'Referer': 'https://m.search.naver.com/',
            'Accept-Encoding': 'gzip, deflate'
        })

        # FALLBACK: Scrape Naver News Main Page (Entertain Flash News)
        try:
            url = "https://news.naver.com/main/list.naver?mode=LSD&mid=sec&sid1=106"
            
            self.session.headers.update({
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            })
            
            response = self.session.get(url, timeout=15, verify=False)
            if response.status_code == 200:
                soup = BeautifulSoup(response.text, 'lxml')
                items = soup.select('.type06_headline li, .type06 li')
                
                for li in items:
                    a_tag = li.select_one('dt:not(.photo) a') or li.select_one('a')
                    if not a_tag: continue
                    
                    link = a_tag.get('href')
                    if not link: continue
                    
                    if link in seen_links: continue
                    seen_links.add(link)
                    
                    ko_title = a_tag.get_text(strip=True)
                    if not ko_title: continue
                    
                    norm_title = self._normalize_string(ko_title)
                    if norm_title in seen_titles: continue
                    seen_titles.add(norm_title)
                    
                    desc_elem = li.select_one('dd span.lede')
                    ko_summary = desc_elem.get_text(strip=True) if desc_elem else ""
                    
                    img_url = ""
                    img_tag = li.select_one('dt.photo img')
                    if img_tag:
                        img_url = img_tag.get('src', '')
                    
                    en_title = self.translate_text(ko_title, to_lang='zh-CN')
                    en_summary = self.translate_text(ko_summary, to_lang='zh-CN') if ko_summary else ""
                    
                    video_url = None
                    video_keywords = ["[현장영상]", "[영상]", "MV", "티저", "Teaser", "직캠", "fancam"]
                    if any(k in ko_title for k in video_keywords) or any(k in en_title for k in ["Video", "Watch:", "MV"]):
                        video_url = self._extract_video_url(link)

                    item = {
                        'title': en_title,
                        'original_title': ko_title,
                        'link': link,
                        'image_url': img_url,
                        'video_url': video_url,
                        'published': datetime.now().isoformat(),
                        'summary': en_summary,
                        'source': 'Naver Entertain',
                        'fetched_at': datetime.now().isoformat(),
                        'is_korean': True
                    }
                    all_items.append(item)
                    
        except Exception as e:
            pass
            
        return all_items

    def _fetch_youtube_rss(self):
        """Fetches latest videos from YouTube channels via RSS."""
        all_videos = []
        base_url = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
        
        for name, channel_id in self.youtube_channels.items():
            try:
                url = base_url.format(channel_id)
                response = self.session.get(url, timeout=10, verify=False)
                
                if response.status_code != 200:
                    continue
                    
                root = ET.fromstring(response.content)
                ns = {'atom': 'http://www.w3.org/2005/Atom', 'yt': 'http://www.youtube.com/xml/schemas/2015'}
                
                entries = root.findall('atom:entry', ns)
                
                for entry in entries:
                    video_id = entry.find('yt:videoId', ns).text
                    title = entry.find('atom:title', ns).text
                    link = entry.find('atom:link', ns).attrib['href']
                    published = entry.find('atom:published', ns).text
                    
                    img_url = f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg"
                    
                    item = {
                        'title': f"[{name}] {title}", 
                        'link': link,
                        'image_url': img_url,
                        'video_url': link,
                        'published': published,
                        'summary': f"New video from {name}: {title}",
                        'source': 'YouTube',
                        'fetched_at': datetime.now().isoformat(),
                        'is_korean': False 
                    }
                    all_videos.append(item)
                    
            except Exception as e:
                continue
                
        return all_videos

    def fetch_rss_news(self):
        """Fetches news from RSS feeds (Fallback/International)."""
        all_rss_items = []
        
        for rss_url in self.rss_urls:
            try:
                headers = None
                if 'reddit.com' in rss_url:
                    headers = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 KpopNewsBot/1.0'}
                
                response = self.session.get(rss_url, headers=headers, timeout=10, verify=False)
                
                if response.status_code != 200:
                    continue
                
                try:
                    root = ET.fromstring(response.content)
                except ET.ParseError as e:
                    continue
                
                channel = root.find('channel')
                search_root = channel if channel is not None else root

                items = search_root.findall('item')
                if not items:
                    items = search_root.findall('{http://www.w3.org/2005/Atom}entry')
                
                for entry in items:
                    # Reddit Filter
                    if 'reddit.com' in rss_url:
                        title_text = ""
                        title_elem = entry.find('title')
                        if title_elem is None: title_elem = entry.find('{http://www.w3.org/2005/Atom}title')
                        if title_elem is not None: title_text = title_elem.text
                        
                        excluded_tags = ['[Discussion]', '[Help]', '[Rumor]', '[Chart]', '[Live]', '[V Live]', '[Misc]', '[Throwback]']
                        if any(tag.lower() in title_text.lower() for tag in excluded_tags):
                            continue
                            
                    title = entry.find('title')
                    link = entry.find('link')
                    pubDate = entry.find('pubDate')
                    description = entry.find('description')
                    
                    if title is None: title = entry.find('{http://www.w3.org/2005/Atom}title')
                    if link is None: 
                        link_elem = entry.find('{http://www.w3.org/2005/Atom}link')
                        link_val = link_elem.attrib.get('href') if link_elem is not None else ''
                    else:
                        link_val = link.text

                    if pubDate is None: pubDate = entry.find('{http://www.w3.org/2005/Atom}updated')
                    if description is None: description = entry.find('{http://www.w3.org/2005/Atom}summary')
                    if description is None: description = entry.find('{http://www.w3.org/2005/Atom}content')

                    img_url = ""
                    media_content = entry.find('{http://search.yahoo.com/mrss/}content')
                    if media_content is not None:
                        img_url = media_content.get('url', '')
                        
                    if not img_url and 'reddit.com' in rss_url and description is not None and description.text:
                         if 'https://preview.redd.it/' in description.text:
                             try:
                                 desc_soup = BeautifulSoup(description.text, 'lxml')
                                 img = desc_soup.find('img')
                                 if img: img_url = img.get('src', '')
                             except: pass
                    
                    if not img_url:
                        enclosure = entry.find('enclosure')
                        if enclosure is not None and enclosure.get('type', '').startswith('image'):
                            img_url = enclosure.get('url', '')
                            
                    if not img_url and description is not None and description.text:
                        try:
                            desc_soup = BeautifulSoup(description.text, 'lxml')
                            img = desc_soup.find('img')
                            if img:
                                img_url = img.get('src', '')
                        except:
                            pass

                    item = {
                        'title': title.text if title is not None else 'No Title',
                        'link': link_val if link_val else '',
                        'image_url': img_url,
                        'published': pubDate.text if pubDate is not None else datetime.now().isoformat(),
                        'summary': description.text if description is not None else '',
                        'source': 'Reddit r/kpop' if 'reddit.com' in rss_url else 'RSS Feed',
                        'fetched_at': datetime.now().isoformat(),
                        'is_korean': False
                    }
                    
                    if "Watch:" in item['title'] or "MV" in item['title'] or "Video" in item['title']:
                        item['video_url'] = self._extract_video_url(item['link'])
                    else:
                        item['video_url'] = None

                    all_rss_items.append(item)
                    
            except Exception as e:
                continue
                
        return all_rss_items

    def fetch_twitter_news(self):
        """
        Fetches updates from official Twitter accounts.
        For MVP, we use a public RSSHub instance or return mock data if it fails.
        """
        all_tweets = []
        rsshub_base = "https://rsshub.app/twitter/user/{}"
        
        for name, handle in self.twitter_accounts.items():
            try:
                url = rsshub_base.format(handle)
                response = self.session.get(url, timeout=5, verify=False)
                
                if response.status_code != 200:
                    continue
                    
                root = ET.fromstring(response.content)
                channel = root.find('channel')
                if channel is None: continue
                
                items = channel.findall('item')
                for entry in items[:3]: # Only fetch top 3 latest tweets per group
                    title = entry.find('title')
                    link = entry.find('link')
                    pubDate = entry.find('pubDate')
                    description = entry.find('description')
                    
                    if title is None or link is None: continue
                    
                    item = {
                        'title': f"[{name} Official X] {title.text[:50]}...",
                        'original_title': title.text,
                        'link': link.text,
                        'image_url': '',
                        'video_url': None,
                        'published': pubDate.text if pubDate is not None else datetime.now().isoformat(),
                        'summary': description.text if description is not None else '',
                        'source': 'Official X (Twitter)',
                        'fetched_at': datetime.now().isoformat(),
                        'is_korean': True
                    }
                    all_tweets.append(item)
                    
            except Exception as e:
                # Silently ignore RSSHub failures for MVP
                continue
                
        return all_tweets

    def fetch_news(self):
        """
        Orchestrates fetching from multiple sources.
        """
        all_news = []
        
        # 1. YouTube Official Channels (Highest Priority for Activities)
        youtube_videos = self._fetch_youtube_rss()
        if youtube_videos:
            all_news.extend(youtube_videos)

        # 2. Official Social Media (Twitter)
        twitter_news = self.fetch_twitter_news()
        if twitter_news:
            all_news.extend(twitter_news)

        # 3. Naver (Primary for First-hand news)
        naver_news = self.fetch_naver_news()
        if naver_news:
            all_news.extend(naver_news)
            
        # 4. RSS (Fallback / International)
        rss_news = self.fetch_rss_news()
        if rss_news:
            all_news.extend(rss_news)
            
        return all_news

    def load_viral_video_seeds(self, filepath):
        """Loads configured public short-video links used for viral pattern analysis."""
        if not filepath or not os.path.exists(filepath):
            return []

        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            return []

        normalized = []
        for platform, entries in data.items():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if not entry.get('active', True):
                    continue
                url = entry.get('url')
                if not url:
                    continue
                normalized.append({
                    'platform': platform,
                    'url': url,
                    'label': entry.get('label', ''),
                    'creator': entry.get('creator', '')
                })
        return normalized

    def _extract_duration_ms(self, text):
        """Best-effort parser for visible duration text like 01:20 or 1:02:03."""
        if not text:
            return None

        match = re.search(r'(\d{1,2}:)?\d{1,2}:\d{2}', text)
        if not match:
            return None

        parts = [int(part) for part in match.group(0).split(':')]
        if len(parts) == 2:
            minutes, seconds = parts
            return (minutes * 60 + seconds) * 1000
        if len(parts) == 3:
            hours, minutes, seconds = parts
            return (hours * 3600 + minutes * 60 + seconds) * 1000
        return None

    def fetch_public_video_metadata(self, url, platform='', label=''):
        """Fetches lightweight metadata from a public short-video share page."""
        result = {
            'status': 'error',
            'platform': platform,
            'label': label,
            'url': url,
            'title': '',
            'description': '',
            'author': '',
            'hashtags': [],
            'thumbnail_url': '',
            'duration_ms': None,
            'fetched_at': datetime.now().isoformat()
        }

        if not url:
            result['error'] = 'missing_url'
            return result

        try:
            response = self.session.get(url, timeout=15, verify=False)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, 'lxml')

            def content_for(selectors, attr='content'):
                for selector in selectors:
                    element = soup.select_one(selector)
                    if not element:
                        continue
                    if attr == 'text':
                        value = element.get_text(strip=True)
                    else:
                        value = element.get(attr, '')
                    if value:
                        return value.strip()
                return ''

            title = content_for([
                'meta[property="og:title"]',
                'meta[name="twitter:title"]',
                'title'
            ], attr='content')
            if not title:
                title = content_for(['title'], attr='text')

            description = content_for([
                'meta[property="og:description"]',
                'meta[name="description"]',
                'meta[name="twitter:description"]'
            ])
            author = content_for([
                'meta[name="author"]',
                'meta[property="profile:username"]'
            ])
            thumbnail_url = content_for([
                'meta[property="og:image"]',
                'meta[name="twitter:image"]'
            ])
            keywords = content_for(['meta[name="keywords"]'])
            duration_text = content_for([
                'meta[property="video:duration"]',
                'meta[name="video:duration"]'
            ])

            hashtags = [tag.strip() for tag in re.findall(r'#([^\s#]+)', description or '') if tag.strip()]

            result.update({
                'status': 'success',
                'title': title,
                'description': description,
                'author': author,
                'hashtags': hashtags or ([kw.strip() for kw in keywords.split(',') if kw.strip()] if keywords else []),
                'thumbnail_url': thumbnail_url,
                'duration_ms': self._extract_duration_ms(duration_text) or (
                    int(duration_text) * 1000 if str(duration_text).isdigit() else None
                )
            })
            return result
        except Exception as e:
            result['error'] = str(e)
            return result

    def collect_viral_video_samples(self, filepath):
        """Loads all active public video seeds and extracts page-level metadata."""
        seeds = self.load_viral_video_seeds(filepath)
        samples = []
        for seed in seeds:
            sample = self.fetch_public_video_metadata(
                seed.get('url'),
                platform=seed.get('platform', ''),
                label=seed.get('label', '')
            )
            sample['creator'] = seed.get('creator', '')
            samples.append(sample)
        return {
            'status': 'success',
            'source_file': filepath,
            'sample_count': len(samples),
            'samples': samples
        }

    def save_news(self, news_items, filepath="data/news_history.json"):
        """Saves fetched news to a JSON file to build a history."""
        try:
            directory = os.path.dirname(filepath)
            if not os.path.exists(directory):
                os.makedirs(directory)
                
            new_entries = []
            seen_titles_in_batch = set()
            
            for item in news_items:
                if item['link'] in self.processed_urls:
                    continue
                
                norm_title = self._normalize_string(item['original_title'] if item.get('is_korean') else item['title'])
                norm_translated = self._normalize_string(item['title'])
                
                if norm_title in seen_titles_in_batch:
                    continue
                if norm_translated in seen_titles_in_batch:
                    continue
                    
                seen_titles_in_batch.add(norm_title)
                seen_titles_in_batch.add(norm_translated)

                self.processed_urls.add(item['link'])
                self._save_history(new_items=[item])
                new_entries.append(item)
            
            return new_entries 
                
        except Exception as e:
            return []
